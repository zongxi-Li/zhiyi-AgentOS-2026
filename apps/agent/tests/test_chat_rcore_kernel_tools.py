import base64
import json

import pytest

from adapters.kernel import MockGuest, RCoreBackend, RCoreKernelToolProvider
from adapters.kernel.protocols import KernelAdapterError
from app.config import settings
from app.tools.chat_catalog import ChatToolCatalog
from app.tools.runtime import SDK_TOOLS, ToolInvocationContext


class _PermissionRecorder:
    def __init__(self):
        self.calls = []

    async def authorize(self, **kwargs):
        self.calls.append(kwargs)
        return None


def _provider(guest, *, timeout=0.2):
    backend = RCoreBackend(guest.transport, timeout_seconds=timeout)
    return RCoreKernelToolProvider(backend)


def test_guest_sdk_tools_have_distinct_model_names():
    tools = [SDK_TOOLS[name] for name in ChatToolCatalog.KERNEL_TOOL_NAMES]
    assert len({tool.name for tool in tools}) == len(tools)
    assert SDK_TOOLS["kernel.file.read"].name == "kernel_file_read"
    assert SDK_TOOLS["kernel.agent.worker_receipt"].name == "kernel_agent_worker_receipt"


@pytest.mark.asyncio
async def test_guest_capabilities_distinguish_abi_features_from_chat_scope():
    guest = MockGuest()
    guest.features = (*guest.features, "tool.list", "fs.list", "context.query", "context.record")
    provider = _provider(guest)
    catalog = ChatToolCatalog(kernel_tool_provider=provider, legacy_terminal_enabled=False)
    context = ToolInvocationContext(catalog=catalog, allowed_tools=frozenset({
        "kernel.system.capabilities", "kernel.tool.list", "kernel.fs.list", "kernel.context.query",
    }))
    context.sdk_tools()
    try:
        reply = json.loads(await context.invoke("kernel.system.capabilities", {}))
        assert reply["ok"], reply
        result = reply["data"]["result"]
        assert result["callable_tools_by_feature"]["tool.list"] == ["kernel_tool_list"]
        assert result["callable_tools_by_feature"]["fs.list"] == ["kernel_fs_list"]
        assert result["callable_tools_by_feature"]["context.query"] == ["kernel_context_query"]
        assert "context.record" in result["features"]
        assert "context.record" in result["advertised_without_chat_tool"]
        assert "context.record" not in result["callable_tools_by_feature"]
        assert "registered_adapters" not in result
        with pytest.raises(KernelAdapterError, match="arguments failed schema validation"):
            await provider.execute("kernel.context.query", {"pid": 123})
        assert all(request["method"] in {"system.hello", "system.capabilities"} for request in guest.requests)
    finally:
        await provider.backend.close()


@pytest.mark.parametrize(("attribute", "value"), [
    ("owner", "1"),
    ("kind", "report,daily"),
    ("tags", "inspection,,daily"),
    ("tags", "one,two,three,four,five"),
])
@pytest.mark.asyncio
async def test_guest_file_attribute_rejects_invalid_input_before_rpc(attribute, value):
    guest = MockGuest()
    provider = _provider(guest)

    with pytest.raises(KernelAdapterError) as error:
        await provider.execute("kernel.file.set_attribute", {
            "file_id": 1, "attribute": attribute, "value": value,
        })

    assert error.value.code == "KERNEL_INVALID_ARGUMENTS"
    assert guest.requests == []


@pytest.mark.asyncio
async def test_oscode_catalog_registers_and_executes_guest_read_tools():
    guest = MockGuest()
    permissions = _PermissionRecorder()
    provider = _provider(guest)
    catalog = ChatToolCatalog(
        kernel_tool_provider=provider,
        permission_service=permissions,
        legacy_terminal_enabled=False,
    )

    assert "kernel.system.ping" in catalog.TOOL_NAMES
    before = catalog.availability()["kernel.system.ping"]
    assert before["available"] is True
    assert before["connected"] is False

    payload = await catalog.execute(
        "kernel.system.ping",
        {},
        call_id="chat-call-1",
        session_id="chat-session-1",
        approval_mode="ask",
    )

    assert payload.data["result"]["pong"] is True
    assert payload.data["activity"]["kind"] == "kernel_operation"
    assert payload.data["activity"]["kernelEvidence"]["boot_id"] == payload.data["result"]["boot_id"]
    assert payload.data["activity"]["kernelEvidence"]["bridge_pid"] == payload.data["result"]["bridge_pid"]
    assert permissions.calls[0]["tool_name"] == "kernel.system.ping"
    assert permissions.calls[0]["workspace_id"] == "rcore-guest"
    assert permissions.calls[0]["arguments"] == {"path": "."}
    assert catalog.availability()["kernel.system.ping"]["connected"] is True
    await provider.backend.close()


@pytest.mark.parametrize("content, expected_text", [("巡检通过".encode(), "巡检通过"), (b"\xff", None)])
@pytest.mark.asyncio
async def test_guest_protected_file_read_preserves_content(content, expected_text):
    method = "file.read_content"
    encoded = base64.b64encode(content).decode("ascii")
    guest = MockGuest(handlers={method: lambda params: {
        "file_id": params["file_id"], "offset": params["offset"], "bytes_read": len(content),
        "content_b64": encoded, "context_sequence": 7,
    }})
    guest.features = (*guest.features, "agent.bind", method)
    guest.handlers["agent.bind"] = lambda _: {}
    provider = _provider(guest)
    try:
        response = await provider.execute("kernel.file.read", {"file_id": 23, "offset": 5})
        assert response.output["content"] == expected_text
        assert response.output.get("content_b64") == (encoded if expected_text is None else None)
        assert response.output["context_sequence"] == 7
        assert RCoreKernelToolProvider.is_read_only("kernel.file.read")
    finally:
        await provider.backend.close()


@pytest.mark.asyncio
async def test_oscode_mutating_guest_tool_uses_stable_call_idempotency_key():
    calls = []
    guest = MockGuest(handlers={"agent.create": lambda params: calls.append(dict(params)) or {"pid": 91}})
    permissions = _PermissionRecorder()
    provider = _provider(guest)
    catalog = ChatToolCatalog(
        kernel_tool_provider=provider,
        permission_service=permissions,
        legacy_terminal_enabled=False,
    )
    args = {"path": "initproc", "agent_type": "worker", "context_pages": 2}

    first = await catalog.execute(
        "kernel.agent.create", args, call_id="stable-tool-call",
        session_id="oscode-session", approval_mode="ask",
    )
    second = await catalog.execute(
        "kernel.agent.create", args, call_id="stable-tool-call",
        session_id="oscode-session", approval_mode="ask",
    )

    assert first.data["result"]["pid"] == 91
    assert second.data["result"]["pid"] == 91
    assert calls == [{"path": "initproc", "agent_type": 2, "context_pages": 2}]
    requests = [item for item in guest.requests if item["method"] == "agent.create"]
    assert len(requests) == 2
    assert requests[0]["idempotency_key"] == requests[1]["idempotency_key"]
    assert requests[0]["params"] == requests[1]["params"]
    await provider.backend.close()


@pytest.mark.asyncio
async def test_oscode_tool_invocation_context_passes_session_and_call_identity():
    guest = MockGuest()
    provider = _provider(guest)
    catalog = ChatToolCatalog(
        kernel_tool_provider=provider,
        permission_service=_PermissionRecorder(),
        legacy_terminal_enabled=False,
    )
    context = ToolInvocationContext(
        catalog=catalog,
        allowed_tools=frozenset({"kernel.agent.info"}),
        session_id="oscode-session",
        request_id="oscode-request",
    )

    output = json.loads(await context.invoke(
        "kernel.agent.info", {"pid": 42}, call_id="model-call-42"
    ))

    assert output["ok"] is True
    assert output["tool"] == "kernel.agent.info"
    assert output["data"]["result"]["pid"] == 42
    request = next(item for item in guest.requests if item["method"] == "agent.info")
    assert request["session_id"]
    assert request["params"] == {"pid": 42}
    assert context.records[0].status == "completed"
    await provider.backend.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("tool_name, arguments, errno, expected_text", [
    ("kernel.capability.next", {"handle": 0}, -2, "No further live Capability entries"),
    ("kernel.capability.info", {"handle": 1}, -2, "Guest RPC returned an error"),
    ("kernel.agent.info", {"pid": 2}, -22, "no Agent metadata"),
    ("kernel.domain.info", {"pid": 2}, -22, "no AgentDomain binding"),
])
async def test_oscode_explains_guest_kernel_query_results(monkeypatch, tool_name, arguments, errno, expected_text):
    provider = _provider(MockGuest())

    async def reject_call(*args, **kwargs):
        raise KernelAdapterError("KERNEL_ERRNO", "Guest RPC returned an error", errno=errno, request_id="query-1")

    monkeypatch.setattr(provider.backend, "call", reject_call)
    context = ToolInvocationContext(
        catalog=ChatToolCatalog(kernel_tool_provider=provider, legacy_terminal_enabled=False),
        allowed_tools=frozenset({tool_name}), session_id="guest-query",
    )
    output = json.loads(await context.invoke(tool_name, arguments))
    record = context.records[0]

    if tool_name == "kernel.capability.next":
        assert output["ok"] is True
        assert output["data"]["result"] == {"handle": None, "exhausted": True, "request_id": "query-1"}
        assert record.status == "completed"
    else:
        assert output["ok"] is False and output["errno"] == errno
        assert expected_text in output["message"]
        assert record.status == "failed"
    assert expected_text in record.output_summary
    assert record.activity["summary"] == record.output_summary


@pytest.mark.asyncio
async def test_oscode_unknown_guest_mutation_exposes_reconcile_request_id(monkeypatch):
    monkeypatch.setattr(settings, "RCORE_KERNEL_BRIDGE_TIMEOUT_SECONDS", 0.02)
    guest = MockGuest()
    provider = _provider(guest, timeout=0.02)
    await provider.backend.call("system.ping")
    guest.drop_next_response = True
    catalog = ChatToolCatalog(
        kernel_tool_provider=provider,
        permission_service=_PermissionRecorder(),
        legacy_terminal_enabled=False,
    )
    context = ToolInvocationContext(
        catalog=catalog,
        allowed_tools=frozenset({"kernel.agent.create"}),
        session_id="oscode-session",
    )

    output = json.loads(await context.invoke(
        "kernel.agent.create",
        {"path": "initproc", "agent_type": "worker", "context_pages": 1},
        call_id="unknown-call",
    ))

    assert output["ok"] is False
    assert output["error"] == "OUTCOME_UNKNOWN"
    request_id = output["activity"]["requestId"]
    assert request_id
    outcome = await provider.backend.reconcile(request_id)
    assert outcome["status"] == "completed"
    await provider.backend.close()


def test_oscode_kernel_sdk_names_are_api_safe_and_catalog_is_opt_in(monkeypatch):
    monkeypatch.setattr(settings, "RCORE_KERNEL_BRIDGE_ENABLED", False)
    catalog = ChatToolCatalog(legacy_terminal_enabled=False)
    assert not set(ChatToolCatalog.KERNEL_TOOL_NAMES).intersection(catalog.TOOL_NAMES)
    assert SDK_TOOLS["kernel.agent.create"].name == "kernel_agent_create"
    assert SDK_TOOLS["kernel.request.reconcile"].name == "kernel_request_reconcile"


@pytest.mark.asyncio
async def test_oscode_only_offers_kernel_methods_advertised_by_guest():
    guest = MockGuest(features=("system.ping", "system.capabilities"))
    provider = _provider(guest)
    await provider.backend.call("system.ping")
    catalog = ChatToolCatalog(
        kernel_tool_provider=provider,
        permission_service=_PermissionRecorder(),
        legacy_terminal_enabled=False,
    )
    context = ToolInvocationContext(
        catalog=catalog,
        allowed_tools=frozenset(catalog.TOOL_NAMES),
        session_id="feature-session",
    )
    names = {tool.name for tool in context.sdk_tools()}

    assert "kernel_system_ping" in names
    assert "kernel_system_capabilities" in names
    assert "kernel_agent_create" not in names
    assert "kernel_capability_create" not in names
    await provider.backend.close()


def test_rCore_guest_mutations_require_explicit_host_approval():
    from app.tools.permissions import PermissionDecision, PermissionPolicy, PermissionScope, SessionPermissionStore

    policy = PermissionPolicy()
    grants = SessionPermissionStore()
    read_scope = PermissionScope(
        capability_id="rcore.read", workspace_id="rcore-guest", relative_path="."
    )
    mutate_scope = PermissionScope(
        capability_id="rcore.mutate", workspace_id="rcore-guest", relative_path="."
    )

    assert policy.evaluate(read_scope, session_id="s", session_grants=grants) is PermissionDecision.ALLOW
    assert policy.evaluate(mutate_scope, session_id="s", session_grants=grants) is PermissionDecision.ASK
@pytest.mark.asyncio
async def test_workspace_target_excludes_other_tools_and_never_binds_host_for_guest(monkeypatch):
    from app.api import chat
    from app.tools.runtime import AgentsToolRuntime

    guest = MockGuest()
    def bind_host():
        raise AssertionError("Guest chat must not resolve a host directory")

    runtime = AgentsToolRuntime(ChatToolCatalog(kernel_tool_provider=_provider(guest),
        permission_service=_PermissionRecorder(), workspace_executor_factory=bind_host,
        legacy_terminal_enabled=True))
    monkeypatch.setattr(chat, "get_chat_tool_runtime", lambda: runtime)
    local = chat._workspace_runtime(chat.ChatRequest(text="local"))
    assert "terminal" in local.allowed_tools and "kernel.system.ping" not in local.allowed_tools
    request = chat.ChatRequest(text="guest", workspace_target="rcore")
    assert await chat._guest_workspace_error(request) is None
    context = chat._workspace_runtime(request)._context(session_id="guest-turn")
    assert {tool.name for tool in context.sdk_tools()} >= {"kernel_system_ping"}
    assert all(tool.name.startswith("kernel_") for tool in context.sdk_tools())
    assert json.loads(await context.invoke("terminal", {}))["ok"] is False
    assert json.loads(await context.invoke("kernel.system.ping", {}))["data"]["result"]["pong"]
    await context.catalog._kernel_tool_provider.backend.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(("workspace", "tool_mode"), [
    ("rcore", "auto"),
    ("rcore", "disabled"),
    ("local", "auto"),
])
async def test_chat_selects_system_prompt_from_workspace(monkeypatch, workspace, tool_mode):
    from app.api import chat
    from app.tools.runtime import AgentsToolRuntime, RCORE_GUEST_INSTRUCTIONS, SYSTEM_INSTRUCTIONS

    provider = _provider(MockGuest())
    default = AgentsToolRuntime(ChatToolCatalog(kernel_tool_provider=provider, legacy_terminal_enabled=True))
    monkeypatch.setattr(chat, "get_chat_tool_runtime", lambda: default)
    runtime = chat._workspace_runtime(chat.ChatRequest(
        text="创建一份巡检文件", workspace_target=workspace, tool_mode=tool_mode,
    ))
    agent, client, _ = runtime._build_agent(
        runtime._context(), model="deepseek-chat", base_url="https://example.com/v1",
        api_key="test-key", require_evidence=False, thinking_mode="disabled",
    )
    try:
        if workspace == "rcore":
            assert agent.instructions.startswith(RCORE_GUEST_INSTRUCTIONS)
            assert "Windows Local Runtime" not in agent.instructions
            assert all(tool.name.startswith("kernel_") for tool in agent.tools)
            assert bool(agent.tools) == (tool_mode == "auto")
        else:
            assert agent.instructions.startswith(SYSTEM_INSTRUCTIONS)
            assert RCORE_GUEST_INSTRUCTIONS not in agent.instructions
            assert all(not tool.name.startswith("kernel_") for tool in agent.tools)
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_disabled_guest_reports_unavailable_instead_of_falling_back(monkeypatch):
    from fastapi import HTTPException

    from app.api import chat
    from app.tools.runtime import AgentsToolRuntime

    monkeypatch.setattr(chat, "get_chat_tool_runtime", lambda: AgentsToolRuntime(ChatToolCatalog()))
    with pytest.raises(HTTPException) as caught:
        await chat.chat_text(chat.ChatRequest(text="inspect Guest", workspace_target="rcore"))
    assert caught.value.detail["code"] == "GUEST_WORKSPACE_UNAVAILABLE"


@pytest.mark.asyncio
async def test_guest_file_routes_read_only_proxy_root_listing_and_content(monkeypatch):
    from app.api import chat
    from app.tools.runtime import AgentsToolRuntime

    guest = MockGuest(
        features=("system.ping", "system.capabilities", "fs.list", "fs.read"),
        handlers={
            "fs.list": lambda params: {
                "path": ".", "offset": params.get("offset", 0), "next_offset": 1,
                "has_more": False, "entries": [{"name": "patrol.txt", "type": "file"}],
            },
            "fs.read": lambda params: {
                "path": params["path"], "offset": params["offset"],
                "next_offset": 18, "eof": True, "content": "patrol complete\nready",
            },
        },
    )
    runtime = AgentsToolRuntime(ChatToolCatalog(kernel_tool_provider=_provider(guest), legacy_terminal_enabled=False))
    monkeypatch.setattr(chat, "get_chat_tool_runtime", lambda: runtime)

    listing = await chat.guest_files(offset=0)
    preview = await chat.guest_file(path="patrol.txt", offset=0, limit=256)

    assert listing["entries"] == [{"name": "patrol.txt", "type": "file"}]
    assert preview["content"] == "patrol complete\nready"
    assert [request["method"] for request in guest.requests if request["method"].startswith("fs.")] == ["fs.list", "fs.read"]
    assert all(request["params"].get("path") != "C:/" for request in guest.requests)
    await runtime.catalog._kernel_tool_provider.backend.close()


@pytest.mark.asyncio
async def test_guest_workspace_lists_and_reads_same_name_from_both_directories(monkeypatch):
    from app.api import chat

    guest = MockGuest(
        features=("fs.list", "fs.read", "file.search", "file.read_content", "agent.bind"),
        handlers={
            "agent.bind": lambda _: {},
            "fs.list": lambda p: {
                "entries": [{"name": "same.txt"}] if p["offset"] == 0 else [{"name": "last.txt"}],
                "next_offset": 1, "has_more": p["offset"] == 0,
            },
            "file.search": lambda _: {"files": [{"file_id": 7, "name": "same.txt"}], "next": 0},
            "fs.read": lambda _: {"content": "root"},
            "file.read_content": lambda p: {"content_b64": base64.b64encode(str(p["file_id"]).encode()).decode()},
        },
    )
    provider = _provider(guest)
    monkeypatch.setattr(chat, "_guest_kernel_provider", lambda: provider)
    try:
        first = await chat.guest_workspace_files()
        assert first == {"entries": [
            {"key": "agent/7", "path": "same.txt", "fileId": 7},
            {"key": "root/same.txt", "path": "same.txt"},
        ], "next_cursor": "-:1", "warnings": []}
        second = await chat.guest_workspace_files(first["next_cursor"])
        assert second["next_cursor"] is None
        assert second["entries"] == [{"key": "root/last.txt", "path": "last.txt"}]
        assert (await chat.guest_workspace_file("root/same.txt"))["content"] == "root"
        assert (await chat.guest_workspace_file("agent/7"))["content_b64"] == "Nw=="
    finally:
        await provider.backend.close()


@pytest.mark.asyncio
async def test_guest_file_route_rejects_paths_outside_root():
    from fastapi import HTTPException

    from app.api import chat

    with pytest.raises(HTTPException) as caught:
        await chat.guest_file(path="../outside.txt")
    assert caught.value.status_code == 400
    assert caught.value.detail["code"] == "GUEST_FILE_PATH_INVALID"


@pytest.mark.asyncio
async def test_guest_file_route_reports_binary_content_as_unsupported_media(monkeypatch):
    from fastapi import HTTPException

    from adapters.kernel.protocols import KernelAdapterError
    from app.api import chat
    from app.tools.runtime import AgentsToolRuntime

    def read_binary(_params):
        raise KernelAdapterError("FILE_BINARY", "Guest file is not UTF-8 text")

    guest = MockGuest(
        features=("system.ping", "system.capabilities", "fs.read"),
        handlers={"fs.read": read_binary},
    )
    provider = _provider(guest)
    runtime = AgentsToolRuntime(ChatToolCatalog(kernel_tool_provider=provider, legacy_terminal_enabled=False))
    monkeypatch.setattr(chat, "get_chat_tool_runtime", lambda: runtime)

    with pytest.raises(HTTPException) as caught:
        await chat.guest_file(path="initproc", offset=0, limit=128)

    assert caught.value.status_code == 415
    assert caught.value.detail == {
        "code": "FILE_BINARY",
        "message": "Guest 文件不是 UTF-8 文本，暂不支持预览",
    }
    await provider.backend.close()

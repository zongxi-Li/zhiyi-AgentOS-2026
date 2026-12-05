import pytest

from adapters.kernel import MockGuest, RCoreBackend, RCoreKernelToolProvider, RpcV1Codec
from adapters.kernel.protocols import KernelAdapterError
from adapters.kernel.rpc_v1 import PREFIX
from adapters.tool.audited_runtime import AuditedToolRuntime
from adapters.tool.guarded import GuardedToolRuntime, ToolInvocationError


def _backend(guest, *, timeout=0.2):
    return RCoreBackend(guest.transport, timeout_seconds=timeout)


def test_codec_handles_boot_logs_fragmentation_and_multiple_v1_frames():
    codec = RpcV1Codec()
    first = codec.encode({
        "v": 1, "kind": "response", "id": "a", "ok": True, "result": {"value": 1}
    })
    second = codec.encode({
        "v": 1, "kind": "response", "id": "b", "ok": True, "result": {"value": 2}
    })
    assert codec.feed(b"boot log\n" + first[:5]) == []
    assert codec.feed(first[5:] + second) == [
        {"v": 1, "kind": "response", "id": "a", "ok": True, "result": {"value": 1}},
        {"v": 1, "kind": "response", "id": "b", "ok": True, "result": {"value": 2}},
    ]


def test_codec_encodes_the_canonical_request_envelope():
    codec = RpcV1Codec()
    frame = codec.encode_request(
        request_id="session:req-1",
        session_id="session",
        method="system.hello",
        params={},
    )
    assert frame.startswith(PREFIX)
    assert b'"v":1' in frame
    assert b'"kind":"request"' in frame
    assert b'"session_id":"session"' in frame


def test_codec_rejects_invalid_utf8_duplicate_keys_and_long_frames():
    with pytest.raises(KernelAdapterError, match="strict UTF-8"):
        RpcV1Codec().feed(PREFIX + b"\xff\n")
    with pytest.raises(KernelAdapterError, match="strict UTF-8"):
        RpcV1Codec().feed(PREFIX + b'{"v":1,"v":1}\n')
    with pytest.raises(KernelAdapterError):
        RpcV1Codec(max_frame_bytes=16).feed(b"x" * 17)


@pytest.mark.asyncio
async def test_backend_uses_guest_hello_abi_and_audited_tool_scope():
    guest = MockGuest(handlers={"agent.info": lambda params: {"pid": params["pid"], "state": "ready"}})
    backend = _backend(guest)
    provider = RCoreKernelToolProvider(backend)
    assert provider.list_tools()[0].source == "kernel"
    audited = AuditedToolRuntime(delegate=provider, allowed_tools={"kernel.agent.info"})
    result = await audited.execute("kernel.agent.info", {"pid": 42})
    assert result.source == "kernel"
    assert result.output["state"] == "ready"
    assert result.output["boot_id"] == "mock-boot-1"
    assert len(audited.events) == 1
    with pytest.raises(Exception):
        await audited.execute("kernel.agent.create", {
            "path": "initproc", "agent_type": "worker", "context_pages": 1,
        })
    await backend.close()


@pytest.mark.asyncio
async def test_provider_maps_agent_create_to_guest_enum_and_page_quota():
    guest = MockGuest()
    backend = _backend(guest)
    provider = RCoreKernelToolProvider(backend)
    result = await provider.execute(
        "kernel.agent.create",
        {"path": "initproc", "agent_type": "worker", "context_pages": 2},
        call_id="tool-call-1",
    )
    request = next(item for item in guest.requests if item["method"] == "agent.create")
    assert request["params"] == {"path": "initproc", "agent_type": 2, "context_pages": 2}
    assert request["session_id"]
    assert request["idempotency_key"]
    assert result.output["pid"] == 42
    await backend.close()


@pytest.mark.asyncio
async def test_provider_maps_capability_request_to_nested_guest_abi():
    guest = MockGuest()
    backend = _backend(guest)
    provider = RCoreKernelToolProvider(backend)
    await provider.execute(
        "kernel.capability.create",
        {"domain_id": 3, "generation": 2, "rights": 7, "lease_ms": 5000},
        call_id="tool-call-cap",
    )
    request = next(item for item in guest.requests if item["method"] == "capability.call")
    assert request["params"] == {
        "operation": 0,
        "request": {"domain_id": 3, "generation": 2, "rights": 7, "lease_ms": 5000},
    }
    await backend.close()


@pytest.mark.asyncio
async def test_provider_rejects_invalid_agent_type_quota_and_domain_selector():
    provider = RCoreKernelToolProvider(_backend(MockGuest()))
    with pytest.raises(KernelAdapterError, match="arguments"):
        await provider.execute("kernel.agent.create", {
            "path": "initproc", "agent_type": "unknown", "context_pages": 1,
        })
    with pytest.raises(KernelAdapterError, match="arguments"):
        await provider.execute("kernel.agent.create", {
            "path": "../initproc", "agent_type": "worker", "context_pages": 1,
        })
    with pytest.raises(KernelAdapterError, match="arguments"):
        await provider.execute("kernel.domain.info", {"pid": 2, "domain_id": 1})
    with pytest.raises(KernelAdapterError, match="arguments"):
        await provider.execute("kernel.domain.info", {})


@pytest.mark.asyncio
async def test_side_effect_timeout_is_unknown_and_reconcile_replays_exact_envelope():
    calls = []
    guest = MockGuest(handlers={"agent.create": lambda params: calls.append(dict(params)) or {"pid": 51}})
    backend = _backend(guest, timeout=0.02)
    await backend.call("system.ping")
    guest.drop_next_response = True
    with pytest.raises(KernelAdapterError) as caught:
        await backend.call(
            "agent.create", {"path": "initproc", "agent_type": 2, "context_pages": 1},
            side_effect=True, idempotency_key="stable-key",
        )
    assert caught.value.code == "OUTCOME_UNKNOWN"
    request_id = caught.value.request_id
    assert request_id
    original = next(item for item in guest.requests if item["method"] == "agent.create")
    outcome = await backend.reconcile(request_id)
    assert outcome["status"] == "completed"
    assert outcome["result"]["pid"] == 51
    assert calls == [{"path": "initproc", "agent_type": 2, "context_pages": 1}]
    replay = [item for item in guest.requests if item["method"] == "agent.create"]
    assert len(replay) == 2
    assert replay[0] == replay[1]
    assert replay[1] == original
    await backend.close()


@pytest.mark.asyncio
async def test_guarded_runtime_does_not_retry_unknown_side_effect():
    guest = MockGuest()
    guest.drop_next_response = True
    provider = RCoreKernelToolProvider(_backend(guest, timeout=0.02))
    guarded = GuardedToolRuntime(delegate=provider, retries=2)

    with pytest.raises(ToolInvocationError) as caught:
        await guarded.execute(
            "kernel.agent.create",
            {"path": "initproc", "agent_type": "worker", "context_pages": 1},
            call_id="tool-call-unknown",
        )

    assert caught.value.code == "OUTCOME_UNKNOWN"
    assert caught.value.retryable is False
    assert len([request for request in guest.requests if request["method"] == "agent.create"]) == 1


@pytest.mark.asyncio
async def test_reconnect_detects_guest_reboot_and_invalidates_pending_request():
    guest = MockGuest()
    backend = _backend(guest)
    await backend.call("system.ping")
    old_boot = backend.boot_id
    await backend.close()
    guest.reboot("mock-boot-2")
    await backend.call("system.ping")
    assert old_boot != backend.boot_id
    assert backend.last_boot_changed is True
    await backend.close()


@pytest.mark.asyncio
async def test_reconcile_never_sends_mutation_that_guest_did_not_record():
    guest = MockGuest()
    backend = _backend(guest, timeout=0.02)
    await backend.call("system.ping")
    guest.drop_next_request = True
    with pytest.raises(KernelAdapterError) as caught:
        await backend.call("agent.create", {"path": "sleep"}, side_effect=True)
    request_id = caught.value.request_id
    assert request_id
    assert (await backend.reconcile(request_id))["status"] == "unknown"
    assert all(request["method"] != "agent.create" for request in guest.requests)
    await backend.close()


@pytest.mark.asyncio
async def test_reconcile_invalidates_unknown_mutation_if_bridge_process_restarts():
    calls = []
    guest = MockGuest(handlers={"agent.create": lambda params: calls.append(dict(params)) or {"pid": 61}})
    backend = _backend(guest, timeout=0.02)
    await backend.call("system.ping")
    guest.drop_next_response = True
    with pytest.raises(KernelAdapterError) as caught:
        await backend.call(
            "agent.create", {"path": "initproc", "agent_type": 2, "context_pages": 1},
            side_effect=True, idempotency_key="bridge-restart-key",
        )
    request_id = caught.value.request_id
    assert request_id
    guest.restart_bridge(bridge_pid=8)

    outcome = await backend.reconcile(request_id)

    assert outcome["status"] == "invalidated"
    assert calls == [{"path": "initproc", "agent_type": 2, "context_pages": 1}]
    await backend.close()

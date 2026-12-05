import pytest

from adapters.kernel import MockGuest, RCoreBackend, RCoreKernelToolProvider, RpcV1Codec
from adapters.kernel.protocols import KernelAdapterError
from adapters.kernel.rpc_v1 import PREFIX
from adapters.tool.audited_runtime import AuditedToolRuntime
from adapters.tool.guarded import GuardedToolRuntime, ToolInvocationError


def test_codec_handles_logs_fragmentation_and_multiple_frames():
    codec = RpcV1Codec()
    first = codec.encode({"id": "a", "result": 1})
    second = codec.encode({"id": "b", "result": 2})
    assert codec.feed(b"boot log\n" + first[:5]) == []
    assert codec.feed(first[5:] + second) == [{"id": "a", "result": 1}, {"id": "b", "result": 2}]


def test_codec_rejects_invalid_utf8_and_long_frames():
    with pytest.raises(KernelAdapterError, match="valid UTF-8"):
        RpcV1Codec().feed(PREFIX + b"\xff\n")
    with pytest.raises(KernelAdapterError):
        RpcV1Codec(max_frame_bytes=16).feed(b"x" * 17)


@pytest.mark.asyncio
async def test_backend_hello_tool_result_and_audited_scope():
    guest = MockGuest(handlers={"agent.info": lambda params: {"pid": params["pid"], "state": "ready"}})
    backend = RCoreBackend(guest.transport, abi_version="1")
    provider = RCoreKernelToolProvider(backend)
    assert provider.list_tools()[0].source == "kernel"
    audited = AuditedToolRuntime(delegate=provider, allowed_tools={"kernel.agent.info"})
    result = await audited.execute("kernel.agent.info", {"pid": 42})
    assert result.source == "kernel"
    assert result.output["state"] == "ready"
    assert result.output["boot_id"] == "mock-boot-1"
    assert len(audited.events) == 1
    with pytest.raises(Exception):
        await audited.execute("kernel.agent.create", {"path": "/x", "agent_type": "x", "context_pages": 1})
    await backend.close()


@pytest.mark.asyncio
async def test_provider_validates_schema_and_refuses_text_or_unsafe_fields():
    provider = RCoreKernelToolProvider(RCoreBackend(MockGuest().transport))
    with pytest.raises(KernelAdapterError, match="arguments"):
        await provider.execute("kernel.agent.info", {"pid": 1, "syscall_id": 4000})
    with pytest.raises(KernelAdapterError):
        await provider.run("create agent")


@pytest.mark.asyncio
async def test_side_effect_timeout_is_unknown_and_reconcile_does_not_replay():
    guest = MockGuest()
    backend = RCoreBackend(guest.transport, timeout_seconds=0.02)
    await backend.call("system.ping")
    guest.drop_next_response = True
    with pytest.raises(KernelAdapterError) as caught:
        await backend.call("agent.create", {"path": "init.elf"}, side_effect=True)
    assert caught.value.code == "OUTCOME_UNKNOWN"
    count = len([request for request in guest.requests if request.get("method") == "agent.create"])
    request_id = next(iter(backend.pending))
    outcome = await backend.reconcile(request_id)
    assert outcome["status"] == "completed"
    assert len([request for request in guest.requests if request.get("method") == "agent.create"]) == count
    await backend.close()


@pytest.mark.asyncio
async def test_guarded_runtime_preserves_unknown_outcome_without_retrying():
    guest = MockGuest()
    guest.drop_next_response = True
    provider = RCoreKernelToolProvider(RCoreBackend(guest.transport, timeout_seconds=0.02))
    guarded = GuardedToolRuntime(delegate=provider, retries=2)

    with pytest.raises(ToolInvocationError) as caught:
        await guarded.execute("kernel.agent.create", {
            "path": "init.elf", "agent_type": "worker", "context_pages": 1,
        })

    assert caught.value.code == "OUTCOME_UNKNOWN"
    assert caught.value.retryable is False
    assert len([request for request in guest.requests if request.get("method") == "agent.create"]) == 1


@pytest.mark.asyncio
async def test_reconnect_detects_boot_id_change_and_invalidates_old_requests():
    guest = MockGuest()
    backend = RCoreBackend(guest.transport)
    await backend.call("system.ping")
    old_boot = backend.boot_id
    await backend.close()
    guest.boot_id = "mock-boot-2"
    await backend.call("system.ping")
    assert old_boot != backend.boot_id
    assert backend.last_boot_changed is True
    await backend.close()

"""Opt-in OScode → Docker-published QEMU UART acceptance test."""

import asyncio
import json
import os

import pytest

from app.config import settings
from app.tools.chat_catalog import ChatToolCatalog
from app.tools.permissions import ApprovalDecision, ChatPermissionService
from app.tools.rcore_bridge import build_rcore_kernel_tool_provider
from app.tools.runtime import ToolInvocationContext
from adapters.kernel import QemuSerialTcpClient, RCoreBackend
from adapters.kernel.protocols import KernelAdapterError
from adapters.kernel.rpc_v1 import PREFIX


@pytest.mark.skipif(os.getenv("ZHIYI_AOB_QEMU_TEST") != "1", reason="requires a dedicated QEMU Guest")
@pytest.mark.asyncio
async def test_oscode_approved_agent_and_kernel_queries_on_real_qemu(monkeypatch):
    monkeypatch.setattr(settings, "RCORE_KERNEL_BRIDGE_ENABLED", True)
    provider = build_rcore_kernel_tool_provider()
    assert provider is not None
    permissions = ChatPermissionService()
    catalog = ChatToolCatalog(kernel_tool_provider=provider, permission_service=permissions,
                              legacy_terminal_enabled=False)
    queue = asyncio.Queue()
    context = ToolInvocationContext(catalog=catalog, allowed_tools=frozenset(catalog.KERNEL_TOOL_NAMES),
                                    session_id="aob-qemu-acceptance", permission_event_queue=queue)

    async def read(name, arguments):
        payload = json.loads(await context.invoke(name, arguments))
        assert payload["ok"], payload
        return payload["data"]["result"]

    async def approve(name, arguments):
        task = asyncio.create_task(read(name, arguments))
        try:
            event, data = await asyncio.wait_for(queue.get(), 5)
            assert event == "approval_required"
            assert data["approval"]["toolName"] == name
            assert data["approval"]["capabilityId"] == "rcore.mutate"
            assert not task.done()
            permissions.resolve_now(data["approval"]["approvalId"], decision=ApprovalDecision.ALLOW_ONCE,
                                    session_id=context.session_id)
            event, _ = await asyncio.wait_for(queue.get(), 5)
            assert event == "approval_resolved"
            return await task
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    try:
        ping = await read("kernel.system.ping", {})
        manifest = await read("kernel.system.capabilities", {})
        assert ping["pong"] and manifest["abi"] == {"agent": 1, "domain": 1, "capability": 1}
        created = await approve("kernel.agent.create", {
            "path": "infloop", "agent_type": "worker", "context_pages": 2,
        })
        pid = created["pid"]
        agent = await read("kernel.agent.info", {"pid": pid})
        assert (agent["pid"], agent["agent_type"], agent["context_pages"]) == (pid, 2, 2)
        domain = await read("kernel.domain.info", {"pid": pid})
        cap = await approve("kernel.capability.create", {
            "domain_id": domain["domain_id"], "generation": domain["generation"],
            "rights": 1, "lease_ms": 30_000,
        })
        assert (await read("kernel.capability.info", {"handle": cap["handle"]}))["rights"] == 1
        invalid = json.loads(await context.invoke("kernel.capability.query_domain", {
            "handle": cap["handle"], "domain_id": domain["domain_id"] + 1,
            "generation": domain["generation"],
        }))
        assert invalid["ok"] is False and (invalid["error"], invalid["errno"]) == ("NOT_AUTHORIZED", -13)
        await approve("kernel.capability.revoke", {"handle": cap["handle"]})

        # The eight-entry Guest cache must evict the first hello before reconnecting.
        for _ in range(10):
            await read("kernel.system.ping", {})
        await provider.backend.close()
        after = await read("kernel.system.ping", {})
        assert (after["boot_id"], after["bridge_pid"], after["session_id"]) == (
            ping["boot_id"], ping["bridge_pid"], ping["session_id"],
        )
        print(f"OScode → QEMU: boot={ping['boot_id']} bridge_pid={ping['bridge_pid']} "
              f"agent_pid={pid} domain_id={domain['domain_id']} errno={invalid['errno']}")
    finally:
        await provider.backend.close()


@pytest.mark.skipif(os.getenv("ZHIYI_AOB_QEMU_TEST") != "1", reason="requires a dedicated QEMU Guest")
@pytest.mark.asyncio
async def test_reconcile_replays_the_recorded_guest_result_after_response_loss():
    lost = None
    mutation_frames = []
    traffic = []

    class DropFirstMutationResponse(QemuSerialTcpClient):
        async def write_frame(self, frame):
            if frame.startswith(PREFIX) and json.loads(frame[len(PREFIX):])["method"] == "agent.create":
                mutation_frames.append(frame)
            await super().write_frame(frame)

        async def read_frame(self):
            nonlocal lost
            frame = await super().read_frame()
            traffic.append(frame)
            if frame.startswith(PREFIX) and mutation_frames and lost is None:
                message = json.loads(frame[len(PREFIX):])
                request = json.loads(mutation_frames[0][len(PREFIX):])
                if message["kind"] == "response" and message["id"] == request["id"]:
                    lost = message
                    await asyncio.Future()
            return frame

    backend = RCoreBackend(lambda: DropFirstMutationResponse(
        settings.RCORE_KERNEL_BRIDGE_HOST, settings.RCORE_KERNEL_BRIDGE_PORT,
    ))
    try:
        assert (await backend.call("system.ping"))["result"]["pong"]
        with pytest.raises(KernelAdapterError) as error:
            await backend.call("agent.create", {"path": "sleep"}, side_effect=True, timeout_seconds=4)
        assert error.value.code == "OUTCOME_UNKNOWN" and error.value.request_id
        assert lost is not None and lost["ok"], traffic[-10:]
        outcome = await backend.reconcile(error.value.request_id)
        assert outcome["status"] == "completed"
        assert outcome["result"] == lost["result"] and outcome["result"]["pid"] > 0
        assert len(mutation_frames) == 2 and mutation_frames[0] == mutation_frames[1]
    finally:
        await backend.close()

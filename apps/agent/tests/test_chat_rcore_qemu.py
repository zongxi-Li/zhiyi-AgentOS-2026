"""Opt-in OScode → Docker-published QEMU UART acceptance test."""

import asyncio
import base64
import json
import os
import platform
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.config import settings
from app.tools.chat_catalog import ChatToolCatalog
from app.tools.permissions import ApprovalDecision, ChatPermissionService
from app.tools.rcore_bridge import build_rcore_kernel_tool_provider
from app.tools.runtime import ToolInvocationContext
from adapters.kernel import QemuSerialTcpClient, RCoreBackend
from adapters.kernel.protocols import KernelAdapterError
from adapters.kernel.rpc_v1 import PREFIX


def _save_evidence(name, **observations):
    directory = os.getenv("ZHIYI_AOB_EVIDENCE_DIR")
    if not directory:
        return
    root = Path(__file__).resolve().parents[3]
    output = Path(directory)
    output.mkdir(parents=True, exist_ok=True)
    evidence = {
        "host_revision": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip(),
        "python": platform.python_version(),
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "endpoint": {"host": settings.RCORE_KERNEL_BRIDGE_HOST, "port": settings.RCORE_KERNEL_BRIDGE_PORT},
        **observations,
    }
    (output / f"{name}.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


@pytest.fixture(scope="module")
def qemu_session():
    return uuid.uuid4().hex


@pytest.mark.skipif(os.getenv("ZHIYI_AOB_QEMU_TEST") != "1", reason="requires a dedicated QEMU Guest")
@pytest.mark.asyncio
async def test_oscode_discovers_guest_tools_files_and_context(monkeypatch, qemu_session):
    monkeypatch.setattr(settings, "RCORE_KERNEL_BRIDGE_ENABLED", True)
    provider = build_rcore_kernel_tool_provider()
    assert provider is not None
    provider.backend.session_id = qemu_session
    catalog = ChatToolCatalog(kernel_tool_provider=provider, permission_service=ChatPermissionService(),
                              legacy_terminal_enabled=False)
    context = ToolInvocationContext(catalog=catalog, allowed_tools=frozenset(catalog.KERNEL_TOOL_NAMES))
    context.sdk_tools()

    async def read(name, arguments):
        payload = json.loads(await context.invoke(name, arguments))
        assert payload["ok"], payload
        return payload["data"]["result"]

    try:
        manifest = await read("kernel.system.capabilities", {})
        assert manifest["callable_tools_by_feature"]["context.query"] == ["kernel_context_query"]
        assert "tool.call" in manifest["advertised_without_chat_tool"]
        registry = {}
        for index in range(64):
            page = await read("kernel.tool.list", {"index": index})
            if page["done"]:
                assert page["descriptor"] is None and page["next_index"] is None
                break
            assert page["next_index"] == index + 1
            descriptor = page["descriptor"]
            registry[descriptor["name"]] = descriptor
        else:
            pytest.fail("Guest tool registry did not terminate")
        assert registry["read_context"]["arguments"] == [{"name": "sequence", "type": "u64", "limit": 8}]

        root = await read("kernel.fs.list", {"offset": 0})
        assert root["entries"]
        if root["has_more"]:
            second = await read("kernel.fs.list", {"offset": root["next_offset"]})
            assert second["entries"] and second["entries"] != root["entries"]

        metadata = await read("kernel.context.query", {})
        assert metadata["scope"] == "bridge_agent"
        assert 0 <= metadata["count"] <= metadata["capacity"]
        assert metadata["query_context_sequence"] == metadata["next_sequence"]
        assert "base" not in metadata and "reply_b64" not in metadata
        record = await read("kernel.context.record", {"sequence": metadata["query_context_sequence"]})
        assert record["tool_id"] == 3 and record["errno"] == 0
    finally:
        await provider.backend.close()


@pytest.mark.skipif(os.getenv("ZHIYI_AOB_QEMU_TEST") != "1", reason="requires a dedicated QEMU Guest")
@pytest.mark.asyncio
async def test_guest_watch_model_receives_worker_snapshot(monkeypatch, qemu_session):
    from app.api import chat
    from app.tools import guest_watch_report

    monkeypatch.setattr(settings, "RCORE_KERNEL_BRIDGE_ENABLED", True)
    provider = build_rcore_kernel_tool_provider()
    assert provider is not None
    provider.backend.session_id = qemu_session
    monkeypatch.setattr(chat, "_guest_kernel_provider", lambda: provider)
    monkeypatch.setattr(chat, "_watch_report", None)
    seen = []

    async def classify(content):
        seen.append(content)
        return "escalate"

    monkeypatch.setattr(guest_watch_report, "classify_watch_content", classify)
    try:
        manifest = (await provider.backend.call("system.capabilities"))["result"]
        if "agent.worker_snapshot" not in manifest["features"]:
            pytest.skip("requires the Worker snapshot Guest ABI")
        target = (await provider.execute("kernel.file.create", {"name": "worker-watch-test.txt"})).output["file_id"]
        await chat.guest_file_watch_start(chat.GuestFileWatchStart(file_id=target, generate_report=True))
        for _ in range(40):
            if (await chat.guest_file_watch_status())["state"] == "waiting":
                break
            await asyncio.sleep(0.05)
        else:
            pytest.fail("Guest did not begin waiting")
        await provider.execute("kernel.file.write_text", {"file_id": target, "content": "scheduler=alert"})
        await asyncio.wait_for(chat._watch_report.task, 15)
        status = await chat.guest_file_watch_status()
        assert status["report_state"] == "completed", status
        assert seen == ["scheduler=alert"]
        assert status["worker_bytes_read"] == 15
        assert status["worker_handle"] > 0 and status["worker_context_sequence"] > 0
        assert status["worker_lease_ms"] == 10_000
        report = (await provider.execute("kernel.file.read", {"file_id": status["report_file_id"]})).output
        assert "status=escalate" in report["content"] and "bytes_read=15" in report["content"]
    finally:
        if chat._watch_report and not chat._watch_report.task.done():
            chat._watch_report.task.cancel()
            await asyncio.gather(chat._watch_report.task, return_exceptions=True)
        await provider.backend.close()


@pytest.mark.skipif(os.getenv("ZHIYI_AOB_QEMU_TEST") != "1", reason="requires a dedicated QEMU Guest")
@pytest.mark.asyncio
async def test_selected_guest_file_watch_reports_only_its_target(monkeypatch, qemu_session):
    from app.api import chat

    monkeypatch.setattr(settings, "RCORE_KERNEL_BRIDGE_ENABLED", True)
    provider = build_rcore_kernel_tool_provider()
    assert provider is not None
    provider.backend.session_id = qemu_session
    monkeypatch.setattr(chat, "_guest_kernel_provider", lambda: provider)

    async def wait_for(state):
        for _ in range(40):
            status = await chat.guest_file_watch_status()
            if status["state"] == state:
                return status
            assert status["state"] != "failed", status
            await asyncio.sleep(0.05)
        pytest.fail(f"Watch did not enter {state}: {status}")

    try:
        manifest = (await provider.backend.call("system.capabilities"))["result"]
        if "watch.start" not in manifest["features"]:
            pytest.skip("requires the targeted file watch Guest ABI")
        target = (await provider.execute("kernel.file.create", {"name": "watch-target"})).output["file_id"]
        unrelated = (await provider.execute("kernel.file.create", {"name": "watch-unrelated"})).output["file_id"]
        await chat.guest_file_watch_start(chat.GuestFileWatchStart(file_id=target))
        await wait_for("waiting")
        await provider.execute("kernel.file.write_text", {"file_id": unrelated, "content": "unrelated"})
        await asyncio.sleep(0.1)
        assert (await chat.guest_file_watch_status())["state"] == "waiting"
        written = await provider.execute("kernel.file.write_text", {"file_id": target, "content": "scheduler=alert"})
        evidence = await wait_for("triggered")
        assert (evidence["file_id"], evidence["event_source"], evidence["version"]) == (
            target, target, written.output["version"],
        )
        assert evidence["wait_ms"] > 0 and evidence["instance"] > 0
        assert evidence["dispatches_after_resume"] == evidence["dispatches_before_wait"] + 1
        assert await chat.guest_file_watch_status() == evidence

        await chat.guest_file_watch_start(chat.GuestFileWatchStart(file_id=target))
        running = await wait_for("waiting")
        cancelled = await chat.guest_file_watch_cancel(running["watch_id"], running["boot_id"])
        assert cancelled["state"] == "cancelled"
    finally:
        await provider.backend.close()


@pytest.mark.skipif(os.getenv("ZHIYI_AOB_QEMU_TEST") != "1", reason="requires a dedicated QEMU Guest")
@pytest.mark.asyncio
async def test_guest_file_panel_reads_protected_agent_files(monkeypatch, qemu_session):
    from app.api import chat

    monkeypatch.setattr(settings, "RCORE_KERNEL_BRIDGE_ENABLED", True)
    provider = build_rcore_kernel_tool_provider()
    assert provider is not None
    provider.backend.session_id = qemu_session
    monkeypatch.setattr(chat, "_guest_kernel_provider", lambda: provider)
    try:
        created = await provider.execute("kernel.file.create", {"name": "hello_doc.txt"})
        file_id = created.output["file_id"]
        await provider.execute("kernel.file.write_text", {"file_id": file_id, "content": "helloword"})
        after = 0
        while True:
            listing = await chat.guest_agent_files(after)
            if any(entry["file_id"] == file_id and entry["name"] == "hello_doc.txt" for entry in listing["entries"]):
                break
            assert listing["next_offset"] > after
            after = listing["next_offset"]
        preview = await chat.guest_agent_file(file_id)
        assert base64.b64decode(preview["content_b64"]) == b"helloword"
    finally:
        await provider.backend.close()


@pytest.mark.skipif(os.getenv("ZHIYI_AOB_QEMU_TEST") != "1", reason="requires a dedicated QEMU Guest")
@pytest.mark.asyncio
async def test_oscode_approved_agent_and_kernel_queries_on_real_qemu(monkeypatch, qemu_session):
    monkeypatch.setattr(settings, "RCORE_KERNEL_BRIDGE_ENABLED", True)
    provider = build_rcore_kernel_tool_provider()
    assert provider is not None
    provider.backend.session_id = qemu_session
    permissions = ChatPermissionService()
    catalog = ChatToolCatalog(kernel_tool_provider=provider, permission_service=permissions,
                              legacy_terminal_enabled=False)
    queue = asyncio.Queue()
    context = ToolInvocationContext(catalog=catalog, allowed_tools=frozenset(catalog.KERNEL_TOOL_NAMES),
                                    session_id="aob-qemu-acceptance", permission_event_queue=queue)
    observations = []
    passed = False

    async def invoke(name, arguments):
        payload = json.loads(await context.invoke(name, arguments))
        observations.append({"tool": name, "arguments": arguments, "response": payload})
        return payload

    async def read(name, arguments):
        payload = await invoke(name, arguments)
        assert payload["ok"], payload
        return payload["data"]["result"]

    async def approve(name, arguments):
        task = asyncio.create_task(read(name, arguments))
        try:
            event, data = await asyncio.wait_for(queue.get(), 5)
            assert event == "approval_required"
            assert data["approval"]["toolName"] == name
            assert data["approval"]["capabilityId"] == "rcore.mutate"
            if name == "kernel.file.set_attribute":
                assert f"#{arguments['file_id']}" in data["approval"]["operationSummary"]
                assert arguments["value"] in data["approval"]["operationSummary"]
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
        assert ping["pong"]
        assert all(manifest["abi"][name] == 1 for name in ("agent", "domain", "capability"))
        if os.getenv("ZHIYI_AOB_REQUIRE_WORKER_RECEIPT") == "1":
            assert {"file.grant_read", "agent.worker_receipt"} <= set(manifest["features"])
        if os.getenv("ZHIYI_AOB_REQUIRE_FILE_ATTRIBUTES") == "1":
            assert {"file.set_attribute", "file.search", "file.grant_read"} <= set(manifest["features"])
        if os.getenv("ZHIYI_AOB_REQUIRE_LOOP_TRACE") == "1":
            assert {"agent.loop_trace", "agent.programs"} <= set(manifest["features"])
        if os.getenv("ZHIYI_AOB_REQUIRE_PROTECTED_READ") == "1":
            assert "file.read_content" in manifest["features"]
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
        invalid = await invoke("kernel.capability.query_domain", {
            "handle": cap["handle"], "domain_id": domain["domain_id"] + 1,
            "generation": domain["generation"],
        })
        assert invalid["ok"] is False and (invalid["error"], invalid["errno"]) == ("NOT_AUTHORIZED", -13)
        await approve("kernel.capability.revoke", {"handle": cap["handle"]})

        if "file.read_content" in manifest["features"]:
            source = (await approve("kernel.file.create", {"name": "react-source"}))["file_id"]
            previous_sequence = 0
            for status in ("ready", "alert"):
                await approve("kernel.file.write_text", {
                    "file_id": source, "content": f"scheduler={status}",
                })
                matches = await read("kernel.file.search", {"name": "react-source", "keyword": "scheduler"})
                assert [file["file_id"] for file in matches["files"]] == [source]
                content = await read("kernel.file.read", {"file_id": matches["files"][0]["file_id"]})
                assert content["eof"] and content["bridge_pid"] == ping["bridge_pid"]
                assert content["context_sequence"] > previous_sequence
                # Drive the next action using the actual Guest result, with no model dependency.
                report = "escalate" if content["content"] == "scheduler=alert" else "healthy"
                assert report == {"ready": "healthy", "alert": "escalate"}[status]
                target = (await approve("kernel.file.create", {"name": f"react-{report}"}))["file_id"]
                saved = await approve("kernel.file.write_text", {"file_id": target, "content": report})
                confirmed = await read("kernel.file.read", {"file_id": target})
                assert confirmed["content"] == report
                assert matches["context_sequence"] < content["context_sequence"] < saved["context_sequence"]
                assert saved["context_sequence"] < confirmed["context_sequence"]
                record = await read("kernel.context.record", {"sequence": confirmed["context_sequence"]})
                assert (record["tool_id"], record["errno"]) == (10, 0)
                previous_sequence = confirmed["context_sequence"]
                print(f"Guest ReAct tool chain: {source=} {target=} {report=}")

        if "file.grant_read" in manifest["features"]:
            programs = (await read("kernel.agent.programs", {}))["programs"]
            worker = next(program for program in programs if program["agent_type"] == "worker")
            pid = (await approve("kernel.agent.create", {
                "path": worker["path"], "agent_type": worker["agent_type"],
            }))["pid"]
            subject = await read("kernel.agent.subject", {"pid": pid})
            file_id = (await approve("kernel.file.create", {"name": "patrol"}))["file_id"]
            content = "scheduler ready: " + "巡检通过。" * 3 + " check=passed"
            written = await approve("kernel.file.write_text", {"file_id": file_id, "content": content})
            assert written["bytes_written"] == len(content.encode("utf-8")) == 75
            filters = {"name": "patrol", "keyword": "scheduler"}
            if "file.set_attribute" in manifest["features"]:
                async def set_attribute(attribute, value):
                    return await approve("kernel.file.set_attribute", {
                        "file_id": file_id, "attribute": attribute, "value": value,
                    })

                await set_attribute("kind", "report")
                await set_attribute("tags", "legacy,daily")
                updated = await set_attribute("tags", "inspection,daily")
                assert (updated["file_id"], updated["attribute"], updated["value"]) == (
                    file_id, "tags", "inspection,daily",
                )
                attribute_record = await read("kernel.context.record", {"sequence": updated["context_sequence"]})
                assert (attribute_record["tool_id"], attribute_record["errno"]) == (16, 0)
                assert (await read("kernel.file.search", {"tag": "legacy"}))["files"] == []
                with pytest.raises(KernelAdapterError) as forbidden:
                    await provider.backend.call("file.set_attribute", {
                        "file_id": file_id, "attribute": "owner", "value": "1",
                    }, side_effect=True)
                assert forbidden.value.code == "INVALID_PARAMS"
                filters = {"kind": "report", "tag": "inspection", "keyword": "scheduler"}

            page = await read("kernel.file.search", filters)
            assert [file["file_id"] for file in page["files"]] == [file_id]
            assert page["context_sequence"] > 0
            if "file.set_attribute" in manifest["features"]:
                assert (page["files"][0]["kind"], page["files"][0]["tags"]) == ("report", "inspection,daily")
                print(f"Guest file matched by kind, tag and keyword: {file_id=} {filters=}")
            domain_target = {"domain_id": subject["domain_id"], "generation": subject["generation"]}
            if "agent.worker_receipt" in manifest["features"]:
                assert (await read("kernel.agent.worker_receipt", domain_target))["receipt"] is None

            grant = await approve("kernel.file.grant_read", {
                "file_id": file_id, "pid": pid, "instance": subject["instance"], "lease_ms": 30_000,
            })
            assert grant["handle"] > 0 and grant["rights"] == ["FILE_READ"]
            assert (grant["file_id"], grant["pid"], grant["domain_id"], grant["generation"]) == (
                file_id, pid, subject["domain_id"], subject["generation"],
            )
            assert grant["lease_ms"] == 30_000 and grant["context_sequence"] > page["context_sequence"]
            record = await read("kernel.context.record", {"sequence": grant["context_sequence"]})
            assert (record["sequence"], record["tool_id"], record["errno"]) == (grant["context_sequence"], 19, 0)
            for _ in range(12):
                domain_status = await read("kernel.domain.info", {"domain_id": subject["domain_id"]})
                if domain_status["has_exit_code"]:
                    break
                await asyncio.sleep(0.1)
            assert domain_status["has_exit_code"] and domain_status["last_exit_code"] == 0, domain_status
            if "agent.worker_receipt" in manifest["features"]:
                assert record["tool_name"] == "fs_grant"
                receipt = (await read("kernel.agent.worker_receipt", domain_target))["receipt"]
                assert (receipt["pid"], receipt["instance"], receipt["file_id"], receipt["handle"], receipt["bytes_read"]) == (
                    pid, subject["instance"], file_id, grant["handle"], written["bytes_written"],
                )
                assert receipt["worker_context_sequence"] > 0
                print(
                    f"Worker file receipt: {domain_target=} {pid=} instance={receipt['instance']} "
                    f"{file_id=} handle={receipt['handle']} bytes_read={receipt['bytes_read']} "
                    f"lease_ms={grant['lease_ms']} exit_code={domain_status['last_exit_code']}"
                )
                stale = await invoke("kernel.agent.worker_receipt", {
                    **domain_target, "generation": subject["generation"] + 1,
                })
                assert not stale["ok"] and stale["errno"] == -116

        if {"file.read_content", "file.grant_read", "agent.worker_receipt"} <= set(manifest["features"]):
            sample = (await approve("kernel.file.create", {"name": "lease-probe"}))["file_id"]
            await approve("kernel.file.write_text", {"file_id": sample, "content": "scheduler ready"})
            probe = await approve("kernel.agent.create", {"path": "agent_scenario", "agent_type": "worker"})
            subject = await read("kernel.agent.subject", {"pid": probe["pid"]})
            grant = await approve("kernel.file.grant_read", {
                "file_id": sample, "pid": probe["pid"], "instance": subject["instance"], "lease_ms": 600,
            })
            for _ in range(40):
                done = await read("kernel.domain.info", {"domain_id": probe["domain_id"]})
                if done["has_exit_code"]:
                    break
                await asyncio.sleep(0.05)
            # The native probe exits zero only after asserting read=0, write=-13 and expired read=-110.
            assert done["has_exit_code"] and done["last_exit_code"] == 0, done
            evidence = await read("kernel.agent.worker_receipt", {
                "domain_id": probe["domain_id"], "generation": probe["generation"],
            })
            assert evidence["receipt"]["handle"] == grant["handle"]
            assert (await read("kernel.file.read", {"file_id": sample}))["content"] == "scheduler ready"
            print("Guest lease probe: read allowed, write denied, expired read denied")

        if "agent.loop_trace" in manifest["features"]:
            programs = (await read("kernel.agent.programs", {}))["programs"]
            monitor = next(program for program in programs if program["path"] == "agent_loop_monitor")
            started = await approve("kernel.agent.create", {
                "path": monitor["path"], "agent_type": monitor["agent_type"],
            })
            target = {"domain_id": started["domain_id"], "generation": started["generation"]}
            traces = {}
            for event in ("file_changed", "heartbeat"):
                for _ in range(24):
                    response = await read("kernel.agent.loop_trace", {**target, "event": event})
                    if response["trace"] is not None:
                        traces[event] = response["trace"]
                        break
                    await asyncio.sleep(0.05)
                trace = traces[event]
                assert trace["event"] == event and trace["wait_ms"] > 0
                assert trace["dispatches_at_wait"] == trace["dispatches_at_wake"] < trace["dispatches_at_query"]
                assert trace["match_count"] == 1 and trace["monitor_context_sequence"] > 0
                assert trace["primary_pid"] == started["pid"]
                assert trace["pid"] != trace["primary_pid"] and trace["domain_role"] == "worker"
                evidence = trace["context"]
                assert {key: evidence[key] for key in ("space", "pid", "instance", "domain_id", "generation", "sequence")} == {
                    "space": "agent_context_path",
                    "pid": trace["pid"],
                    "instance": trace["instance"],
                    "domain_id": started["domain_id"],
                    "generation": started["generation"],
                    "sequence": trace["monitor_context_sequence"],
                }
                assert evidence["version"] > 0 and evidence["timestamp_ms"] >= trace["event_timestamp_ms"]
                assert (evidence["tool_id"], evidence["errno"]) == (13, 0)
                print(f"Monitor {event}: waited {trace['wait_ms']} ms, dispatches "
                      f"{trace['dispatches_at_wait']} -> {trace['dispatches_at_wake']}, "
                      f"primary PID #{trace['primary_pid']}, worker PID #{trace['pid']}, "
                      f"Agent Context Path #{trace['context']['sequence']}")

            changed, heartbeat = traces["file_changed"], traces["heartbeat"]
            assert changed["event_source"] == changed["file_id"] == heartbeat["file_id"]
            assert changed["instance"] == heartbeat["instance"]
            assert (changed["wakeups"], heartbeat["wakeups"]) == (1, 2)
            assert changed["monitor_context_sequence"] < heartbeat["monitor_context_sequence"]
            for _ in range(12):
                done = await read("kernel.domain.info", {"domain_id": started["domain_id"]})
                if done["has_exit_code"]:
                    break
                await asyncio.sleep(0.05)
            assert done["has_exit_code"] and done["last_exit_code"] == 0
            persisted = await read("kernel.agent.loop_trace", {**target, "event": "heartbeat"})
            assert persisted["trace"] == heartbeat
            stale_trace = await invoke("kernel.agent.loop_trace", {
                **target, "generation": target["generation"] + 1, "event": "heartbeat",
            })
            assert not stale_trace["ok"] and stale_trace["errno"] == -116

        # The eight-entry Guest cache must evict the first hello before reconnecting.
        for _ in range(10):
            await read("kernel.system.ping", {})
        await provider.backend.close()
        after = await read("kernel.system.ping", {})
        assert (after["boot_id"], after["bridge_pid"], after["session_id"]) == (
            ping["boot_id"], ping["bridge_pid"], ping["session_id"],
        )
        print(f"OScode → QEMU: boot={ping['boot_id']} bridge_pid={ping['bridge_pid']} "
              f"agent_pid={agent['pid']} domain_id={domain['domain_id']} errno={invalid['errno']}")
        passed = True
    finally:
        await provider.backend.close()
        _save_evidence("kernel-acceptance", passed=passed, calls=observations,
                       records=[record.model_dump(mode="json", by_alias=True) for record in context.records],
                       audit=list(provider.backend.audit_events))


@pytest.mark.skipif(os.getenv("ZHIYI_AOB_QEMU_TEST") != "1", reason="requires a dedicated QEMU Guest")
@pytest.mark.asyncio
async def test_reconcile_replays_the_recorded_guest_result_after_response_loss(qemu_session):
    lost = None
    outcome = None
    request_id = None
    mutation_frames = []
    traffic = []
    passed = False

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
    backend.session_id = qemu_session
    try:
        assert (await backend.call("system.ping"))["result"]["pong"]
        with pytest.raises(KernelAdapterError) as error:
            await backend.call("agent.create", {"path": "sleep"}, side_effect=True, timeout_seconds=4)
        assert error.value.code == "OUTCOME_UNKNOWN" and error.value.request_id
        assert lost is not None and lost["ok"], traffic[-10:]
        request_id = error.value.request_id
        outcome = await backend.reconcile(request_id)
        assert outcome["status"] == "completed"
        assert outcome["result"] == lost["result"] and outcome["result"]["pid"] > 0
        assert len(mutation_frames) == 2 and mutation_frames[0] == mutation_frames[1]
        passed = True
    finally:
        await backend.close()
        _save_evidence("response-loss-reconciliation", passed=passed, lost_response=lost,
                       request_id=request_id, reconciliation=outcome,
                       mutation_frames=[frame.decode("utf-8") for frame in mutation_frames],
                       events=list(backend.events), audit=list(backend.audit_events))

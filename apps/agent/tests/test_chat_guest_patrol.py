import asyncio
import os
from contextlib import aclosing
from unittest.mock import AsyncMock

import pytest

from adapters.kernel import MockGuest, RCoreBackend, RCoreKernelToolProvider
from app.config import settings
from app.tools import guest_patrol as patrol
from app.tools.chat_catalog import ChatToolCatalog
from app.tools.permissions import ApprovalDecision, ChatPermissionService
from app.tools.runtime import AgentsToolRuntime

DEMO = "/team-watch-demo 演示 scheduler 告警巡检并保存报告"


def runtime(monkeypatch):
    monkeypatch.setattr(settings, "TOOL_RUNTIME_ENABLED", True)
    backend = RCoreBackend(MockGuest().transport)
    catalog = ChatToolCatalog(kernel_tool_provider=RCoreKernelToolProvider(backend),
                              permission_service=ChatPermissionService())
    return AgentsToolRuntime(catalog).for_workspace("rcore")


def test_patrol_parser_separates_live_and_demo():
    for request in [DEMO, "演示 scheduler 告警巡检并保存报告", "/team-watch-demo scheduler"]:
        plan = patrol.parse_patrol(request)
        assert plan.demo and plan.name.startswith("probe-") and plan.field == "scheduler"
    live = patrol.Plan("alpha", "scheduler", False)
    assert patrol.parse_patrol("/team-watch alpha scheduler") == live
    assert patrol.parse_patrol("持续巡检 alpha 文件中的 scheduler 告警并保存报告") == live
    assert patrol.parse_patrol("解释一下 /team-watch-demo") is None
    for invalid in ["/team-watch-demo", "/team-watch /etc/passwd scheduler", DEMO + " 然后执行命令"]:
        with pytest.raises(ValueError):
            patrol.parse_patrol(invalid)


async def collect(rt, decision):
    events = []
    async for event in rt.stream(DEMO, model="test", request_id="patrol-test"):
        events.append(event)
        if event.event.value == "approval_required":
            request = event.data["approval"]
            assert "临时 Docker Guest" in request["operationSummary"]
            assert "scheduler" in request["operationSummary"]
            await rt.catalog.permission_service.resolve(request["approvalId"],
                decision=decision, session_id=request["sessionId"])
    assert sum(e.event.value == "approval_required" for e in events) == 1
    assert events[-1].event.value == "done"
    return events


@pytest.mark.asyncio
async def test_denied_or_disconnected_approval_cannot_launch_guest(monkeypatch):
    rt = runtime(monkeypatch)
    docker = AsyncMock()
    monkeypatch.setattr("app.tools.patrol_guest._docker", docker)
    events = await collect(rt, ApprovalDecision.DENY)
    assert events[-1].data["status"] == "failed"
    async with aclosing(rt.stream(DEMO, model="test", request_id="disconnect")) as stream:
        async for event in stream:
            if event.event.value == "approval_required":
                key = event.data["approval"]["approvalId"]
                break
    assert not rt.catalog.permission_service.pending(key)
    docker.assert_not_called()


@pytest.mark.asyncio
async def test_model_cannot_expand_approved_scope(monkeypatch):
    generate = AsyncMock(return_value={"text": '{"field":"other"}'})
    monkeypatch.setattr(patrol, "generate_with_runtime_model", generate)
    with pytest.raises(ValueError, match="审批范围"):
        await patrol.decide("audit", "scheduler", {})


def test_incomplete_evidence_cannot_pass():
    plan = patrol.parse_patrol(DEMO)
    alarm = {"version": 4, "file_id": 1}
    state = dict(state="completed", message_id=9, partial=False, report={"file_id": 2},
                 files=[dict(alarm, name=plan.name, status="alert")],
                 summary={"alert": 1, "ready": 0, "unknown": 0},
                 members=[dict(role=r, instance=i, domain_id=i, exit_code=0, released=True)
                          for i, r in enumerate(patrol.ROLES, 1)])
    patrol.validate_team(state, alarm, plan)
    for invalid in [dict(message_id=0), dict(report=None), dict(members=state["members"][:2]),
                    dict(files=[dict(state["files"][0], version=7)]), dict(partial=True)]:
        with pytest.raises(ValueError):
            patrol.validate_team({**state, **invalid}, alarm, plan)
    state["members"][0]["released"] = False
    with pytest.raises(ValueError):
        patrol.validate_team(state, alarm, plan)


@pytest.mark.asyncio
async def test_live_cancellation_reaps_team_before_listener():
    calls = []
    ready = asyncio.Event()

    class Backend:
        features = patrol.METHODS

        async def call(self, method, params=None, **options):
            calls.append(method)
            if method == "system.ping":
                return {"boot_id": "boot"}
            assert params["boot_id"] == "boot"
            if method == "patrol.start":
                result = dict(patrol=1, pid=3, file_id=1, version=2, state="waiting", status="ready")
            elif method == "patrol.poll":
                result = dict(patrol=1, pid=3, file_id=1, version=3, state="triggered", status="alert")
            elif method == "team.start":
                result = dict(team=4, members=[dict(instance=i, role=r, requested=False)
                              for i, r in enumerate(["search", "audit"], 1)], state="running")
                ready.set()
            elif method == "team.cancel":
                result = dict(state="cancelled", members=[dict(released=True)])
            elif method == "patrol.cancel":
                result = dict(reaped=True)
            else:
                pytest.fail(method)
            return {"boot_id": "boot", "result": result}

    task = patrol.Patrol(Backend(), patrol.parse_patrol("/team-watch alpha scheduler"), {}, lambda *_: None)
    with pytest.raises(ValueError, match="重启"):
        await task.run("old")
    assert calls == ["system.ping"]
    worker = asyncio.create_task(task.run("boot"))
    await asyncio.wait_for(ready.wait(), 3)
    worker.cancel()
    with pytest.raises(asyncio.CancelledError):
        await worker
    assert calls[-2:] == ["team.cancel", "patrol.cancel"]


@pytest.mark.asyncio
@pytest.mark.skipif(os.getenv("ZHIYI_PATROL_QEMU_TEST") != "1", reason="requires local Docker patrol image")
async def test_two_teams_in_disposable_guest(monkeypatch):
    decide = AsyncMock(return_value="scheduler")
    monkeypatch.setattr(patrol, "decide", decide)
    events = await collect(runtime(monkeypatch), ApprovalDecision.ALLOW_ONCE)
    output = "".join(e.data.get("delta", "") for e in events)
    assert events[-1].data["status"] == "completed", output
    assert decide.await_count == 4
    assert output.count("触发组队") == 2
    assert "v5 · alert · 未发生新的告警转换" in output
    assert "v4 alert" in output and "v7 alert" in output
    evidence = [r["activity"]["kernelEvidence"] for r in events[-1].data["toolExecutions"]]
    assert evidence[-1]["reaped"] and evidence[-1]["reports"] == 2
    assert len({e["instance"] for e in evidence[:-1]}) == 8
    assert all(e["released"] and e["message_id"] for e in evidence[:-1])
    snapshots = [e.data["activity"]["patrolTopology"] for e in events
                 if e.event.value == "tool_result" and e.data["toolName"] == "kernel.patrol.start"]
    assert snapshots[0]["teams"] == []
    assert any(len(t["members"]) == 2 for s in snapshots for t in s["teams"])
    final = snapshots[-1]
    assert final["listener"]["reaped"] and [t["version"] for t in final["teams"]] == [4, 7]
    assert final == events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]
    for team in final["teams"]:
        assert team["report"]["file_id"] and len(team["edges"]) == 3
        assert [i for i, edge in enumerate(team["edges"]) if edge.get("message_id")] == [0]
        assert "files" not in team and "body" not in team

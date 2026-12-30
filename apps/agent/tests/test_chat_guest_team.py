"""P14 planning, permissions and dynamic team acceptance."""
import json
import os
from unittest.mock import AsyncMock

import pytest

from adapters.kernel import MockGuest, RCoreBackend, RCoreKernelToolProvider
from app.config import settings
from app.tools import guest_patrol as guest, team_planner as planner
from app.tools.chat_catalog import ChatToolCatalog
from app.tools.patrol_guest import demo_guest
from app.tools.permissions import ApprovalDecision, ChatPermissionService
from app.tools.runtime import AgentsToolRuntime


EXAMPLES = [
    ("演示一下，帮我找出包含 scheduler 的文件", "files", ("search",)),
    ("演示：看看 scheduler 相关记录有没有异常", "alerts", ("search", "audit")),
    ("演示：统计 scheduler 文件里有多少条告警", "summary", ("search", "audit", "summary")),
    ("演示：请检查 scheduler 的告警，汇总数量并保存报告", "report", ("search", "audit", "summary", "writer")),
]


def make_runtime(monkeypatch, backend=None):
    monkeypatch.setattr(settings, "TOOL_RUNTIME_ENABLED", True)
    if backend is None:
        backend = RCoreBackend(MockGuest().transport)
    catalog = ChatToolCatalog(kernel_tool_provider=RCoreKernelToolProvider(backend),
                              permission_service=ChatPermissionService())
    return AgentsToolRuntime(catalog).for_workspace("rcore")


def mock_planner(monkeypatch, result, field="scheduler", **extra):
    answer = {"result": result, "field": field, **extra}
    model = AsyncMock(return_value={"text": json.dumps(answer)})
    monkeypatch.setattr(planner, "generate_with_runtime_model", model)
    return model


def test_routing_keeps_other_guest_operations_separate():
    for text in ("当前目录有哪些文件", "查看内核版本", "这个程序异常了，帮我看看", "解释 scheduler 告警"):
        assert guest.parse_guest_task(text) is None
    assert isinstance(guest.parse_guest_task("演示 scheduler 告警巡检并保存报告"), guest.Plan)
    assert not guest.parse_guest_task("帮我统计 scheduler 相关文件的告警数量").demo
    assert not guest.parse_guest_task("查找 scheduler 相关文件").demo
    assert not guest.parse_guest_task("检查 scheduler 告警，不要保存报告").save
    assert not guest.parse_guest_task("检查 scheduler 告警，不需要保存报告").save
    assert guest.parse_guest_task("/team-save 检查 scheduler 告警").save
    for text in ("/team", "/team 检查 scheduler 告警并保存报告", "/team-save 删除 scheduler 文件",
                 "演示：覆盖 scheduler 告警报告", "/team-save 只读统计 scheduler 告警"):
        with pytest.raises(ValueError):
            guest.parse_guest_task(text)


@pytest.mark.parametrize("goal, result, roles", EXAMPLES)
@pytest.mark.asyncio
async def test_planner_resolves_goal_to_minimal_approved_roles(monkeypatch, goal, result, roles):
    model = mock_planner(monkeypatch, result)
    request = guest.parse_guest_task(goal)
    plan = await planner.plan_team(request, {})
    assert plan.roles == roles and plan.demo
    assert json.loads(model.await_args.kwargs["text"]) == {
        "goal": goal, "candidates": ["scheduler"], "save_requested": result == "report"}


@pytest.mark.parametrize("answer", [
    {"result": "report"}, {"result": "shell"}, {"result": "alerts", "field": "schedule"},
    {"result": "files", "field": "secret"}, {"result": "files", "command": "run"},
    {"result": "files", "roles": ["writer"]}, {"result": "files", "field": None},
])
@pytest.mark.asyncio
async def test_unsupported_model_output_is_rejected(monkeypatch, answer):
    mock_planner(monkeypatch, **answer)
    with pytest.raises(ValueError):
        await planner.plan_team(guest.parse_guest_task(EXAMPLES[0][0]), {})


async def execute(rt, goal, decision, field="scheduler"):
    events = []
    async for event in rt.stream(goal, model="test", request_id="test-team"):
        events.append(event)
        if event.event.value == "approval_required":
            a = event.data["approval"]
            assert a["toolName"] == "kernel.team.start"
            assert field in a["operationSummary"]
            await rt.catalog.permission_service.resolve(a["approvalId"], session_id=a["sessionId"],
                                                        decision=decision)
    return events


@pytest.mark.asyncio
async def test_denial_and_plan_mismatch_never_create_demo(monkeypatch):
    docker = AsyncMock()
    monkeypatch.setattr("app.tools.patrol_guest._docker", docker)
    rt = make_runtime(monkeypatch)
    mock_planner(monkeypatch, "summary")
    events = await execute(rt, EXAMPLES[3][0], ApprovalDecision.ALLOW_ONCE)
    assert events[-1].data["status"] == "failed"
    assert not any(e.event.value == "approval_required" for e in events)
    events = await execute(rt, EXAMPLES[2][0], ApprovalDecision.DENY)
    assert events[-1].data["status"] == "failed"
    assert sum(e.event.value == "approval_required" for e in events) == 1
    docker.assert_not_called()


@pytest.mark.asyncio
async def test_partial_tool_scope_cannot_launch_planner(monkeypatch):
    model = mock_planner(monkeypatch, "files")
    rt = make_runtime(monkeypatch).scoped(["kernel.file.search"])
    events = await execute(rt, EXAMPLES[0][0], ApprovalDecision.ALLOW_ONCE)
    assert events[-1].data["status"] == "failed"
    model.assert_not_called()


@pytest.mark.parametrize("goal, result, roles", EXAMPLES)
@pytest.mark.asyncio
@pytest.mark.skipif(os.getenv("ZHIYI_PATROL_QEMU_TEST") != "1", reason="requires a local P12 Docker image")
async def test_assemble_in_real_guest(monkeypatch, goal, result, roles):
    mock_planner(monkeypatch, result)
    decide = AsyncMock(return_value="scheduler")
    monkeypatch.setattr(guest, "decide", decide)
    events = await execute(make_runtime(monkeypatch), goal, ApprovalDecision.ALLOW_ONCE)
    output = "".join(e.data.get("delta", "") for e in events)
    assert events[-1].data["status"] == "completed", output
    approvals = [e.data["approval"] for e in events if e.event.value == "approval_required"]
    assert len(approvals) == 1 and ("新建一份" in approvals[0]["operationSummary"]) == (result == "report")
    assert "alpha" in output and "beta" in output and "other" not in output
    assert decide.await_count == min(2, len(roles))
    snapshot = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]
    assert snapshot["result"] == result and "listener" not in snapshot
    team, = snapshot["teams"]
    assert tuple(m["role"] for m in team["members"]) == roles
    assert all(m["released"] and m["exit_code"] == 0 for m in team["members"])
    assert len(team["edges"]) == len(roles) - 1
    assert ("report" in team) == (result == "report")
    if len(roles) > 1:
        assert team["edges"][0]["message_id"]
    if len(roles) >= 3:
        assert "告警 1，正常 1，无法判定 0" in output


@pytest.mark.asyncio
async def test_multiple_fields_are_not_silently_reduced_to_one(monkeypatch):
    model = mock_planner(monkeypatch, "summary")
    with pytest.raises(ValueError, match="一个字段"):
        await planner.plan_team(guest.parse_guest_task("统计 scheduler 和 cpu_load 的告警数量"), {})
    model.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.skipif(os.getenv("ZHIYI_PATROL_QEMU_TEST") != "1", reason="requires a local P12 Docker image")
async def test_current_guest_queries_existing_files_without_writing(monkeypatch):
    mock_planner(monkeypatch, "summary", "cpu_load")
    monkeypatch.setattr(guest, "decide", AsyncMock(return_value="cpu_load"))
    async with demo_guest() as backend:
        for name, value in (("metric_a", "cpu_load=alert"), ("metric_b", "cpu_load=ready"),
                            ("metric_c", "network=alert")):
            created = await backend.call("file.create", {"name": name}, side_effect=True)
            await backend.call("file.write_text", {"file_id": created["result"]["file_id"],
                                                  "content": value}, side_effect=True)
        spy = AsyncMock(wraps=backend.call)
        monkeypatch.setattr(backend, "call", spy)
        events = await execute(make_runtime(monkeypatch, backend), "帮我统计 cpu_load 相关记录的告警数量，不要保存报告",
                               ApprovalDecision.ALLOW_ONCE, "cpu_load")
        output = "".join(e.data.get("delta", "") for e in events)
        assert events[-1].data["status"] == "completed", output
        assert "metric_a" in output and "metric_b" in output and "metric_c" not in output
        assert "告警 1，正常 1，无法判定 0" in output
        assert {c.args[0] for c in spy.await_args_list} == {"system.ping", "team.start", "team.poll", "team.reply"}
        snapshot = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]
        assert not snapshot["demo"] and "report" not in snapshot["teams"][0]

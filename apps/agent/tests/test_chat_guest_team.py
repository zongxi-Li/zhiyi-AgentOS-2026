"""P14 planning, permissions and dynamic team acceptance."""
import json
import os
from unittest.mock import AsyncMock

import pytest

from adapters.kernel import KernelAdapterError, MockGuest, RCoreBackend, RCoreKernelToolProvider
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
    need = {"files": "find", "alerts": "check", "summary": "count", "report": "save"}.get(result, result)
    answer = {"capabilities": [need], "field": field, **extra}
    model = AsyncMock(return_value={"text": json.dumps(answer)})
    monkeypatch.setattr(planner, "generate_with_runtime_model", model)
    return model


def test_routing_keeps_other_guest_operations_separate():
    for text in ("当前目录有哪些文件", "查看内核版本", "这个程序异常了，帮我看看", "解释 scheduler 告警"):
        assert guest.parse_guest_task(text) is None
    assert isinstance(guest.parse_guest_task("演示 scheduler 告警巡检并保存报告"), guest.Plan)
    assert not guest.parse_guest_task("帮我统计 scheduler 相关文件的告警数量").demo
    assert not guest.parse_guest_task("查找 scheduler 相关文件").demo
    assert guest.parse_guest_task("交叉核验 scheduler 告警").verify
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
        "goal": goal, "candidates": ["scheduler"], "save_requested": result == "report",
        "verify_requested": False}


@pytest.mark.parametrize("answer", [
    {"result": "report"}, {"result": "shell"}, {"result": "alerts", "field": "schedule"},
    {"result": "files", "field": "secret"}, {"result": "files", "command": "run"},
    {"result": "files", "roles": ["writer"]}, {"result": "files", "field": None},
    {"result": "files", "capabilities": ["verify"]}, {"result": "files", "capabilities": ["find", "find"]},
    {"result": "files", "capabilities": ["find", "writer"]}, {"result": "files", "capabilities": "find"},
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
        methods = {"system.ping", "team.start", "team.poll", "team.reply"}
        if "team.registry" in backend.features:
            methods.add("team.registry")
        if "team.admit" in backend.features:
            methods.add("team.admit")
            if "team.resume" in backend.features:
                methods.add("team.resume")
        elif "team.plan" in backend.features:
            methods.add("team.plan")
        assert {c.args[0] for c in spy.await_args_list} == methods
        snapshot = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]
        assert not snapshot["demo"] and "report" not in snapshot["teams"][0]


CROSS = "演示：统计 scheduler 告警，交叉核验并保存报告"


@pytest.mark.asyncio
async def test_verify_needs_both_reducers_and_no_downgrade(monkeypatch):
    request = guest.parse_guest_task(CROSS)
    mock_planner(monkeypatch, "report", capabilities=["save", "verify", "find"])
    plan = await planner.plan_team(request, {})
    assert plan.capabilities == ("find", "verify", "save")
    assert plan.roles == ("search", "audit", "summary", "counter", "writer")
    assert plan.fallback is None
    mock_planner(monkeypatch, "report")
    with pytest.raises(ValueError, match="交叉核验"):
        await planner.plan_team(request, {})


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy", [True, False])
async def test_preflight_rejects_missing_or_wrong_registry_before_sample_writes(legacy):
    backend = AsyncMock()
    backend.features = guest.METHODS | {"file.create", "file.write_text"}
    if not legacy:
        backend.features.add("team.plan")
    backend.call.return_value = {"boot_id": "test", "result": {"roles": ["search"], "fallback": None}}
    task = guest.Patrol(backend, planner.TeamPlan("scheduler", ("verify", "save"), True), {}, lambda *_: None)
    with pytest.raises(ValueError, match="不支持交叉核验|选型与审批"):
        await task.run(None)
    assert [c.args[0] for c in backend.call.await_args_list] == (
        ["system.ping"] if legacy else ["system.ping", "team.plan"])


@pytest.mark.asyncio
@pytest.mark.skipif(os.getenv("ZHIYI_P14_QEMU_TEST") != "1", reason="requires P14 Docker images")
@pytest.mark.parametrize("image,cross,success", [
    ("p14", True, True), ("p14-fault", False, True), ("p14-fault", True, False), ("p14-disagree", True, False),
])
async def test_guest_capability_selection(monkeypatch, image, cross, success):
    if ENABLE_P1417:
        image = image.replace("p14", "p1417")
    elif ENABLE_P1413:
        image = image.replace("p14", "p1413")
    elif ENABLE_P1412:
        image = image.replace("p14", "p1412")
    elif ENABLE_P1411:
        image = image.replace("p14", "p1411")
    elif ENABLE_P1410:
        image = image.replace("p14", "p1410")
    elif ENABLE_P149:
        image = image.replace("p14", "p149")
    elif ENABLE_P148:
        image = image.replace("p14", "p148")
    elif ENABLE_P147:
        image = image.replace("p14", "p147")
    elif ENABLE_P146:
        image = image.replace("p14", "p146")
    elif ENABLE_P145:
        image = image.replace("p14", "p145")
    elif os.getenv("ZHIYI_P144_QEMU_TEST") == "1":
        image = image.replace("p14", "p144")
    elif os.getenv("ZHIYI_P143_QEMU_TEST") == "1":
        image = image.replace("p14", "p143")
    monkeypatch.setattr(settings, "RCORE_PATROL_DEMO_IMAGE", "rcore-oscode-guest:" + image)
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", "rcore-oscode-guest:" + image)
    mock_planner(monkeypatch, "report", capabilities=["save", "verify"] if cross else ["save"])
    monkeypatch.setattr(guest, "decide", AsyncMock(return_value="scheduler"))
    events = await execute(make_runtime(monkeypatch), CROSS if cross else EXAMPLES[3][0], ApprovalDecision.ALLOW_ONCE)
    output = "".join(e.data.get("delta", "") for e in events)
    assert events[-1].data["status"] == ("completed" if success else "failed"), output
    team, = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]["teams"]
    members = {m["role"]: m for m in team["members"]}
    assert all(m["released"] for m in members.values())
    assert ("writer" in members) == ("report" in team) == success
    assert bool(team.get("verified")) == (success and cross)
    assert "counter" in members
    if ENABLE_P149:
        for role, member in members.items():
            assert member["program"] == f"team_{role}"
            if success:
                assert member["registered"] is True
    if not success:
        assert "已回读" not in output and "交叉核验通过" not in output
        if image.endswith("-disagree"):
            assert "两路统计结果不一致" in output
            assert all(m["exit_code"] == 0 for m in members.values())
        return
    assert "告警 1，正常 1" in output
    edges = {(e["source"], e["target"]) for e in team["edges"]}
    for role in ("summary", "counter"):
        parent = "summary" if not cross and role == "counter" else "audit"
        assert (members[parent]["instance"], members[role]["instance"]) in edges
        assert ((members[role]["instance"], members["writer"]["instance"]) in edges) == (cross or role == "counter")
    if not cross:
        assert team["retried"] == members["summary"]["instance"]
        assert members["summary"]["exit_code"] == -11
        assert "已由独立计数接替" in output


@pytest.mark.asyncio
async def test_budget_and_verification_constraints_are_not_chosen_by_the_model(monkeypatch):
    model = mock_planner(monkeypatch, "report", capabilities=["verify", "save"])
    request = guest.parse_guest_task("演示：统计 scheduler 告警，优先交叉核验并保存报告，最多用 4 个智能体")
    plan = await planner.plan_team(request, {})
    assert json.loads(model.await_args.kwargs["text"])["candidates"] == ["scheduler"]
    assert plan.limit == 4 and plan.prefer
    mandatory = guest.parse_guest_task(request.goal + "，禁止降级")
    assert mandatory.save and mandatory.verify and not mandatory.prefer
    reduced = dict(budget=4, free=2, capacity=64, peak=2, mode="reduced", planned=4,
                   roles=["search", "audit", "summary", "writer"], fallback=None)
    selected = plan.resolve_admission(reduced)
    assert selected.result == "report" and not selected.verify and not selected.fallback
    strict = await planner.plan_team(guest.parse_guest_task(CROSS + "，预算四个角色"), {})
    for bad in [dict(reduced, free=1), dict(reduced, budget=5), dict(reduced, fallback="counter"),
                dict(reduced, planned=True), dict(reduced, roles=["writer"])]:
        with pytest.raises(ValueError):
            plan.resolve_admission(bad)
    with pytest.raises(ValueError):
        strict.resolve_admission(reduced)
    for clause in ("最多0个实例", "预算6名智能体", "最多2个角色，最多4个角色", "预算待定"):
        with pytest.raises(ValueError):
            guest.parse_guest_task(CROSS + clause)


ENABLE_P146 = os.getenv("ZHIYI_P146_QEMU_TEST") == "1"
ENABLE_P147 = os.getenv("ZHIYI_P147_QEMU_TEST") == "1"
ENABLE_P148 = os.getenv("ZHIYI_P148_QEMU_TEST") == "1"
ENABLE_P149 = os.getenv("ZHIYI_P149_QEMU_TEST") == "1"
ENABLE_P1410 = os.getenv("ZHIYI_P1410_QEMU_TEST") == "1"
ENABLE_P1411 = os.getenv("ZHIYI_P1411_QEMU_TEST") == "1"
ENABLE_P1412 = os.getenv("ZHIYI_P1412_QEMU_TEST") == "1"
ENABLE_P1413 = os.getenv("ZHIYI_P1413_QEMU_TEST") == "1"
ENABLE_P1417 = os.getenv("ZHIYI_P1417_QEMU_TEST") == "1"
P1412 = "rcore-oscode-guest:p1417" if ENABLE_P1417 else (
    "rcore-oscode-guest:p1413" if ENABLE_P1413 else "rcore-oscode-guest:p1412")
P1410 = P1412 if ENABLE_P1412 else ("rcore-oscode-guest:p1411" if ENABLE_P1411 else "rcore-oscode-guest:p1410")
P149 = P1410 if ENABLE_P1410 else "rcore-oscode-guest:p149"
P148 = P149 if ENABLE_P149 else "rcore-oscode-guest:p148"
P147 = P148 if ENABLE_P148 else "rcore-oscode-guest:p147"
P146 = P147 if ENABLE_P147 else "rcore-oscode-guest:p146"
P145 = P146 if ENABLE_P146 else "rcore-oscode-guest:p145"
ENABLE_P145 = os.getenv("ZHIYI_P145_QEMU_TEST") == "1"
requires_p145 = pytest.mark.skipif(not ENABLE_P145, reason="requires P14-5 images")
P144 = P145 if ENABLE_P145 else "rcore-oscode-guest:p144"
BUDGET_IMAGE = P144 if os.getenv("ZHIYI_P144_QEMU_TEST") == "1" else "rcore-oscode-guest:p143"
requires_p144 = pytest.mark.skipif(os.getenv("ZHIYI_P144_QEMU_TEST") != "1", reason="requires P14-4 images")
requires_p143 = pytest.mark.skipif(os.getenv("ZHIYI_P143_QEMU_TEST") != "1", reason="requires P14-3 images")


@pytest.mark.asyncio
@requires_p143
@pytest.mark.parametrize("budget,optional,fault,mode,success", [
    (5, True, False, "cross", True), (4, True, False, "reduced", True),
    (4, False, False, "blocked_budget", False), (3, True, False, "blocked_budget", False),
    (4, True, True, "reduced", False),
])
async def test_resource_aware_assembly(monkeypatch, budget, optional, fault, mode, success):
    image = BUDGET_IMAGE + ("-fault" if fault else "")
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", image)
    mock_planner(monkeypatch, "report", capabilities=["verify", "save"])
    decide = AsyncMock(return_value="scheduler")
    monkeypatch.setattr(guest, "decide", decide)
    policy = "优先" if optional else "必须"
    goal = f"演示：统计 scheduler 告警，{policy}交叉核验并保存报告，最多用 {budget} 个智能体"
    events = await execute(make_runtime(monkeypatch), goal, ApprovalDecision.ALLOW_ONCE)
    output = "".join(e.data.get("delta", "") for e in events)
    assert events[-1].data["status"] == ("completed" if success else "failed"), output
    snap = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]
    assert snap["admission"]["mode"] == mode
    assert snap["admission"]["peak"] == 2
    if mode.startswith("blocked"):
        assert not snap["teams"] and not snap["roles"]
        decide.assert_not_awaited()
        return
    team, = snap["teams"]
    assert len(team["members"]) <= budget
    assert all(m["released"] for m in team["members"])
    assert bool(team.get("verified")) == (mode == "cross")
    assert bool(team.get("report")) == success
    if fault:
        assert [m["role"] for m in team["members"]] == ["search", "audit", "summary"]
        assert team["members"][-1]["exit_code"] == -11


@pytest.mark.asyncio
@requires_p143
async def test_admission_rechecks_real_domain_table_at_start(monkeypatch):
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", BUDGET_IMAGE)
    async with demo_guest(verify=True) as backend:
        boot = (await backend.call("system.ping"))["boot_id"]
        args = dict(boot_id=boot, needs="verify,save", budget=5, prefer=0)

        async def preview():
            return (await backend.call("team.admit", args))["result"]

        before = await preview()
        assert before["mode"] == "cross" and 2 <= before["free"] <= 64
        # Exited processes still occupy slots until their owner releases them.
        ids = []
        for _ in range(before["free"] - 1):
            created = await backend.call("agent.create", {"path": "hello_world", "context_pages": 1},
                                         side_effect=True)
            ids.append(created["result"]["domain_id"])
        with pytest.raises(KernelAdapterError) as error:
            await backend.call("team.start", dict(args, expected="cross"), side_effect=True)
        assert error.value.code == "TEAM_CAPACITY"
        low = await preview()
        assert low["free"] == 1 and low["mode"] == "blocked_domains" and not low["roles"]
        await backend.call("domain.release", {"domain_id": ids[0]}, side_effect=True)
        restored = await preview()
        assert restored["free"] == 2 and restored["mode"] == "cross"


@pytest.mark.parametrize("condition", ["至少0条告警才", "至少5条告警才", "少于2条才", "超过3条才", "无告警时", "没有告警才", "未发现告警才"])
def test_unsupported_conditions_do_not_authorize_unconditional_reports(condition):
    with pytest.raises(ValueError):
        guest.parse_guest_task(f"统计 scheduler 告警，{condition}保存报告")


@pytest.mark.asyncio
async def test_conditional_report_requires_checkpoint_before_demo_writes(monkeypatch):
    model = mock_planner(monkeypatch, "report")
    req = guest.parse_guest_task("演示：统计 scheduler 告警，至少 2 条告警才保存报告")
    plan = await planner.plan_team(req, {})
    assert json.loads(model.await_args.kwargs["text"])["candidates"] == ["scheduler"]
    assert plan.min_alerts == 2 and plan.without_writer().result == "summary"
    backend = AsyncMock()
    backend.features = guest.METHODS | {"file.create", "file.write_text", "team.plan", "team.admit"}
    backend.call.return_value = {"boot_id": "test"}
    with pytest.raises(ValueError, match="team.resume"):
        await guest.Patrol(backend, plan, {}, lambda *_: None).run(None)
    assert [c.args[0] for c in backend.call.await_args_list] == ["system.ping"]


@pytest.mark.asyncio
@requires_p144
@pytest.mark.parametrize("condition,threshold,fault", [
    ("至少 2 条告警才", 2, False), ("有告警才", 1, False), ("至少两条告警才", 2, True),
])
async def test_revise_writer_after_audit(monkeypatch, condition, threshold, fault):
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", P144 + ("-fault" if fault else ""))
    mock_planner(monkeypatch, "report", capabilities=["save"] if fault else ["verify", "save"])
    monkeypatch.setattr(guest, "decide", AsyncMock(return_value="scheduler"))
    policy = "最多用4个智能体" if fault else "交叉核验"
    events = await execute(make_runtime(monkeypatch), f"演示：统计 scheduler 告警，{policy}，{condition}保存报告",
                           ApprovalDecision.ALLOW_ONCE)
    output = "".join(e.data.get("delta", "") for e in events)
    approval, = [e.data["approval"] for e in events if e.event.value == "approval_required"]
    assert f"至少 {threshold} 条" in approval["operationSummary"]
    assert events[-1].data["status"] == "completed", output
    team, = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]["teams"]
    revision = team["revision"]
    assert revision["alerts"] == 1 and revision["min_alerts"] == threshold
    assert revision["phase"] == ("single" if fault else "parallel")
    assert revision["skip_writer"] == ("未创建报告" in output) == (threshold == 2)
    assert ("report" in team) == any(m["role"] == "writer" for m in team["members"]) == (threshold == 1)
    assert all(m["released"] for m in team["members"])
    assert bool(team.get("verified")) == (not fault)
    if fault:
        assert len(team["members"]) == 4 and team["retried"] == team["members"][2]["instance"]


@pytest.mark.asyncio
@requires_p144
@pytest.mark.parametrize("disagree", [False, True])
async def test_resume_under_real_domain_pressure(monkeypatch, disagree):
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", P144 + ("-disagree" if disagree else ""))
    mock_planner(monkeypatch, "report", capabilities=["verify", "save"])
    monkeypatch.setattr(guest, "decide", AsyncMock(return_value="scheduler"))
    async with demo_guest(verify=True) as backend:
        call = backend.call
        boot = (await call("system.ping"))["boot_id"]
        args = dict(boot_id=boot, needs="verify,save", budget=5, prefer=0)
        free = (await call("team.admit", args))["result"]["free"]
        for name, value in (("a1", "alert"), ("a2", "ready")):
            created = await call("file.create", {"name": name}, side_effect=True)
            await call("file.write_text", {"file_id": created["result"]["file_id"],
                                           "content": "scheduler=" + value}, side_effect=True)

        async def pressure(method, params=None, **kwargs):
            if method != "team.resume":
                return await call(method, params, **kwargs)
            with pytest.raises(KernelAdapterError) as stale:
                await call(method, dict(params, message_id=params["message_id"] + 1), **kwargs)
            assert stale.value.code == "TEAM_STALE"
            ids = []
            for _ in range(free):
                created = await call("agent.create", {"path": "hello_world", "context_pages": 1}, side_effect=True)
                ids.append(created["result"]["domain_id"])
            response = await call(method, params, **kwargs)
            assert response["result"]["revision"]["phase"] == "waiting"
            with pytest.raises(KernelAdapterError):
                await call(method, params, **kwargs)
            await call("domain.release", {"domain_id": ids[0]}, side_effect=True)
            return response

        monkeypatch.setattr(backend, "call", pressure)
        events = await execute(make_runtime(monkeypatch, backend), CROSS.split("：")[1], ApprovalDecision.ALLOW_ONCE)
        output = "".join(e.data.get("delta", "") for e in events)
        assert events[-1].data["status"] == ("failed" if disagree else "completed"), output
        team, = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]["teams"]
        assert team["revision"] == dict(phase="serial", free=1, waited=True, alerts=1, min_alerts=0, skip_writer=False)
        assert all(m["released"] for m in team["members"])
        assert bool(team.get("verified")) == bool(team.get("report")) == (not disagree)
        if disagree:
            assert "两路统计结果不一致" in output and not any(m["role"] == "writer" for m in team["members"])
        ids = [m["instance"] for m in team["members"]]
        assert [(e["source"], e["target"]) for e in team["edges"]] == list(zip(ids, ids[1:]))


def test_resume_receipts_cannot_rewrite_the_checkpoint():
    initial = {3: "search", 4: "audit"}
    state = dict(state="running", message_id=9,
                 members=[dict(instance=i, released=True, exit_code=0) for i in initial],
                 revision=dict(phase="checkpoint", free=0, waited=False, alerts=1, min_alerts=2, skip_writer=True))
    previous = guest.validate_revision(state, None, 2, True, initial, set(initial))
    for overrides in ({}, {"phase": "single", "free": 2}, {"phase": "parallel", "free": 1},
                      {"phase": "parallel", "free": 2, "alerts": 2, "skip_writer": False},
                      {"phase": "parallel", "free": 2, "min_alerts": 1, "skip_writer": False}):
        altered = dict(state, revision={**state["revision"], **overrides})
        with pytest.raises(ValueError):
            guest.validate_revision(altered, previous, 2, True, initial, set(initial))
    state["members"][1]["released"] = False
    with pytest.raises(ValueError):
        guest.validate_revision(state, None, 2, True, initial, set(initial))


ADAPT = "演示：统计 scheduler 告警并保存报告，复核后自主重规划，可靠性优先"


@pytest.mark.asyncio
async def test_adaptive_planning_separates_user_preference_from_approval(monkeypatch):
    model = mock_planner(monkeypatch, "report")
    plan = await planner.plan_team(guest.parse_guest_task(ADAPT), {})
    first = json.loads(model.await_args.kwargs["text"])
    assert "可靠性优先" not in first["goal"] and not first["verify_requested"]
    assert plan.adaptive == "accuracy" and not plan.verify and "独立计数" in plan.chain
    for clause in ("必须交叉核验", "禁止自主重规划", "效率优先"):
        with pytest.raises(ValueError):
            guest.parse_guest_task(ADAPT + "，" + clause)
    assert guest.parse_guest_task("统计 scheduler 告警，自主决定是否交叉核验").adaptive == "balanced"
    backend = AsyncMock()
    backend.features = guest.METHODS | {"team.admit", "team.plan", "team.resume", "file.create", "file.write_text"}
    backend.call.return_value = {"boot_id": "test"}
    with pytest.raises(ValueError, match="team.replan"):
        await guest.Patrol(backend, plan, {}, lambda *_: None).run(None)
    assert [c.args[0] for c in backend.call.await_args_list] == ["system.ping"]


@pytest.mark.asyncio
@requires_p145
@pytest.mark.parametrize("choice,clause,variant", [
    ("verify", "", ""), ("count", "", ""), ("verify", "，最多用4个智能体", ""),
    ("verify", "", "-disagree"), ("verify", "", "-fault"), ("save", "", ""), ("timeout", "", ""),
])
async def test_adaptive_checkpoint_in_qemu(monkeypatch, choice, clause, variant):
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", P145 + variant)
    model = mock_planner(monkeypatch, "report")
    second = TimeoutError() if choice == "timeout" else {"text": json.dumps({"choice": choice})}
    model.side_effect = [model.return_value, second]
    monkeypatch.setattr(guest, "decide", AsyncMock(return_value="scheduler"))
    events = await execute(make_runtime(monkeypatch), ADAPT + clause, ApprovalDecision.ALLOW_ONCE)
    approval, = [e.data["approval"] for e in events if e.event.value == "approval_required"]
    assert "自主重规划" in approval["operationSummary"]
    output = "".join(e.data.get("delta", "") for e in events)
    ok = not variant and choice in ("verify", "count")
    assert events[-1].data["status"] == ("completed" if ok else "failed"), output
    team, = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]["teams"]
    assert all(m["released"] for m in team["members"])
    assert bool(team.get("report")) == any(m["role"] == "writer" for m in team["members"]) == ok
    if clause:
        assert model.await_count == 1 and not team["replan"]["can_verify"]
        assert team["replan"]["choice"] == "count" and "未调用重规划模型" in output
        return
    assert model.await_count == 2
    assert json.loads(model.await_args.kwargs["text"]) == {
        "priority": "可靠性优先", "alerts": 1, "matches": 2, "unknown": 0, "partial": False,
        "free_domains": 63, "write_planned": True, "remaining_launches": 3}
    if choice in ("save", "timeout"):
        assert len(team["members"]) == 2 and team["state"] == "cancelled"
        assert ("超时" if choice == "timeout" else "超出批准范围") in output
        return
    assert team["replan"]["choice"] == choice
    assert any(m["role"] == "counter" for m in team["members"]) == (choice == "verify")
    assert bool(team.get("verified")) == (choice == "verify" and ok)


@pytest.mark.asyncio
@requires_p145
@pytest.mark.parametrize("skip", [True, False])
async def test_replan_rpc_budget_and_one_shot_binding(monkeypatch, skip):
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", P145)
    model = mock_planner(monkeypatch, "report")
    model.side_effect = [model.return_value, {"text": '{"choice":"verify"}'}]
    monkeypatch.setattr(guest, "decide", AsyncMock(return_value="scheduler"))
    async with demo_guest(verify=True) as backend:
        call = backend.call
        seen = []

        async def guarded(method, params=None, **kwargs):
            if method != "team.replan":
                return await call(method, params, **kwargs)
            seen.append(method)
            assert kwargs["side_effect"]
            with pytest.raises(KernelAdapterError):
                await call("team.resume", {k: v for k, v in params.items() if k != "choice"}, side_effect=True)
            for invalid in (dict(params, choice="save"), dict(params, message_id=params["message_id"] + 1),
                            dict(params, budget=5)):
                with pytest.raises(KernelAdapterError):
                    await call(method, invalid, **kwargs)
            if not skip:
                with pytest.raises(KernelAdapterError) as rejected:
                    await call(method, dict(params, choice="verify"), **kwargs)
                assert rejected.value.code == "TEAM_BUDGET"
            result = await call(method, params, **kwargs)
            with pytest.raises(KernelAdapterError):
                await call(method, params, **kwargs)
            return result

        monkeypatch.setattr(backend, "call", guarded)
        write = "至少2条告警才保存报告" if skip else "保存报告"
        events = await execute(make_runtime(monkeypatch, backend),
                               f"统计 scheduler 告警，{write}，自主重规划，最多用4个智能体", ApprovalDecision.ALLOW_ONCE)
        output = "".join(e.data.get("delta", "") for e in events)
        assert events[-1].data["status"] == "completed", output
        team, = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]["teams"]
        assert seen == ["team.replan"] and len(team["members"]) == 4
        assert team["replan"]["can_verify"] == bool(team.get("verified")) == skip
        assert bool(team.get("report")) != skip


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [
    '{"choice":"count","choice":"verify"}', '{"choice":"count","save":true}', '["verify"]', 'null',
])
async def test_model_cannot_supply_extra_replan_instructions(monkeypatch, answer):
    model = AsyncMock(return_value={"text": answer})
    monkeypatch.setattr(planner, "generate_with_runtime_model", model)
    req = guest.parse_guest_task("统计 scheduler 告警，复核后自主重规划，不要保存报告")
    assert req.adaptive and not req.save
    offer = dict(matches=2, free=1, unknown=0, can_verify=True)
    with pytest.raises(ValueError, match="超出批准范围"):
        await planner.replan_team(planner.TeamPlan("scheduler", ("count",), False, adaptive=req.adaptive),
                                  offer, 1, False, {})


@pytest.mark.asyncio
@requires_p145
async def test_adaptive_read_only_in_qemu(monkeypatch):
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", P145)
    model = mock_planner(monkeypatch, "summary")
    model.side_effect = [model.return_value, {"text": '{"choice":"verify"}'}]
    monkeypatch.setattr(guest, "decide", AsyncMock(return_value="scheduler"))
    events = await execute(make_runtime(monkeypatch), "演示：统计 scheduler 告警，只读，复核后自主重规划，效率优先",
                           ApprovalDecision.ALLOW_ONCE)
    output = "".join(e.data.get("delta", "") for e in events)
    assert events[-1].data["status"] == "completed", output
    topology = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]
    assert topology["priority"] == "效率优先"
    team, = topology["teams"]
    assert team["verified"] and "report" not in team
    assert [m["role"] for m in team["members"]] == ["search", "audit", "summary", "counter"]
    assert not json.loads(model.await_args.kwargs["text"])["write_planned"]


@pytest.mark.asyncio
@pytest.mark.parametrize("override", [{"permission": "new_report"}, {"inputs": ["save"]},
                                      {"domains": True}, {"context_pages": 9}, {"role": "writer"}])
async def test_discovery_rejects_invalid_registry(override):
    backend = AsyncMock()
    backend.features = {"team.registry"}
    spec = dict(role="search", capability="find", inputs=[], output="files", permission="index",
                action="keyword", domains=1, context_pages=4)
    backend.call.return_value = {"boot_id": "b", "result": {"version": 1, "agents": [{**spec, **override}]}}
    with pytest.raises(ValueError, match="能力"):
        await planner.discover_team(backend, "b")


@pytest.mark.asyncio
@pytest.mark.skipif(not ENABLE_P146, reason="requires P14-6 images")
@pytest.mark.parametrize("readonly", [False, True])
async def test_discover_real_registry_before_planning(monkeypatch, readonly):
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", P146 + ("-readonly" if readonly else ""))
    monkeypatch.setattr(guest, "decide", AsyncMock(return_value="scheduler"))
    async with demo_guest(verify=True) as backend:
        boot = (await backend.call("system.ping"))["boot_id"]
        catalog = await planner.discover_team(backend, boot)
        assert ("save" in catalog) != readonly
        if ENABLE_P149:
            assert {a["program"] for a in catalog.values()} == {
                "team_search", "team_audit", "team_counter", "team_summary",
            } | (set() if readonly else {"team_writer"}) | ({"ext_triage"} if ENABLE_P1413 else set())
        if readonly:
            with pytest.raises(KernelAdapterError) as error:
                await backend.call("team.start", dict(boot_id=boot, needs="save"), side_effect=True)
            assert error.value.code == "TEAM_UNAVAILABLE"
            denied = mock_planner(monkeypatch, "report")
            events = await execute(make_runtime(monkeypatch, backend), "统计 scheduler 告警并保存报告",
                                   ApprovalDecision.ALLOW_ONCE)
            assert events[-1].data["status"] == "failed" and not denied.await_count
            assert not any(e.event.value == "approval_required" for e in events)
        model = mock_planner(monkeypatch, "summary")
        events = await execute(make_runtime(monkeypatch, backend), "统计 scheduler 告警，只读",
                               ApprovalDecision.ALLOW_ONCE)
        assert events[-1].data["status"] == "completed", "".join(e.data.get("delta", "") for e in events)
        payload = json.loads(model.await_args.kwargs["text"])
        snap = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]
        assert payload["available_agents"] == snap["registry"] == list(catalog.values())
        assert all(m["released"] for m in snap["teams"][0]["members"])
        altered = {**catalog, "fake": {}}
        plan = planner.TeamPlan("scheduler", ("count",), False)
        with pytest.raises(ValueError, match="能力表发生变化"):
            await guest.Patrol(backend, plan, {}, lambda *_: None).run(boot, altered)


DIAMOND = dict(find=[], check=["find"], count=["check"], verify=["check"], save=["count", "verify"])


@pytest.mark.parametrize("bad", [dict(check=["count"]), dict(save=["count"]), dict(verify=["verify"]),
                                  dict(save=["count", "verify", "verify"]), dict(delete=[]), dict(count=[])])
def test_graph_rejects_invalid_dependencies(bad):
    plan = planner.TeamPlan("scheduler", ("verify", "save"), True)
    with pytest.raises(ValueError, match="依赖图"):
        planner.compile_graph(plan, {**DIAMOND, **bad}, "auto")


@pytest.mark.asyncio
@pytest.mark.skipif(not ENABLE_P147, reason="requires P14-7")
@pytest.mark.parametrize("serial,variant", [(False, ""), (True, ""), (True, "-disagree")])
async def test_model_graph_controls_real_execution(monkeypatch, serial, variant):
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", P147 + variant)
    graph = dict(DIAMOND, verify=["count"], save=["verify"]) if serial else DIAMOND
    mock_planner(monkeypatch, "report", capabilities=["verify", "save"], graph=graph)
    monkeypatch.setattr(guest, "decide", AsyncMock(return_value="scheduler"))
    order = "串行" if serial else "并行"
    events = await execute(make_runtime(monkeypatch), f"演示：按依赖图统计 scheduler 告警，{order}交叉核验并保存报告",
                           ApprovalDecision.ALLOW_ONCE)
    output = "".join(e.data.get("delta", "") for e in events)
    assert events[-1].data["status"] == ("failed" if variant else "completed"), output
    snap = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]
    assert snap["admission"]["graph"] == ("0,1,2,4,8" if serial else "0,1,2,2,12")
    team, = snap["teams"]
    assert team["revision"]["free"] >= 2
    assert team["revision"]["phase"] == ("serial" if serial else "parallel")
    assert bool(team.get("report")) == bool(team.get("verified")) == (not variant)
    assert all(m["released"] for m in team["members"])
    assert any(m["role"] == "writer" for m in team["members"]) == (not variant)


@pytest.mark.asyncio
@pytest.mark.skipif(not ENABLE_P147, reason="requires P14-7")
async def test_guest_validates_graph_on_preview_and_launch(monkeypatch):
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", P147)
    async with demo_guest(verify=True) as backend:
        boot = (await backend.call("system.ping"))["boot_id"]
        args = dict(boot_id=boot, needs="verify,save", budget=5, prefer=0)
        preview = (await backend.call("team.graph", dict(args, graph="0,1,2,2,12")))["result"]
        assert preview["mode"] == "cross" and not preview["serial_edge"]
        for graph in ["0,1,2,2,4", "0,1,8,4,12", "0,1,2", "0,1,2,2,12,8"]:
            for method in ("team.graph", "team.start"):
                params = dict(args, graph=graph)
                if method == "team.start":
                    params.update(expected="cross", min_alerts=0)
                with pytest.raises(KernelAdapterError) as error:
                    await backend.call(method, params, side_effect=method == "team.start")
                assert error.value.code == "TEAM_GRAPH"
        assert (await backend.call("team.graph", dict(args, graph="0,1,2,2,12")))["result"] == preview


@pytest.mark.asyncio
@pytest.mark.skipif(not ENABLE_P148, reason="requires P14-8")
@pytest.mark.parametrize("variant", ["", "-disagree", "-readonly"])
async def test_checklist_project_reports(monkeypatch, variant):
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", P148 + variant)
    mock_planner(monkeypatch, "report", "atlas", capabilities=["count", "verify", "save"])
    monkeypatch.setattr(guest, "decide", AsyncMock(return_value="atlas"))
    events = await execute(make_runtime(monkeypatch), "演示：汇总 atlas 项目任务清单，交叉核验并保存报告",
                           ApprovalDecision.ALLOW_ONCE, "atlas")
    output = "".join(e.data.get("delta", "") for e in events)
    assert events[-1].data["status"] == ("failed" if variant else "completed"), output
    if variant == "-readonly":
        assert "未注册报告写入能力" in output
        return
    snap = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]
    team, = snap["teams"]
    assert snap["profile"] == "checklist" and all(m["released"] for m in team["members"])
    if variant:
        assert "两路统计结果不一致" in output and not any(m["role"] == "writer" for m in team["members"])
        return
    assert "pending=1 done=1 unknown=0" in output and "project=atlas" in output
    assert "release id=1 v2 pending" in output and "tests id=2 v2 done" in output
    assert "other id=" not in output and team["verified"] and team["report"]


@pytest.mark.asyncio
@pytest.mark.skipif(not ENABLE_P148, reason="requires P14-8")
async def test_checklist_no_write(monkeypatch):
    mock_planner(monkeypatch, "summary", "atlas")
    monkeypatch.setattr(guest, "decide", AsyncMock(return_value="atlas"))
    async with demo_guest() as backend:
        for i, content in enumerate(["atlas\n- [X] Done", "atlas\n- [ ] Pending", "atlas\ninline - [x] Ignore",
                                     "atlas\n- [x] A\n- [ ] B"]):
            created = await backend.call("file.create", {"name": f"item{i}"}, side_effect=True)
            await backend.call("file.write_text", {"file_id": created["result"]["file_id"],
                                                  "content": content}, side_effect=True)
        spy = AsyncMock(wraps=backend.call)
        monkeypatch.setattr(backend, "call", spy)
        events = await execute(make_runtime(monkeypatch, backend), "统计 atlas 项目任务清单，只读",
                               ApprovalDecision.ALLOW_ONCE, "atlas")
        output = "".join(e.data.get("delta", "") for e in events)
        assert events[-1].data["status"] == "completed", output
        assert "仍有待办 2 份，全部完成 1 份，无法判定 1 份" in output
        assert "告警" not in output and "已回读" not in output
        assert not any(c.args[0].startswith("file.") for c in spy.await_args_list)


@pytest.mark.asyncio
@pytest.mark.skipif(not ENABLE_P149, reason="requires P14-9")
async def test_same_type_wrong_program_aborts_before_write(monkeypatch):
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", P149 + "-mismatch")
    mock_planner(monkeypatch, "report", capabilities=["verify", "save"])
    monkeypatch.setattr(guest, "decide", AsyncMock(return_value="scheduler"))
    events = await execute(make_runtime(monkeypatch), CROSS, ApprovalDecision.ALLOW_ONCE)
    output = "".join(e.data.get("delta", "") for e in events)
    assert events[-1].data["status"] == "failed", output
    team, = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]["teams"]
    assert not team.get("report") and not team.get("verified")
    members = {m["role"]: m for m in team["members"]}
    assert "writer" not in members and all(m["released"] for m in members.values())
    assert members["counter"]["program"] == "team_counter" and not members["counter"]["registered"]
    assert members["search"]["registered"] and members["audit"]["registered"]


@pytest.mark.asyncio
@pytest.mark.skipif(not ENABLE_P1410, reason="requires P14-10")
@pytest.mark.parametrize("variant,skip", [("", False), ("", True), ("-fault", False), ("-disagree", False)])
async def test_forward_dependency_executes_counter_before_summary(monkeypatch, variant, skip):
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", P1410 + variant)
    mock_planner(monkeypatch, "report", capabilities=["verify", "save"],
                 graph=dict(DIAMOND, count=["verify"], save=["count"]))
    monkeypatch.setattr(guest, "decide", AsyncMock(return_value="scheduler"))
    goal = "演示：统计 scheduler 告警，先独立计数再汇总，交叉核验，" + ("至少2条告警才" if skip else "") + "保存报告"
    events = await execute(make_runtime(monkeypatch), goal, ApprovalDecision.ALLOW_ONCE)
    output = "".join(e.data.get("delta", "") for e in events)
    assert events[-1].data["status"] == ("failed" if variant else "completed"), output
    snap = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]
    assert snap["admission"]["counter_first"] and snap["admission"]["graph"] == "0,1,8,2,4"
    team, = snap["teams"]
    assert team["revision"]["phase"] == "serial" and team["revision"]["free"] > 1
    members = team["members"]
    assert [m["role"] for m in members] == ["search", "audit", "counter", "summary"] + (
        [] if variant or skip else ["writer"])
    assert bool(team.get("report")) == (not variant and not skip)
    assert all(m["released"] for m in members)
    ids = [m["instance"] for m in members]
    assert [(e["source"], e["target"]) for e in team["edges"]] == list(zip(ids, ids[1:]))


@pytest.mark.asyncio
@pytest.mark.skipif(not ENABLE_P1411, reason="requires P14-11")
@pytest.mark.parametrize("last,variant", [("verify", ""), ("count", ""), ("save", ""), ("verify", "-disagree")])
async def test_two_rounds_late_join(monkeypatch, last, variant):
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", P1410 + variant)
    model = mock_planner(monkeypatch, "report")
    model.side_effect = [model.return_value, {"text": '{"choice":"count"}'}, {"text": json.dumps({"choice": last})}]
    monkeypatch.setattr(guest, "decide", AsyncMock(return_value="scheduler"))
    async with demo_guest(verify=True) as backend:
        call = backend.call
        await call("system.ping")
        created = await call("file.create", {"name": "sample"}, side_effect=True)
        await call("file.write_text", {"file_id": created["result"]["file_id"],
                                       "content": "scheduler=ready"}, side_effect=True)
        rounds = []

        async def guarded(method, params=None, **kwargs):
            if method == "team.replan":
                rounds.append(params["round"])
                with pytest.raises(KernelAdapterError):
                    await call(method, dict(params, round=3 - params["round"]), **kwargs)
            return await call(method, params, **kwargs)

        monkeypatch.setattr(backend, "call", guarded)
        events = await execute(make_runtime(monkeypatch, backend),
                               "统计 scheduler 告警并保存报告，两轮自主重规划", ApprovalDecision.ALLOW_ONCE)
        output = "".join(e.data.get("delta", "") for e in events)
        ok = not variant and last != "save"
        assert events[-1].data["status"] == ("completed" if ok else "failed"), output
        assert rounds == ([1] if last == "save" else [1, 2]), output
        team, = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]["teams"]
        assert team["replan"]["round"] == 2 and model.await_count == 3
        assert json.loads(model.await_args.kwargs["text"])["remaining_launches"] == 2
        assert all(m["released"] for m in team["members"])
        roles = [m["role"] for m in team["members"]]
        assert roles.count("summary") == 1 and ("counter" in roles) == (last == "verify")
        assert ("writer" in roles) == bool(team.get("report")) == ok


def test_contract_closure_and_comparison_partner():
    catalog = {key: {"inputs": list(deps), "role": role} for key, (role, deps) in planner.PRODUCERS.items()}
    assert catalog["verify"]["inputs"] == ["check"]
    assert planner.roles_for(("save", "verify"), catalog) == ("search", "audit", "summary", "counter", "writer")
    catalog["check"]["inputs"] = ["count"]
    with pytest.raises(ValueError, match="存在环"):
        planner.roles_for(("save",), catalog)
    del catalog["count"]
    with pytest.raises(ValueError, match="缺失"):
        planner.roles_for(("verify",), catalog)


@pytest.mark.asyncio
@pytest.mark.skipif(not ENABLE_P1411, reason="requires P14-11")
@pytest.mark.parametrize("clause,variant,decisions", [
    ("，最多用4个智能体", "", []), ("", "", ["verify"]), ("", "-fault", ["count"]),
])
async def test_two_rounds_stop_when_no_independent_choice(monkeypatch, clause, variant, decisions):
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", P1410 + variant)
    model = mock_planner(monkeypatch, "report")
    model.side_effect = [model.return_value, *({"text": json.dumps({"choice": v})} for v in decisions)]
    monkeypatch.setattr(guest, "decide", AsyncMock(return_value="scheduler"))
    events = await execute(make_runtime(monkeypatch), ADAPT.replace("自主重规划", "两轮自主重规划") + clause,
                           ApprovalDecision.ALLOW_ONCE)
    output = "".join(e.data.get("delta", "") for e in events)
    assert events[-1].data["status"] == "completed", output
    team, = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]["teams"]
    assert team["replan"]["round"] == 1 and model.await_count == 1 + len(decisions)
    assert team.get("report") and all(m["released"] for m in team["members"])
    assert bool(team.get("retried")) == bool(variant)
    assert bool(team.get("verified")) == (decisions == ["verify"])


@pytest.mark.asyncio
@pytest.mark.skipif(not ENABLE_P1412, reason="requires P14-12")
@pytest.mark.parametrize("minimal", [False, True])
async def test_extension_disk_discovery(monkeypatch, minimal):
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", P1412 + ("-minimal" if minimal else ""))
    async with demo_guest(verify=True) as backend:
        boot = (await backend.call("system.ping"))["boot_id"]
        catalog = await planner.discover_team(backend, boot)
        assert catalog["count"].get("flags_v1", []) == ([] if minimal else ["ext_tally"])
        args = dict(boot_id=boot, needs="count", budget=3, prefer=0)
        for bad in ["../tally", "team_writer", "ext_tally", "unknown"] + (["tally"] if minimal else []):
            with pytest.raises(KernelAdapterError):
                await backend.call("team.admit", dict(args, provider=bad))
            with pytest.raises(KernelAdapterError):
                await backend.call("team.start", dict(args, expected="standard", provider=bad), side_effect=True)
        with pytest.raises(KernelAdapterError):
            await backend.call("team.admit", dict(args, needs="find", provider="tally"))
        model = mock_planner(monkeypatch, "summary")
        monkeypatch.setattr(guest, "decide", AsyncMock(return_value="scheduler"))
        events = await execute(make_runtime(monkeypatch, backend), "仅按分类标记汇总 scheduler 告警，只读",
                               ApprovalDecision.ALLOW_ONCE)
        output = "".join(e.data.get("delta", "") for e in events)
        if minimal:
            assert not model.await_count and "没有匹配" in output
            assert not any(e.event.value == "approval_required" for e in events)
            return
        assert events[-1].data["status"] == "completed", output
        approval, = [e.data["approval"] for e in events if e.event.value == "approval_required"]
        assert "ext_tally" in approval["operationSummary"]
        team, = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]["teams"]
        assert [m["program"] for m in team["members"]] == ["team_search", "team_audit", "ext_tally"]
        assert all(m["registered"] and m["released"] for m in team["members"])


@pytest.mark.asyncio
@pytest.mark.skipif(not ENABLE_P1412, reason="requires P14-12")
@pytest.mark.parametrize("variant", ["", "-minimal", "-disagree"])
async def test_extension_report(monkeypatch, variant):
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", P1412 + variant)
    mock_planner(monkeypatch, "report", capabilities=["verify", "save"])
    monkeypatch.setattr(guest, "decide", AsyncMock(return_value="scheduler"))
    events = await execute(make_runtime(monkeypatch), CROSS + "，使用汇总扩展 tally", ApprovalDecision.ALLOW_ONCE)
    output = "".join(e.data.get("delta", "") for e in events)
    assert events[-1].data["status"] == ("failed" if variant else "completed"), output
    if variant == "-minimal":
        assert "没有匹配" in output and "team_search" not in output
        return
    team, = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]["teams"]
    assert team["members"][2]["program"] == "ext_tally"
    assert bool(team.get("report")) == (not variant)
    assert all(m["released"] for m in team["members"])


@pytest.mark.asyncio
@pytest.mark.parametrize("names", [["team_writer"], ["ext_x", "ext_x"], ["ext_../x"], [42], "ext_test"])
async def test_extension_invalid_metadata(names):
    backend = AsyncMock()
    backend.features = {"team.registry"}
    specs = [dict(capability=k, role=r, inputs=list(deps), output=planner.OUTPUT[k], domains=1, context_pages=4,
                  permission=planner.CONTRACTS[k][0], action=planner.CONTRACTS[k][1], program="team_" + r)
             for k, (r, deps) in planner.PRODUCERS.items() if k in ("find", "check", "count")]
    backend.call.return_value = {"boot_id": "b", "result": {"version": 2, "agents": specs,
                                                            "extensions": {"flags_v1": names}}}
    with pytest.raises(ValueError, match="扩展"):
        await planner.discover_team(backend, "b")


TRIAGE = "演示：对 scheduler 告警进行分诊，列出待处理队列"


@pytest.mark.asyncio
@pytest.mark.skipif(not ENABLE_P1413, reason="requires P14-13")
@pytest.mark.parametrize("variant", ["", "-minimal", "-readonly"])
async def test_triage_guest(monkeypatch, variant):
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", P1412 + variant)
    mock_planner(monkeypatch, "triage")
    monkeypatch.setattr(guest, "decide", AsyncMock(return_value="scheduler"))
    events = await execute(make_runtime(monkeypatch), TRIAGE, ApprovalDecision.ALLOW_ONCE)
    output = "".join(e.data.get("delta", "") for e in events)
    if variant == "-minimal":
        assert events[-1].data["status"] == "failed" and "未安装告警分诊" in output, output
        return
    assert events[-1].data["status"] == "completed", output
    team, = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]["teams"]
    assert [m["program"] for m in team["members"]] == ["team_search", "team_audit", "ext_triage"]
    assert all(m["registered"] and m["released"] for m in team["members"])
    assert [x["status"] for x in team["queue"]] == ["alert", "unknown"], output
    assert output.index("gamma") < output.index("alpha") and "beta" not in output
    assert "report" not in team and len(team["edges"]) == 2


@pytest.mark.asyncio
@pytest.mark.skipif(not ENABLE_P1413, reason="requires P14-13")
async def test_triage_admission_and_empty_queue(monkeypatch):
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", P1412)
    async with demo_guest(verify=True) as backend:
        boot = (await backend.call("system.ping"))["boot_id"]
        args = dict(boot_id=boot, budget=3, prefer=0, needs="triage")
        for needs in ("triage,save", "count,triage", "triage,verify"):
            with pytest.raises(KernelAdapterError):
                await backend.call("team.admit", dict(args, needs=needs))
        assert (await backend.call("team.admit", dict(args, budget=2)))["result"]["mode"] == "blocked_budget"
        mock_planner(monkeypatch, "triage")
        monkeypatch.setattr(guest, "decide", AsyncMock(return_value="scheduler"))
        events = await execute(make_runtime(monkeypatch, backend), TRIAGE[3:], ApprovalDecision.ALLOW_ONCE)
        output = "".join(e.data.get("delta", "") for e in events)
        assert events[-1].data["status"] == "completed" and "本批没有待处理项" in output, output


@pytest.mark.asyncio
async def test_triage_is_explicit_and_read_only(monkeypatch):
    for suffix in ("只读并保存报告", "并交叉核验", "并自主重规划", "并汇总"):
        with pytest.raises(ValueError):
            guest.parse_guest_task(TRIAGE + suffix)
    mock_planner(monkeypatch, "triage")
    with pytest.raises(ValueError, match="分诊能力"):
        await planner.plan_team(guest.parse_guest_task("演示：查看 scheduler 告警"), {})


MISSION = "演示：对 scheduler 告警分诊并汇总，按需委派核验，保存处理建议报告"


@pytest.mark.asyncio
@pytest.mark.skipif(not ENABLE_P1417, reason="requires P14-17")
@pytest.mark.parametrize("variant,budget,ok", [
    ("", 7, True), ("-fault", 7, True), ("-fault", 6, False), ("-disagree", 7, False),
    ("", 5, False), ("", 6, True), ("-minimal", 7, False), ("-readonly", 7, False),
])
async def test_mission_delegation(monkeypatch, variant, budget, ok):
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", P1412 + variant)
    mock_planner(monkeypatch, "report", capabilities=["triage", "count", "save"])
    monkeypatch.setattr(guest, "decide", AsyncMock(return_value="scheduler"))
    events = await execute(make_runtime(monkeypatch), MISSION + f"，最多用{budget}个智能体", ApprovalDecision.ALLOW_ONCE)
    output = "".join(e.data.get("delta", "") for e in events)
    assert events[-1].data["status"] == ("completed" if ok else "failed"), output
    if variant in ("-minimal", "-readonly"):
        assert "team_search" not in output
        return
    team, = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]["teams"]
    assert len(team["members"]) <= budget and all(m["released"] for m in team["members"]), output
    assert team["delegation"]["decision"] == ("denied" if budget == 5 else "accepted"), output
    assert bool(team.get("report")) == any(m["role"] == "writer" for m in team["members"]) == ok
    if ok:
        assert team["verified"] and "investigate" in output and "check-source" in output
        assert bool(team.get("retried")) == (variant == "-fault")
        assert len(team["members"]) == (7 if variant else 6)
        assert any(m["program"] == "ext_tally" for m in team["members"]) == bool(variant)


@pytest.mark.asyncio
@pytest.mark.skipif(not ENABLE_P1417, reason="requires P14-17")
@pytest.mark.parametrize("mandatory", [True, False])
async def test_mission_empty_queue(monkeypatch, mandatory):
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", P1412)
    async with demo_guest(verify=True) as backend:
        needs = ["triage", "count", "save"] + (["verify"] if mandatory else [])
        mock_planner(monkeypatch, "report", capabilities=needs)
        monkeypatch.setattr(guest, "decide", AsyncMock(return_value="scheduler"))
        text = MISSION[3:].replace("按需委派核验", "交叉核验" if mandatory else "按需委派核验")
        events = await execute(make_runtime(monkeypatch, backend), text, ApprovalDecision.ALLOW_ONCE)
        output = "".join(e.data.get("delta", "") for e in events)
        assert events[-1].data["status"] == "completed", output
        team, = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]["teams"]
        assert team["queue"] == [] and team["report"]
        assert len(team["members"]) == 5 + mandatory
        assert team["delegation"]["decision"] == ("accepted" if mandatory else "skipped")


@pytest.mark.asyncio
@pytest.mark.skipif(not ENABLE_P1417, reason="requires P14-17")
async def test_mission_default_recovery_image(monkeypatch):
    monkeypatch.setattr(settings, "RCORE_VERIFY_DEMO_IMAGE", P1412 + "-fault")
    monkeypatch.setattr(settings, "RCORE_PATROL_DEMO_IMAGE", P1412 + "-minimal")
    mock_planner(monkeypatch, "report", capabilities=["triage", "count", "save"])
    monkeypatch.setattr(guest, "decide", AsyncMock(return_value="scheduler"))
    events = await execute(make_runtime(monkeypatch), MISSION, ApprovalDecision.ALLOW_ONCE)
    assert events[-1].data["status"] == "completed"
    team, = events[-1].data["toolExecutions"][-1]["activity"]["patrolTopology"]["teams"]
    assert team["retried"] and team["members"][4]["program"] == "ext_tally"
    assert team["members"][3]["exit_code"] == -11 and team["verified"]
    assert sum(m["released"] for m in team["members"]) == 7


@pytest.mark.asyncio
async def test_mission_approval_and_denial(monkeypatch):
    mock_planner(monkeypatch, "report", capabilities=["triage", "count", "save"])
    docker = AsyncMock()
    monkeypatch.setattr("app.tools.patrol_guest._docker", docker)
    events = await execute(make_runtime(monkeypatch), MISSION, ApprovalDecision.DENY)
    approval, = [e.data["approval"] for e in events if e.event.value == "approval_required"]
    assert all(x in approval["operationSummary"] for x in ("委派", "7 个实例", "ext_tally", "新建一份"))
    docker.assert_not_awaited()


def test_delegation_identity_budget_and_replay():
    receipt = dict(request=18, sender=5, decision="accepted")
    state = {"members": [{}, {}, {"instance": 5, "role": "triage"}], "delegation": receipt, "state": "running"}
    plan = planner.TeamPlan("scheduler", ("triage", "count", "save"), False)
    assert guest.mission_receipt(state, plan, None) == receipt
    for change in (dict(request=0), dict(sender=6), dict(decision="skipped"), dict(request=19)):
        with pytest.raises(ValueError):
            guest.mission_receipt(dict(state, delegation={**receipt, **change}), plan, receipt)
    with pytest.raises(ValueError):
        guest.mission_receipt(state, planner.TeamPlan("scheduler", plan.capabilities, False, 5), None)


def test_mission_natural_intent_preserves_mandatory_verification():
    goal = "检查 scheduler 相关文件，找出异常，必要时组织其他智能体交叉核验，并生成处理建议报告。"
    request = guest.parse_guest_task(goal)
    assert request.triage and request.save and not request.verify and not request.demo
    assert guest.parse_guest_task(goal.replace("必要时", "必须")).verify
    assert not guest.parse_guest_task("查看 scheduler 告警，不要生成处理建议报告").save

def planning_registry():
    catalog = {key: {} for key in planner.PRODUCERS}
    catalog["triage"]["mission_v1"] = True
    catalog["count"]["flags_v1"] = ["ext_tally"]
    return catalog


@pytest.mark.asyncio
@pytest.mark.parametrize("goal, capabilities, budget", [
    ("对 cache 告警分诊并汇总，按需委派核验，保存处理建议报告，最多用6个智能体",
     ("triage", "count", "save"), 6),
    ("对 cache 告警分诊并汇总，交叉核验，保存处理建议报告",
     ("triage", "count", "verify", "save"), None),
    ("对 cache 告警进行分诊，列出待处理队列", ("triage",), None),
    ("汇总 cache 项目任务清单，交叉核验并保存报告", ("count", "verify", "save"), None),
    ("汇总 cache 项目任务清单，只读", ("count",), None),
])
async def test_determinate_planning(monkeypatch, goal, capabilities, budget):
    generate = AsyncMock(side_effect=AssertionError("unexpected model call"))
    monkeypatch.setattr(planner, "generate_with_runtime_model", generate)
    req = guest.parse_guest_task(goal)
    plan = await planner.plan_team(req, {}, planning_registry())
    assert plan.field == "cache" and plan.capabilities == capabilities and plan.budget == budget
    assert ("writer" in plan.roles) == req.save
    generate.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", ["save", "verify", "count"])
async def test_determinate_plan_still_checks_catalog(monkeypatch, missing):
    catalog = planning_registry()
    del catalog[missing]
    generate = AsyncMock(side_effect=AssertionError("invalid registry"))
    monkeypatch.setattr(planner, "generate_with_runtime_model", generate)
    req = guest.parse_guest_task("汇总 cache 项目任务清单，交叉核验并保存报告")
    with pytest.raises(ValueError, match="未注册"):
        await planner.plan_team(req, {}, catalog)
    generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_ambiguous_field_uses_validated_model_plan(monkeypatch):
    req = guest.parse_guest_task("对 cache 相关记录中的 disk 告警进行分诊")
    generate = AsyncMock(return_value={"text": '{"field":"other","capabilities":["triage"]}'})
    monkeypatch.setattr(planner, "generate_with_runtime_model", generate)
    with pytest.raises(ValueError, match="字段"):
        await planner.plan_team(req, {}, planning_registry())
    generate.assert_awaited_once()


@pytest.mark.parametrize("change", [{"adaptive": "speed"}, {"graph_mode": "reverse"},
                                    {"provider": "tally"}, {"demo": True}, {"prefer": True}])
def test_complex_plans_keep_model_path(change):
    from dataclasses import replace
    req = guest.parse_guest_task("汇总 cache 项目任务清单")
    assert planner._determinate_plan(replace(req, **change), ["cache"], planning_registry()) is None

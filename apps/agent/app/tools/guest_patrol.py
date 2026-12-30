"""P12 patrol protocol. The Guest owns transitions, roles, IPC and report writes."""
import asyncio
import base64
import json
import re
from dataclasses import dataclass
from uuid import uuid4

import anyio

from app.ai_engine.model_runtime import generate_with_runtime_model
from app.tools.team_planner import ROLES, TeamPlan, TeamRequest, team_request

TEAM_METHODS = {"team.start", "team.poll", "team.reply", "team.cancel"}
METHODS = TEAM_METHODS | {"patrol.start", "patrol.poll", "patrol.cancel", "file.read_content"}
ACTIONS = {"search": "keyword", "audit": "field"}
SAMPLES = ("ready", "ready", "alert", "alert", "ready", "alert")
WORD = r"[A-Za-z0-9_.-]"


@dataclass(frozen=True)
class Plan:
    name: str
    field: str
    demo: bool


def parse_patrol(text: str) -> Plan | None:
    text = text.strip().rstrip("。")
    demo = re.fullmatch(
        rf"(?:/team-watch-demo\s+(?:演示\s*)?|演示\s*)({WORD}{{1,66}})"
        r"(?:\s*告警巡检并保存报告)?", text)
    if demo and (text.startswith("/") or text.endswith("告警巡检并保存报告")):
        return Plan("probe-" + uuid4().hex[:8], demo[1], True)
    intent = re.fullmatch(rf"(演示)?持续巡检\s*({WORD}{{1,66}})\s*运行状态，发现异常时组织智能体分析，并生成告警报告", text)
    if intent:
        if intent[1]:
            return Plan("probe-" + uuid4().hex[:8], intent[2], True)
        raise ValueError(f"真实巡检需要已有的 AgentFS 文件。请用 /team-watch 文件名 {intent[2]}，或在指令前加“演示”使用独立样本。")
    live = re.fullmatch(rf"/team-watch\s+({WORD}{{1,24}})\s+({WORD}{{1,66}})", text)
    if not live:
        live = re.fullmatch(rf"(?:持续)?巡检\s*({WORD}{{1,24}})\s*文件中的\s*"
                            rf"({WORD}{{1,66}})\s*告警并保存报告", text)
    if live:
        return Plan(live[1], live[2], False)
    if text.startswith("/team-watch"):
        raise ValueError("用法：/team-watch-demo 演示 scheduler 告警巡检并保存报告，或 /team-watch alpha scheduler")
    return None


def parse_guest_task(text: str) -> Plan | TeamRequest | None:
    return parse_patrol(text) or team_request(text)


async def decide(role, field, config):
    key = ACTIONS[role]
    result = await asyncio.wait_for(generate_with_runtime_model(
        text=json.dumps({"role": role, "task": "Check the selected field for an alert.",
                         "selected_field": field}),
        context=[{"role": "system", "content": (
            f"You are the {role} agent. Select the literal selected_field, never its value or status. "
            f'Return only JSON. Example: for selected_field cpu_load return {{"{key}":"cpu_load"}}. '
            'Use the actual field from the input. No markdown.'
        )}], **config), 40)
    try:
        answer = json.loads(result["text"])
    except (TypeError, ValueError):
        raise ValueError("宿主模型没有返回有效的巡检决策") from None
    if answer != {key: field}:
        raise ValueError("宿主模型选择的字段与审批范围不一致")
    return answer[key]


def validate_team(state, alarm, plan):
    if state["state"] != "completed":
        raise ValueError(f"团队执行失败，Guest errno {state.get('errno')}")
    members = state["members"]
    roles = [m["role"] for m in members if m["exit_code"] == 0]
    failed = [m for m in members if m["exit_code"] != 0]
    expected_roles = plan.roles if isinstance(plan, TeamPlan) else tuple(ROLES)
    if (tuple(roles) != expected_roles or not all(m["released"] for m in members)
            or len({m["instance"] for m in members}) != len(members)
            or len({m["domain_id"] for m in members}) != len(members)
            or ("audit" in expected_roles and not state["message_id"])):
        raise ValueError("缺少计划角色、独立域、IPC 或回收证据")
    if failed and ("summary" not in expected_roles or len(failed) != 1 or failed[0]["role"] != "summary"
                   or failed[0]["instance"] != state.get("retried")):
        raise ValueError("存在未恢复的异常退出")
    if isinstance(plan, TeamPlan):
        if any(type(m.get(k)) is not int or m[k] <= 0 for m in members
               for k in ("instance", "pid", "domain_id", "generation")):
            raise ValueError("团队实例、进程或执行域身份无效")
        files = state["files"]
        statuses = {"ready", "alert", "unknown"} if "audit" in expected_roles else {"matched"}
        if (len(files) > 4 or len({f["file_id"] for f in files}) != len(files)
                or any(f["status"] not in statuses for f in files)):
            raise ValueError("文件回执与计划不一致")
        counts = {s: sum(f["status"] == s for f in files) for s in statuses}
        if ("summary" in expected_roles and state.get("summary") != counts
                or bool(state.get("report")) != ("writer" in expected_roles)):
            raise ValueError("统计或写入回执与计划不一致")
        return
    expected = {"file_id": alarm["file_id"], "version": alarm["version"],
                "status": "alert", "name": plan.name}
    if (state["partial"] or state["files"] != [expected] or not state.get("report")
            or state.get("summary") != {"alert": 1, "ready": 0, "unknown": 0}):
        raise ValueError("报告回执与告警文件、版本或汇总不一致")


class Patrol:
    def __init__(self, backend, plan, config, notify):
        self.backend, self.plan, self.config, self.notify = backend, plan, config, notify
        self.reports = []
        self.instances = set()
        self.handle = self.team = None

    async def rpc(self, method, **params):
        if method.startswith(("patrol.", "team.")):
            params["boot_id"] = self.boot
        response = await self.backend.call(method, params, side_effect=method not in {
            "patrol.poll", "team.poll", "file.read_content"}, tool_name="kernel." + method)
        if response["boot_id"] != self.boot:
            raise ValueError("Guest 已重启，任务绑定失效")
        return response["result"]

    async def answer(self, member):
        role = member["role"]
        value = await decide(role, self.plan.field, self.config)
        await self.rpc("team.reply", team=self.team, instance=member["instance"],
                       step=1, action=ACTIONS[role], value=value)

    async def run_team(self, alarm=None):
        single = isinstance(self.plan, TeamPlan)
        result = self.plan.result if single else "report"
        binding = {} if single else {"patrol": self.handle, "version": alarm["version"]}
        state = await self.rpc("team.start", result=result, **binding)
        self.team = state["team"]
        initial = {m["instance"]: m["role"] for m in state["members"]}
        roles = self.plan.roles if single else tuple(ROLES)
        if len(state["members"]) != len(initial) or tuple(initial.values()) != roles[:2]:
            raise ValueError("初始团队角色与计划不符")
        answered, seen = set(), set()
        previous = None
        while True:
            if state["team"] != self.team:
                raise ValueError("团队标识发生变化")
            if state != previous:
                self.notify("team", state)
                previous = state
            pending = []
            for member in state["members"]:
                key, role = member["instance"], member["role"]
                if role not in roles or initial.get(key, role) != role:
                    raise ValueError("Guest 返回未预期的角色")
                if key not in seen:
                    seen.add(key)
                    self.notify("member", member)
                if member["requested"] and key not in answered:
                    if initial.get(key) != role:
                        raise ValueError("未授权的角色请求推理")
                    pending.append(member)
                    answered.add(key)
            if state["state"] != "running":
                break
            if pending:
                tasks = [asyncio.create_task(self.answer(m)) for m in pending]
                try:
                    await asyncio.gather(*tasks)
                finally:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
            else:
                await asyncio.sleep(.12)
            state = await self.rpc("team.poll", team=self.team)
        validate_team(state, alarm, self.plan)
        self.team = None
        ids = {m["instance"] for m in state["members"]}
        if answered != set(initial) or not answered.issubset(ids) or ids & self.instances:
            raise ValueError("缺少模型应答或重复使用团队、实例、报告")
        if result != "report":
            self.notify("result", state)
            return
        report = state["report"]
        if any(r["team"] == state["team"] or r["file_id"] == report["file_id"] for r in self.reports):
            raise ValueError("团队或报告重复")
        data = await self.rpc("file.read_content", file_id=report["file_id"], offset=0, limit=480)
        body = base64.b64decode(data["content_b64"], validate=True).decode()
        counts = state["summary"]
        expected = (f"rCore AgentFS audit\nalert={counts['alert']} ready={counts['ready']} "
                    f"unknown={counts['unknown']} partial={str(state['partial']).lower()}\nfield={self.plan.field}\n")
        expected += "".join(f"{f['name']} id={f['file_id']} v{f['version']} {f['status']}\n"
                            for f in state["files"])
        if not data["eof"] or body != expected:
            raise ValueError("报告回读内容不匹配")
        self.instances.update(ids)
        self.reports.append({"team": state["team"], **report})
        self.notify("report", {**state, "body": body})

    async def stop(self, kind, handle):
        params = {kind: handle}
        state = await self.rpc(kind + ".cancel", **params)
        while not (state["reaped"] if kind == "patrol" else state["state"] != "running"):
            await asyncio.sleep(.12)
            state = await self.rpc(kind + ".poll", **params)
        self.notify("team" if kind == "team" else "reaped", state)
        if kind == "team" and not all(m["released"] for m in state["members"]):
            raise ValueError("团队资源未确认回收")
        return state

    async def run(self, approved_boot):
        self.boot = (await self.backend.call("system.ping"))["boot_id"]
        if approved_boot and self.boot != approved_boot:
            raise ValueError("审批后 Guest 已重启，请重新发起任务")
        single = isinstance(self.plan, TeamPlan)
        needed = TEAM_METHODS if single else METHODS
        if single and self.plan.result == "report":
            needed = needed | {"file.read_content"}
        if self.plan.demo:
            needed = needed | {"file.create", "file.write_text"}
        if not needed.issubset(self.backend.features):
            raise ValueError("Guest 缺少原生巡检或组队接口，请使用支持 P12 的镜像")
        self.notify("boot", {"boot_id": self.boot})
        try:
            if single:
                if self.plan.demo:
                    # The demo always gets its own disposable Guest; no writes on a live search.
                    other = "unrelated" if self.plan.field != "unrelated" else "other"
                    for name, field, value in (("alpha", self.plan.field, "ready"),
                                               ("beta", self.plan.field, "alert"), ("other", other, "alert")):
                        sample = await self.rpc("file.create", name=name)
                        await self.rpc("file.write_text", file_id=sample["file_id"], content=f"{field}={value}")
                async with asyncio.timeout(48):
                    await self.run_team()
                return
            async with asyncio.timeout(145):
                await self.watch()
            async with asyncio.timeout(6):
                final = await self.stop("patrol", self.handle)
            self.handle = None
            if final["claimed"] != len(self.reports) or (self.plan.demo and len(self.reports) != 2):
                raise ValueError("已消费的告警与报告数量不符")
        finally:
            with anyio.CancelScope(shield=True):
                try:
                    if self.team is not None:
                        async with asyncio.timeout(6):
                            await self.stop("team", self.team)
                finally:
                    if self.handle is not None:
                        async with asyncio.timeout(6):
                            await self.stop("patrol", self.handle)

    async def watch(self):
        plan = self.plan
        if plan.demo:
            sample = await self.rpc("file.create", name=plan.name)
            await self.rpc("file.write_text", file_id=sample["file_id"], content=f"{plan.field}=ready")
        state = await self.rpc("patrol.start", name=plan.name, field=plan.field)
        self.handle = state["patrol"]
        pid, file_id = state["pid"], state["file_id"]
        last, index = 0, 0
        while len(self.reports) < 2:
            if (state["patrol"], state["pid"], state["file_id"]) != (self.handle, pid, file_id):
                raise ValueError("监听进程或文件身份发生变化")
            if state["state"] == "expired" and not plan.demo:
                break
            if state["state"] not in ("starting", "waiting", "triggered"):
                raise ValueError("监听进程中断或到期")
            version = state["version"]
            if version > last:
                triggered = state["state"] == "triggered"
                if plan.demo and (file_id != sample["file_id"] or version != index + 2
                                  or state["status"] != SAMPLES[index] or triggered != (version in (4, 7))):
                    raise ValueError("样本版本、告警触发或重复抑制不符合预期")
                last = version
                self.notify("version", state)
                if triggered:
                    async with asyncio.timeout(48):
                        await self.run_team(state)
                    if len(self.reports) == 2:
                        break
                if plan.demo:
                    index += 1
                    if index < len(SAMPLES):
                        await asyncio.sleep(.45)
                        await self.rpc("file.write_text", file_id=file_id,
                                       content=f"{plan.field}={SAMPLES[index]}")
            await asyncio.sleep(.18 if plan.demo else .6)
            state = await self.rpc("patrol.poll", patrol=self.handle)

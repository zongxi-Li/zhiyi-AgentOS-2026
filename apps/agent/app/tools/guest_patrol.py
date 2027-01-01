"""P12 patrol protocol. The Guest owns transitions, roles, IPC and report writes."""
import asyncio
import base64
import json
import re
from dataclasses import dataclass
from uuid import uuid4

import anyio

from app.ai_engine.model_runtime import generate_with_runtime_model
from app.tools.team_planner import MODES, TeamPlan, TeamRequest, discover_team, replan_team, require_available, roles_for, select_provider, team_request

TEAM_METHODS = {"team.start", "team.poll", "team.reply", "team.cancel"}
ROLES = ("search", "audit", "summary", "writer")  # legacy patrol contract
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


async def decide(role, field, config, *, checklist=False):
    key = ACTIONS[role]
    result = await asyncio.wait_for(generate_with_runtime_model(
        text=json.dumps({"role": role, "task": "Select project for checklist classification." if checklist else "Check the selected field for an alert.",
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


def mission_receipt(state, plan, previous):
    """Bind a single negotiation to the approved triage instance and budget."""
    members = state["members"]
    receipt = state.get("delegation")
    if len(members) > plan.limit:
        raise ValueError("超出团队实例上限")
    if receipt is None:
        if previous or len(members) > 3 or state["state"] == "completed":
            raise ValueError("缺少分诊协商回执")
        return None
    if (not isinstance(receipt, dict) or set(receipt) != {"request", "sender", "decision"}
            or len(members) < 3 or members[2]["role"] != "triage"
            or type(receipt["sender"]) is not int or receipt["sender"] != members[2]["instance"]
            or type(receipt["request"]) is not int or receipt["request"] <= 0
            or receipt["decision"] not in ("accepted", "skipped", "denied")
            or (previous and previous != receipt)):
        raise ValueError("分诊协商身份或决策发生变化")
    if receipt["decision"] == "denied":
        if plan.limit >= 6 or len(members) > 3 or state.get("report") or state["state"] == "completed":
            raise ValueError("委派拒绝后的执行越界")
    elif (receipt["decision"] == "accepted" and plan.limit < 6) or (plan.verify and receipt["decision"] != "accepted"):
        raise ValueError("委派与核验要求不一致")
    return receipt


def validate_team(state, alarm, plan, *, dynamic=False):
    if state["state"] != "completed":
        if state.get("delegation", {}).get("decision") == "denied":
            raise ValueError("分诊请求独立核验，实例预算不足，已停止写入")
        if isinstance(plan, TeamPlan) and plan.verify and state.get("errno") == -74:
            raise ValueError("两路统计结果不一致，已阻止报告写入")
        raise ValueError(f"团队执行失败，Guest errno {state.get('errno')}")
    members = state["members"]
    roles = [m["role"] for m in members if m["exit_code"] == 0]
    failed = [m for m in members if m["exit_code"] != 0]
    expected_roles = plan.execution_roles if isinstance(plan, TeamPlan) else ROLES
    successful = expected_roles
    if dynamic and failed:
        if not plan.fallback or failed[0]["exit_code"] not in (-11, -4, -2):
            raise ValueError("未授权替代本次失败角色")
        successful = expected_roles if plan.mission else tuple(plan.fallback if role == "summary" else role for role in expected_roles)
    if (tuple(roles) != successful or not all(m["released"] for m in members)
            or len({m["instance"] for m in members}) != len(members)
            or len({m["domain_id"] for m in members}) != len(members)
            or ("audit" in expected_roles and not state["message_id"])):
        raise ValueError("缺少计划角色、独立域、IPC 或回收证据")
    if failed and ("summary" not in expected_roles or len(failed) != 1 or failed[0]["role"] != "summary"
                   or failed[0]["instance"] != state.get("retried")):
        raise ValueError("存在未恢复的异常退出")
    if isinstance(plan, TeamPlan):
        if (bool(state.get("retried")) != bool(failed)
                or state.get("verified", False) is not plan.verify):
            raise ValueError("替代记录或交叉核验回执与计划不符")
        if any(type(m.get(k)) is not int or m[k] <= 0 for m in members
               for k in ("instance", "pid", "domain_id", "generation")):
            raise ValueError("团队实例、进程或执行域身份无效")
        files = state["files"]
        statuses = {"ready", "alert", "unknown"} if "audit" in expected_roles else {"matched"}
        if plan.checklist:
            statuses = {"pending", "done", "unknown"}
        if (len(files) > 4 or len({f["file_id"] for f in files}) != len(files)
                or any(f["status"] not in statuses for f in files)):
            raise ValueError("文件回执与计划不一致")
        if plan.mission:
            receipt = mission_receipt(state, plan, None)
            if (receipt["decision"] == "accepted") != plan.verify or (state.get("queue") and not plan.verify):
                raise ValueError("缺少必要的独立核验")
        if plan.result == "queue" or plan.mission:
            queue = state.get("queue")
            expected = [i for status in ("alert", "unknown")
                        for i, row in enumerate(files) if row["status"] == status]
            if (not isinstance(queue, list) or any(type(i) is not int for i in queue)
                    or queue != expected or (not plan.mission and ("summary" in state or "report" in state))):
                raise ValueError("分诊队列与复核证据不符")
        elif "queue" in state:
            raise ValueError("未授权的分诊结果")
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


def validate_revision(state, previous, threshold, verify, initial, answered, serial_edge=False, late=False):
    """Bind the one-shot resume to the released producers and the approved policy."""
    current = state.get("revision")
    members = state["members"]
    if current is None:
        if previous or (threshold is not None and (state["state"] == "completed" or len(members) > 2)):
            raise ValueError("缺少复核检查点")
        return None
    if (threshold is None or not isinstance(current, dict)
            or any(type(current.get(k)) is not int for k in ("free", "alerts", "min_alerts"))
            or type(current.get("waited")) is not bool or current["min_alerts"] != threshold
            or not 0 <= current["alerts"] <= 4 or current["free"] < 0
            or current.get("skip_writer") is not (current["alerts"] < threshold)
            or type(state.get("message_id")) is not int or state["message_id"] <= 0
            or answered != set(initial) or [m["instance"] for m in members[:2]] != list(initial)
            or any(m["exit_code"] != 0 or not m["released"] for m in members[:2])):
        raise ValueError("复核检查点与审批或回收证据不一致")
    phase, free = current.get("phase"), current["free"]
    if late:
        if (not previous or previous["phase"] not in ("single", "waiting", "checkpoint")
                or phase != "checkpoint" or free or state["state"] != "running"
                or state["message_id"] != previous["message_id"] or state.get("report")
                or previous["alerts"] != current["alerts"] or state.get("retried")
                or len(members) != 3 or members[2]["role"] != "summary"
                or members[2]["exit_code"] != 0 or not members[2]["released"]):
            raise ValueError("第二轮缺少已回收的汇总实例")
    elif not previous:
        if (phase != "checkpoint" or free or current["waited"] or len(members) != 2
                or state["state"] != "running" or state.get("report")):
            raise ValueError("未在复核后暂停")
    else:
        expected = "serial" if serial_edge or free == 1 else "parallel"
        if free == 0:
            expected = "waiting"
        elif not verify:
            expected = "single"
        settled = previous["phase"] not in ("checkpoint", "waiting")
        changed = any(current[k] != previous[k] for k in ("phase", "free", "waited"))
        if (phase != expected or state["message_id"] != previous["message_id"]
                or current["alerts"] != previous["alerts"]
                or (previous["waited"] and not current["waited"])
                or (settled and changed)
                or (phase == "serial" and len(members) >= 4 and not members[2]["released"])
                or (phase == "waiting" and (not current["waited"] or len(members) != (3 if state.get("replan", {}).get("round") == 2 else 2)))):
            raise ValueError("复核结果或执行方式发生未授权变化")
    if current["skip_writer"] and state.get("report"):
        raise ValueError("未达到写入门槛却收到报告")
    if state["state"] == "completed" and (
            phase == "waiting" or state.get("summary", {}).get("pending" if state.get("profile") == "checklist" else "alert") != current["alerts"]):
        raise ValueError("统计结果与复核检查点不符")
    return {**current, "message_id": state["message_id"]}


def validate_replan(state, expected, plan):
    offer = state.get("replan")
    keys = {"free", "matches", "unknown", "can_verify", "choice"}
    if plan.two_rounds:
        keys.add("round")
        if not isinstance(offer, dict) or type(offer.get("round")) is not int or offer["round"] not in (1, 2):
            raise ValueError("Guest 重规划轮次无效")
    if (not isinstance(offer, dict) or set(offer) != keys
            or any(type(offer[k]) is not int for k in ("matches", "unknown", "free"))
            or type(state["partial"]) is not bool or type(offer["can_verify"]) is not bool
            or not 0 <= offer["unknown"] + state["revision"]["alerts"] <= offer["matches"] <= 4
            or offer["unknown"] < 0 or offer["free"] < 0):
        raise ValueError("Guest 重规划统计无效")
    if expected is None:
        if offer.get("round", 1) != 1:
            raise ValueError("缺少第一轮重规划")
        if offer["choice"] != "pending" or offer["can_verify"] != (len(plan.with_verification().roles) <= plan.limit):
            raise ValueError("Guest 可选能力与批准的实例预算不符")
    elif offer.get("round") == 2 and offer["choice"] == "pending":
        first, partial = expected
        if (not plan.two_rounds or first.get("round") != 1 or first["choice"] != "count"
                or not first["can_verify"] or state["partial"] != partial
                or offer != {**first, "choice": "pending", "round": 2, "free": offer["free"]}):
            raise ValueError("第二轮与首轮依据不一致")
    elif (offer, state["partial"]) != expected:
        raise ValueError("Guest 重规划回执与选定能力不符")
    if state["state"] == "completed" and (
            offer["matches"] != len(state["files"]) or offer["unknown"] != state["summary"]["unknown"]):
        raise ValueError("最终统计与重规划依据不符")


class Patrol:
    def __init__(self, backend, plan, config, notify):
        self.backend, self.plan, self.config, self.notify = backend, plan, config, notify
        self.reports = []
        self.instances = set()
        self.handle = self.team = None
        self.admitted_params = None
        self.programs = {}

    async def rpc(self, method, **params):
        if method.startswith(("patrol.", "team.")):
            params["boot_id"] = self.boot
        response = await self.backend.call(method, params, side_effect=method not in {
            "patrol.poll", "team.plan", "team.admit", "team.graph", "team.poll", "file.read_content"}, tool_name="kernel." + method)
        if response["boot_id"] != self.boot:
            raise ValueError("Guest 已重启，任务绑定失效")
        result = response["result"]
        if isinstance(self.plan, TeamPlan) and self.plan.mission and "members" in result:
            fields = ("role", "program", "registered", "pid", "instance", "domain_id", "generation",
                      "requested", "released", "exit_code")
            if any(not isinstance(row, list) or len(row) != len(fields) for row in result["members"]):
                raise ValueError("分诊成员回执格式无效")
            result["members"] = [dict(zip(fields, row)) for row in result["members"]]
        return result

    async def answer(self, member):
        role = member["role"]
        options = {"checklist": True} if isinstance(self.plan, TeamPlan) and self.plan.checklist else {}
        value = await decide(role, self.plan.field, self.config, **options)
        await self.rpc("team.reply", team=self.team, instance=member["instance"],
                       step=1, action=ACTIONS[role], value=value)

    async def run_team(self, alarm=None):
        single = isinstance(self.plan, TeamPlan)
        result = self.plan.result if single else "report"
        dynamic = single and "team.plan" in self.backend.features
        params = {"needs": ",".join(self.plan.capabilities)} if dynamic else {"result": result}
        if not single:
            params.update(patrol=self.handle, version=alarm["version"])
        checklist = single and self.plan.checklist
        state = await self.rpc("team.checklist" if checklist else "team.start", **(self.admitted_params or params))
        self.team = state["team"]
        initial = {m["instance"]: m["role"] for m in state["members"]}
        roles = self.plan.execution_roles if single else ROLES
        if len(state["members"]) != len(initial) or tuple(initial.values()) != roles[:2]:
            raise ValueError("初始团队角色与计划不符")
        answered, seen = set(), set()
        previous = revision = expected_choice = delegation = None
        threshold = (self.admitted_params or {}).get("min_alerts")
        while True:
            if state.get("profile") != ("checklist" if checklist else None):
                raise ValueError("Guest 分类任务与审批不符")
            if state["team"] != self.team:
                raise ValueError("团队标识发生变化")
            offer = state.get("replan")
            late = (single and self.plan.two_rounds and isinstance(offer, dict)
                    and offer.get("round") == 2 and offer.get("choice") == "pending")
            revision = validate_revision(state, revision, threshold, single and self.plan.verify, initial, answered,
                                         single and (self.plan.serial_edge or (isinstance(offer, dict) and offer.get("round") == 2)), late)
            checkpoint = revision and revision["phase"] == "checkpoint"
            if checkpoint and not late and revision["skip_writer"]:
                self.plan = self.plan.without_writer()
                roles, result = self.plan.execution_roles, self.plan.result
            if single and self.plan.adaptive and revision:
                validate_replan(state, expected_choice, self.plan)
                if (self.plan.two_rounds and offer["round"] == 1 and offer["choice"] == "count"
                        and offer["can_verify"] and not state.get("retried")
                        and (len(state["members"]) > 3 or state["state"] == "completed" or state.get("report"))):
                    raise ValueError("缺少汇总后的第二轮检查点")
            elif "replan" in state:
                raise ValueError("收到未授权的重规划回执")
            if single and self.plan.mission:
                delegation = mission_receipt(state, self.plan, delegation)
                if delegation and delegation["decision"] == "accepted" and not self.plan.verify:
                    self.plan = self.plan.with_verification()
                    roles = self.plan.roles
            elif "delegation" in state:
                raise ValueError("未授权的任务委派")
            allowed = roles
            if dynamic and state.get("retried"):
                if not self.plan.fallback or not any(
                    m["instance"] == state["retried"] and m["role"] == "summary"
                    and m["exit_code"] in (-11, -4, -2) for m in state["members"]
                ):
                    raise ValueError("缺少替代角色的故障证据")
                if self.plan.mission:
                    if state["members"][3]["instance"] != state["retried"]:
                        raise ValueError("替代目标不符")
                    allowed = (*roles[:4], "summary", *roles[4:])
                else:
                    allowed = (*roles[:3], self.plan.fallback, *roles[3:])
            if dynamic and tuple(m["role"] for m in state["members"]) != allowed[:len(state["members"])]:
                raise ValueError("团队成员与批准的能力计划不一致")
            if self.programs:
                for index, member in enumerate(state["members"]):
                    program = self.programs.get(member["role"])
                    if single and self.plan.mission and index == 4 and state.get("retried"):
                        program = "ext_tally"
                    if (not program or member.get("program") != program
                            or type(member.get("registered")) is not bool
                            or ((member["requested"] or state["state"] == "completed") and not member["registered"])):
                        raise ValueError("Guest 成员未注册或程序与能力表不一致")
            if state != previous:
                self.notify("team", state)
                previous = state
            pending = []
            for member in state["members"]:
                key, role = member["instance"], member["role"]
                if role not in allowed or initial.get(key, role) != role:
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
            if checkpoint:
                resume = {"team": self.team, "message_id": state["message_id"]}
                if self.plan.adaptive:
                    offer = state["replan"]
                    if self.plan.two_rounds:
                        resume["round"] = offer["round"]
                    choice = await replan_team(self.plan, offer, revision["alerts"], state["partial"], self.config)
                    expected_choice = ({**offer, "choice": choice}, state["partial"])
                    if choice == "verify":
                        self.plan = self.plan.with_verification()
                        roles = self.plan.roles
                    state = await self.rpc("team.replan", **resume, choice=choice)
                else:
                    state = await self.rpc("team.resume", **resume)
                continue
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
        validate_team(state, alarm, self.plan, dynamic=dynamic)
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
        if checklist:
            expected = (f"rCore checklist\npending={counts['pending']} done={counts['done']} "
                        f"unknown={counts['unknown']} partial={str(state['partial']).lower()}\nproject={self.plan.field}\n")
        else:
            expected = (f"rCore AgentFS audit\nalert={counts['alert']} ready={counts['ready']} "
                        f"unknown={counts['unknown']} partial={str(state['partial']).lower()}\nfield={self.plan.field}\n")
        expected += "".join(f"{f['name']} id={f['file_id']} v{f['version']} {f['status']}\n"
                            for f in state["files"])
        if single and self.plan.mission:
            for index in state["queue"]:
                row = state["files"][index]
                action = "investigate" if row["status"] == "alert" else "check-source"
                expected += f"{row['file_id']} {action}\n"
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

    async def run(self, approved_boot, approved_catalog=None):
        self.boot = (await self.backend.call("system.ping"))["boot_id"]
        if approved_boot and self.boot != approved_boot:
            raise ValueError("审批后 Guest 已重启，请重新发起任务")
        single = isinstance(self.plan, TeamPlan)
        needed = TEAM_METHODS if single else METHODS
        if single and self.plan.checklist and not {
                "team.checklist", "team.admit", "team.plan", "team.resume"}.issubset(self.backend.features):
            raise ValueError("当前 Guest 不支持清单分类，请使用 P14-8 镜像")
        if single and self.plan.graph and not {
                "team.graph", "team.registry", "team.admit", "team.plan", "team.resume"}.issubset(self.backend.features):
            raise ValueError("当前 Guest 不支持依赖图，请使用 P14-7 镜像")
        if single and self.plan.adaptive and not {
                "team.admit", "team.plan", "team.resume", "team.replan"}.issubset(self.backend.features):
            raise ValueError("当前 Guest 不支持自主重规划，请使用提供 team.replan 的 P14-5 镜像")
        if single and self.plan.min_alerts and not {"team.admit", "team.plan", "team.resume"}.issubset(self.backend.features):
            raise ValueError("当前 Guest 不支持条件写入，请使用提供 team.resume 的 P14-4 镜像")
        if single and self.plan.result == "report":
            needed = needed | {"file.read_content"}
        if self.plan.demo:
            needed = needed | {"file.create", "file.write_text"}
        if not needed.issubset(self.backend.features):
            raise ValueError("Guest 缺少原生巡检或组队接口，请使用支持 P12 的镜像")
        self.notify("boot", {"boot_id": self.boot})
        try:
            if single:
                catalog = await discover_team(self.backend, self.boot)
                if not self.plan.demo and catalog != approved_catalog:
                    raise ValueError("审批后 Guest 能力表发生变化，未启动团队")
                if (self.plan.result == "queue" or self.plan.mission) and ("triage" not in (catalog or {})
                        or not {"team.admit", "team.plan"}.issubset(self.backend.features)):
                    raise ValueError("当前 Guest 未安装告警分诊能力")
                provider = select_provider(self.plan.provider, catalog)
                if provider and not {"team.admit", "team.plan"}.issubset(self.backend.features):
                    raise ValueError("Guest 不支持扩展准入")
                if catalog is not None:
                    require_available(self.plan, catalog)
                    if (not set(self.plan.capabilities).issubset(catalog)
                            or (self.plan.fallback and "verify" not in catalog)):
                        raise ValueError("审批计划含有 Guest 未注册的能力")
                    candidates = [self.plan]
                    if self.plan.adaptive:
                        candidates.append(self.plan.with_verification())
                    for candidate in candidates:
                        if roles_for(candidate.capabilities, catalog) != candidate.roles:
                            raise ValueError("按 Guest 输入契约组装的成员超出审批范围")
                    self.programs = {item["role"]: item["program"] for item in catalog.values() if "program" in item}
                    if provider:
                        self.programs["summary"] = "ext_" + provider
                    self.notify("registry", list(catalog.values()))
                if {"team.admit", "team.plan"}.issubset(self.backend.features):
                    params = {"needs": ",".join(self.plan.capabilities), "budget": self.plan.limit,
                              "prefer": int(self.plan.prefer)}
                    if provider:
                        params["provider"] = provider
                    if self.plan.graph:
                        params["graph"] = self.plan.graph
                        receipt = dict(await self.rpc("team.graph", **params))
                        if (receipt.pop("graph", None) != self.plan.graph
                                or receipt.pop("serial_edge", None) is not self.plan.serial_edge):
                            raise ValueError("Guest 解析的依赖图与审批不一致")
                    else:
                        receipt = await self.rpc("team.admit", **params)
                    if provider and receipt.pop("provider", None) != self.programs["summary"]:
                        raise ValueError("Guest 汇总扩展与审批不一致")
                    selected = self.plan.resolve_admission(receipt)
                    self.notify("admission", receipt)
                    if selected is None:
                        raise ValueError(f"{MODES[receipt['mode']]}，未创建成员或写入样本")
                    self.admitted_params = {**params, "expected": receipt["mode"]}
                    if not selected.mission and "team.resume" in self.backend.features and "summary" in selected.roles:
                        self.admitted_params["min_alerts"] = selected.min_alerts
                        if selected.adaptive:
                            self.admitted_params["adaptive"] = 2 if selected.two_rounds else 1
                    self.plan = selected
                elif self.plan.budget is not None or self.plan.prefer:
                    raise ValueError("当前 Guest 不支持资源预算，请使用提供 team.admit 的 P14-3 镜像")
                elif "team.plan" in self.backend.features:
                    preview = await self.rpc("team.plan", needs=",".join(self.plan.capabilities))
                    if preview != {"roles": list(self.plan.roles), "fallback": self.plan.fallback}:
                        raise ValueError("Guest 选型与审批范围不一致，未启动团队")
                    self.notify("plan", preview)
                elif self.plan.verify:
                    raise ValueError("当前 Guest 不支持交叉核验，请使用提供 team.plan 的 P14 镜像")
                else:
                    self.notify("legacy", {})
                if self.plan.demo:
                    # The demo always gets its own disposable Guest; no writes on a live search.
                    other = "unrelated" if self.plan.field != "unrelated" else "other"
                    field = self.plan.field
                    samples = (("alpha", f"{field}=ready"), ("beta", f"{field}=alert"), ("other", f"{other}=alert"))
                    if self.plan.result == "queue" or self.plan.mission:
                        samples = (("alpha", f"{field}=missing"), ("beta", f"{field}=ready"), ("gamma", f"{field}=alert"))
                    if self.plan.checklist:
                        samples = (("release", f"{field}\n- [x] Build\n- [ ] Ship"),
                                   ("tests", f"{field}\n- [X] Test"),
                                   ("other", f"{other}\n- [ ] Review"))
                    for name, content in samples:
                        sample = await self.rpc("file.create", name=name)
                        await self.rpc("file.write_text", file_id=sample["file_id"], content=content)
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

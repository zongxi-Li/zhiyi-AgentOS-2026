"""Adapt bounded patrols to the existing desktop Chat approval and trace contracts."""
import asyncio
import logging
import time
from contextlib import nullcontext
from uuid import uuid4

from adapters.kernel.protocols import KernelAdapterError
from app.llm.chat_stream import ChatStreamEvent, ChatStreamEventType as Event
from app.tools.contracts import ToolExecutionRecord
from app.tools.guest_patrol import Patrol
from app.tools.patrol_guest import demo_guest
from app.tools.permissions import PermissionDeniedError
from app.tools.team_planner import MODES, PRIORITIES, RESULTS, ROLES, TeamRequest, discover_team, plan_team

log = logging.getLogger(__name__)


def team_snapshot(state, version, *, verified=False):
    """Project only Guest control-plane facts. Never stream file contents or grants here."""
    fields = ("role", "pid", "instance", "domain_id", "generation", "requested", "released", "exit_code")
    members = [{**{k: m[k] for k in fields},
                **{k: m[k] for k in ("program", "registered") if k in m}} for m in state["members"]]
    # P12 defines the execution dependencies. Only search -> audit has an IPC receipt.
    revision = state.get("revision")
    serial = revision and revision["phase"] == "serial"
    by_role = {}
    edges = []
    for member in members:
        role = member["role"]
        parents = {"triage": ("audit",), "audit": ("search",), "summary": ("audit",), "counter": ("audit",),
                   "writer": ("summary", "counter")}.get(role, ())
        if (role in ("summary", "counter") and state.get("retried")
                and by_role.get("summary", {}).get("instance") == state["retried"]):
            parents = ("summary",)
        if state.get("delegation") and role in ("summary", "counter", "writer"):
            parents = (next(reversed(by_role)),)
        if serial and role in ("summary", "counter", "writer"):
            parents = (next(reversed(by_role)),) if by_role else ()
        for source in parents:
            if source not in by_role or (role == "writer" and by_role[source]["exit_code"] != 0):
                continue
            edge = {"source": by_role[source]["instance"], "target": member["instance"]}
            if role == "audit" and state.get("message_id"):
                edge["message_id"] = state["message_id"]
            edges.append(edge)
        by_role[role] = member
    snapshot = {"team": state["team"], "state": state["state"], "members": members, "edges": edges}
    if state.get("delegation"):
        snapshot["delegation"] = dict(state["delegation"])
        if "counter" in by_role:
            edges.append({"source": by_role["triage"]["instance"], "target": by_role["counter"]["instance"],
                          "message_id": state["delegation"]["request"]})
    if verified and "queue" in state and state["state"] == "completed":
        snapshot["queue"] = [{"file_id": state["files"][i]["file_id"], "status": state["files"][i]["status"]}
                             for i in state["queue"]]
    if revision:
        snapshot["revision"] = {k: revision[k] for k in ("phase", "free", "waited", "alerts", "min_alerts", "skip_writer")}
    if state.get("profile") == "checklist" and state.get("summary"):
        snapshot["checklist"] = {k: state["summary"][k] for k in ("pending", "done", "unknown")}
    if state.get("replan"):
        snapshot["replan"] = {k: state["replan"][k] for k in ("choice", "can_verify", "matches", "unknown", "free", "round")
                              if k in state["replan"]}
    if version is not None:
        snapshot["version"] = version
    if state.get("verified") is True:
        snapshot["verified"] = True
    if state.get("retried"):
        snapshot["retried"] = state["retried"]
    if verified and "report" in state:
        snapshot["report"] = {k: state["report"][k] for k in ("file_id", "name")}
    return snapshot


async def stream_guest_task(plan, context, config, session, text):
    queue = asyncio.Queue()
    records, lines = [], []
    running = {}
    root = uuid4().hex
    boot = None
    listener, teams = {}, {}
    admission = registry = None
    single = isinstance(plan, TeamRequest)
    root_tool = "kernel.team.start" if single else "kernel.patrol.start"

    def topology():
        if single and (teams or admission):
            return {"patrolTopology": {"boot_id": boot, "demo": plan.demo, "field": plan.field,
                                       **({"profile": "checklist"} if plan.checklist else {}),
                                       "result": plan.result, "roles": admission["roles"] if admission else plan.roles,
                                       "capabilities": plan.capabilities, **({"admission": admission} if admission else {}),
                                       **({"priority": PRIORITIES[plan.adaptive]} if plan.adaptive else {}),
                                       **({"registry": registry} if registry else {}),
                                       "teams": list(teams.values())}}
        if not listener:
            return {}
        return {"patrolTopology": {"boot_id": boot, "demo": plan.demo, "field": plan.field,
                                   "listener": dict(listener), "teams": list(teams.values())}}

    def send(kind, **data):
        queue.put_nowait((kind, data))

    def write(line):
        lines.append(line + "\n")
        send(Event.CONTENT_DELTA, delta=lines[-1])

    def start(key, tool):
        running[key] = (tool, time.monotonic())
        send(Event.TOOL_START, callId=key, toolName=tool)

    def finish(key, summary, evidence, error=None):
        tool, started = running.pop(key)
        status = "failed" if error else "completed"
        record = ToolExecutionRecord(
            callId=key, toolName=tool, status=status, outputSummary=summary,
            durationMs=round((time.monotonic() - started) * 1000), errorCode=error,
            activity={"kind": "kernel_operation", "tool": tool, "guest": "rCore",
                      "status": status, "summary": summary, "kernelEvidence": {"boot_id": boot, **evidence},
                      **(topology() if key == root else {})},
        ).public_dict()
        records.append(record)
        send(Event.TOOL_ERROR if error else Event.TOOL_RESULT, **record)

    def role_label(role):
        return "清单分类" if single and plan.checklist and role == "audit" else ROLES[role]

    def notify(kind, state):
        nonlocal boot, admission, registry
        if kind == "registry":
            registry = state
            write(f"Guest 已注册 {len(state)} 种能力 · " + "、".join(role_label(x["role"]) for x in state))
        if kind == "admission":
            admission = state
            if plan.graph:
                admission = {**state, "graph": plan.graph, "serial_edge": plan.serial_edge,
                             "counter_first": plan.counter_first}
                order = " · 汇总等待独立计数" if plan.counter_first else " · 独立计数等待汇总" if plan.serial_edge else ""
                write("Guest 已校验能力依赖图" + order)
            mode = "自主重规划 · 初始计划" if plan.adaptive and state["roles"] else MODES[state["mode"]]
            write(f"**{mode}** · 空闲域 {state['free']}/{state['capacity']} · "
                  f"需求峰值 {state['peak']} 个域 · 计划使用 {state['planned']}/{state['budget']} 个实例")
            if state["roles"]:
                write("计划角色 · " + "、".join(role_label(r) for r in (plan.execution_roles if plan.counter_first else state["roles"])))
        if kind in ("version", "reaped"):
            listener.update({k: state[k] for k in ("patrol", "pid", "file_id", "version", "state",
                                                   "status", "reaped", "claimed")})
        elif kind in ("team", "report", "result"):
            revision = state.get("revision")
            previous = teams.get(state["team"], {})
            last = previous.get("revision", {})
            if state.get("delegation") and not previous.get("delegation"):
                link = state["delegation"]
                label = {"accepted": "同意委派独立计数", "skipped": "无待处理项，保留单路汇总",
                         "denied": "预算不足，拒绝核验并停止写入"}[link["decision"]]
                write(f"分诊实例 {link['sender']} 发起协商 · IPC #{link['request']} · {label}")
            offer = state.get("replan")
            if offer and offer["choice"] != previous.get("replan", {}).get("choice"):
                if not offer["can_verify"] and offer["choice"] != "pending":
                    write("实例预算仅允许单路汇总，未调用重规划模型。")
                elif offer["choice"] != "pending":
                    change = "追加独立计数，执行交叉核验" if offer["choice"] == "verify" else "保留单路汇总"
                    stage = f"第 {offer['round']} 轮" if "round" in offer else ""
                    write(f"宿主模型重规划{stage} · {change} · Guest 已确认")
            if revision and revision["phase"] != last.get("phase"):
                phase = revision["phase"]
                if phase == "checkpoint":
                    decision = ""
                    if revision["min_alerts"]:
                        effect = "跳过写入" if revision["skip_writer"] else "保留写入角色"
                        decision = f" · 门槛 {revision['min_alerts']} 条，{effect}"
                    if offer and offer.get("round") == 2:
                        write("汇总结果已校验，执行域已释放 · 等待第二轮决策")
                    elif single and plan.checklist:
                        write(f"清单分类完成 · 仍有待办的文件 {revision['alerts']} 份")
                    else:
                        write(f"检索和复核已释放 · 本批告警 {revision['alerts']} 条{decision}")
                    if offer and offer["can_verify"] and state["state"] == "running":
                        write(f"宿主模型正在重规划 · 命中 {offer['matches']} 条 · "
                              f"未知 {offer['unknown']} 条 · 空闲域 {offer['free']}")
                else:
                    mode = {"waiting": "等待空闲执行域", "serial": "改为串行双路核验",
                            "parallel": "并行双路核验", "single": "单路统计"}[phase]
                    write(f"当前空闲域 {revision['free']} · {mode}")
            teams[state["team"]] = team_snapshot(state, listener.get("version"), verified=kind in ("report", "result"))
        if kind in ("version", "team", "report", "result", "admission"):
            send(Event.TOOL_RESULT, callId=root, toolName=root_tool, status="running",
                 activity={"kind": "kernel_operation", "status": "running", "guest": "rCore",
                           "summary": "团队执行中" if single else "巡检执行中", "kernelEvidence": {"boot_id": boot, **listener},
                           **topology()})
        if kind == "boot":
            boot = state["boot_id"]
            target = "临时演示 Guest" if plan.demo else "当前 Guest"
            source = f"AgentFS 字段 `{plan.field}`" if single else f"监听 `{plan.name}` 的 `{plan.field}`"
            write(f"**{target}** · `{boot}` · {source}\n")
        elif kind == "plan":
            write("Guest 已确认能力计划 · " + "、".join(plan.capabilities))
        elif kind == "legacy":
            write("当前 Guest 使用原有组队接口，汇总异常时仅支持同角色重试。")
        elif kind == "version":
            action = ("触发组队" if state["state"] == "triggered" else
                      "未发生新的告警转换" if state["status"] == "alert" else "继续监听")
            write(f"- PID {state['pid']} · v{state['version']} · {state['status']} · {action}")
        elif kind == "member":
            start(f"{root}-{state['instance']}", "kernel.team." + state["role"])
            program = f" · `{state['program']}`" if state.get("program") else ""
            write(f"  - {role_label(state['role'])}{program} · PID {state['pid']} · 域 {state['domain_id']} · 实例 {state['instance']}")
        elif kind in ("result", "report"):
            if state.get("verified"):
                write("交叉核验通过，汇总与独立计数结果一致。")
            if state.get("delegation") and state.get("retried"):
                write(f"汇总实例 {state['retried']} 异常退出，由 ext_tally 接替一次。")
            elif state.get("retried") and any(m["role"] == "counter" for m in state["members"]):
                write(f"汇总实例 {state['retried']} 异常退出，已由独立计数接替。")
            for member in state["members"]:
                retried = member["exit_code"] != 0
                recovered = "ext_tally 已接替" if state.get("delegation") else "独立计数已接替" if any(m["role"] == "counter" for m in state["members"]) else "汇总已重试"
                finish(f"{root}-{member['instance']}", recovered if retried else "已释放执行域",
                       {**member, "team": state["team"], "message_id": state["message_id"]},
                       "TEAM_ROLE_RETRIED" if retried else None)
            ipc = f" · IPC #{state['message_id']}" if state["message_id"] else ""
            write(f"\n**团队 {state['team']}**{ipc} · 已释放 {len(state['members'])} 个域")
            if kind == "report":
                report = state["report"]
                if state.get("delegation"):
                    for i in state["queue"]:
                        row = state["files"][i]
                        advice = "优先排查告警" if row["status"] == "alert" else "核对原始记录，补全字段"
                        write(f"- {row['name']} · {advice}")
                write(f"已回读 `{report['name']}`（ID {report['file_id']}）\n\n```text\n{state['body']}```\n")
            else:
                labels = {"pending": "仍有待办", "done": "全部完成", "matched": "命中", "ready": "正常", "alert": "告警", "unknown": "无法判定"}
                write(f"\n本批命中 {len(state['files'])} 份文件。")
                if "queue" in state:
                    write("待处理队列（告警优先，正常项已排除）" if state["queue"] else "本批没有待处理项。")
                indices = state.get("queue", range(len(state["files"])))
                for position, index in enumerate(indices, 1):
                    row = state["files"][index]
                    prefix = f"{position}." if "queue" in state else "-"
                    write(f"{prefix} `{row['name']}` · ID {row['file_id']} · v{row['version']} · {labels[row['status']]}")
            if single and state.get("summary"):
                count = state["summary"]
                if plan.checklist:
                    write(f"\n按文件统计 · 仍有待办 {count['pending']} 份，全部完成 {count['done']} 份，无法判定 {count['unknown']} 份。")
                else:
                    write(f"\n告警 {count['alert']}，正常 {count['ready']}，无法判定 {count['unknown']}。")
            if state["partial"]:
                write("本批仅检查前 4 份匹配文件，仍有未检查记录。")

    async def emit(kind, payload):
        send(Event(kind), **payload)

    async def run():
        nonlocal plan
        start(root, root_tool)
        try:
            provider = context.catalog._kernel_tool_provider
            permissions = context.catalog.permission_service
            if not provider or not permissions:
                raise ValueError("未配置 Guest 或审批服务")
            approved_boot = None if plan.demo else (await provider.backend.call("system.ping"))["boot_id"]
            catalog = None
            if single:
                if not plan.demo:
                    catalog = await discover_team(provider.backend, approved_boot)
                plan = await plan_team(plan, config, catalog)
                title = "按告警数量保存报告" if plan.min_alerts else RESULTS[plan.result]
                if plan.checklist:
                    title = "任务清单汇总" + ("并保存报告" if plan.result == "report" else "")
                write(f"**{title}** · `{plan.field}` · 目标 {len(plan.roles)} 个角色\n\n{plan.chain}\n")
            scope = {**vars(plan), "chain": plan.chain, "result": plan.result} if single else vars(plan)
            await permissions.authorize(
                tool_name=root_tool, arguments=scope, call_id=root,
                session_id=context.session_id, workspace_id="rcore-guest",
                approval_mode=context.approval_mode, emit=emit)
            advanced = single and (plan.mission or plan.result == "queue" or bool(plan.provider) or bool(plan.graph) or bool(plan.adaptive) or plan.verify or plan.budget is not None or plan.min_alerts > 0)
            target = demo_guest(verify=advanced) if plan.demo else nullcontext(provider.backend)
            async with target as backend:
                task = Patrol(backend, plan, config, notify)
                await task.run(approved_boot, catalog)
            summary = (f"{RESULTS[plan.result]}完成，团队已回收。" if single else
                       f"已回收监听进程，共核验 {len(task.reports)} 份报告。")
            if single and plan.checklist:
                summary = "清单汇总完成，团队已回收。"
            if single and plan.min_alerts and not task.reports:
                summary = "统计完成，本批未达到写入门槛，未创建报告。团队已回收。"
            if plan.demo:
                summary += "临时 Guest 已移除，结果保留在本次对话。"
            write("\n" + summary)
            finish(root, summary, {**listener, "reports": len(task.reports)})
        except Exception as exc:
            code = getattr(exc, "code", None) or type(exc).__name__
            if isinstance(exc, PermissionDeniedError):
                reason = "审批未通过或已过期"
            elif isinstance(exc, KernelAdapterError):
                reason = f"Guest 调用失败（{code}）"
            elif isinstance(exc, TimeoutError):
                reason = "任务、模型调用或回收超时"
            elif isinstance(exc, FileNotFoundError):
                reason = "未找到 Docker，请检查本地演示环境"
            elif type(exc) in (ValueError, RuntimeError):
                reason = str(exc)
            else:
                reason = f"任务异常（{type(exc).__name__}）"
            log.warning("Patrol incomplete: %s", code)
            # Finish children first so the final record carries the team's last snapshot.
            for key in reversed(list(running)):
                finish(key, reason, {}, code)
            write(f"\n**{'团队任务' if single else '巡检'}未完成**。{reason.rstrip('。')}。")
            status = "failed"
        else:
            status = "completed"
        # The outer Chat stream already persists partial answers on failure.
        if session and status == "completed":
            await session.add_items([{"role": "assistant", "content": "".join(lines)}])
        send(Event.DONE, status=status, sources=[], toolExecutions=records,
             toolsUsed=list(dict.fromkeys(r["toolName"] for r in records)))

    async def produce():
        try:
            await run()
        finally:
            queue.put_nowait(None)

    if session:
        await session.add_items([{"role": "user", "content": text}])
    worker = asyncio.create_task(produce())
    sequence = 0
    try:
        while (item := await queue.get()) is not None:
            sequence += 1
            kind, payload = item
            yield ChatStreamEvent(event=kind, request_id=context.request_id, sequence=sequence, data=payload)
        await worker
    finally:
        if not worker.done() and not worker.cancelling():
            worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)

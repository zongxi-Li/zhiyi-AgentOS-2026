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
from app.tools.team_planner import RESULTS, ROLES, TeamRequest, plan_team

log = logging.getLogger(__name__)


def team_snapshot(state, version, *, verified=False):
    """Project only Guest control-plane facts. Never stream file contents or grants here."""
    fields = ("role", "pid", "instance", "domain_id", "generation", "requested", "released", "exit_code")
    members = [{k: m[k] for k in fields} for m in state["members"]]
    # P12 defines the execution dependencies. Only search -> audit has an IPC receipt.
    by_role = {}
    edges = []
    for member in members:
        role = member["role"]
        source = {"audit": "search", "summary": "audit", "writer": "summary"}.get(role)
        if source in by_role:
            edge = {"source": by_role[source], "target": member["instance"]}
            if role == "audit" and state.get("message_id"):
                edge["message_id"] = state["message_id"]
            edges.append(edge)
        by_role[role] = member["instance"]
    snapshot = {"team": state["team"], "state": state["state"], "members": members, "edges": edges}
    if version is not None:
        snapshot["version"] = version
    if verified:
        snapshot["report"] = {k: state["report"][k] for k in ("file_id", "name")}
    return snapshot


async def stream_guest_task(plan, context, config, session, text):
    queue = asyncio.Queue()
    records, lines = [], []
    running = {}
    root = uuid4().hex
    boot = None
    listener, teams = {}, {}
    single = isinstance(plan, TeamRequest)
    root_tool = "kernel.team.start" if single else "kernel.patrol.start"

    def topology():
        if single and teams:
            return {"patrolTopology": {"boot_id": boot, "demo": plan.demo, "field": plan.field,
                                       "result": plan.result, "roles": plan.roles, "teams": list(teams.values())}}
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

    def notify(kind, state):
        nonlocal boot
        if kind in ("version", "reaped"):
            listener.update({k: state[k] for k in ("patrol", "pid", "file_id", "version", "state",
                                                   "status", "reaped", "claimed")})
        elif kind in ("team", "report"):
            teams[state["team"]] = team_snapshot(state, listener.get("version"), verified=kind == "report")
        if kind in ("version", "team", "report"):
            send(Event.TOOL_RESULT, callId=root, toolName=root_tool, status="running",
                 activity={"kind": "kernel_operation", "status": "running", "guest": "rCore",
                           "summary": "团队执行中" if single else "巡检执行中", "kernelEvidence": {"boot_id": boot, **listener},
                           **topology()})
        if kind == "boot":
            boot = state["boot_id"]
            target = "临时演示 Guest" if plan.demo else "当前 Guest"
            source = f"AgentFS 字段 `{plan.field}`" if single else f"监听 `{plan.name}` 的 `{plan.field}`"
            write(f"**{target}** · `{boot}` · {source}\n")
        elif kind == "version":
            action = ("触发组队" if state["state"] == "triggered" else
                      "未发生新的告警转换" if state["status"] == "alert" else "继续监听")
            write(f"- PID {state['pid']} · v{state['version']} · {state['status']} · {action}")
        elif kind == "member":
            start(f"{root}-{state['instance']}", "kernel.team." + state["role"])
            write(f"  - {ROLES[state['role']]} · PID {state['pid']} · 域 {state['domain_id']} · 实例 {state['instance']}")
        elif kind in ("result", "report"):
            for member in state["members"]:
                retried = member["exit_code"] != 0
                finish(f"{root}-{member['instance']}", "汇总已重试" if retried else "已释放执行域",
                       {**member, "team": state["team"], "message_id": state["message_id"]},
                       "TEAM_ROLE_RETRIED" if retried else None)
            ipc = f" · IPC #{state['message_id']}" if state["message_id"] else ""
            write(f"\n**团队 {state['team']}**{ipc} · 已释放 {len(state['members'])} 个域")
            if kind == "report":
                report = state["report"]
                write(f"已回读 `{report['name']}`（ID {report['file_id']}）\n\n```text\n{state['body']}```\n")
            else:
                labels = {"matched": "命中", "ready": "正常", "alert": "告警", "unknown": "无法判定"}
                write(f"\n本批命中 {len(state['files'])} 份文件。")
                for row in state["files"]:
                    write(f"- `{row['name']}` · ID {row['file_id']} · v{row['version']} · {labels[row['status']]}")
            if single and state.get("summary"):
                count = state["summary"]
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
            if single:
                plan = await plan_team(plan, config)
                write(f"**{RESULTS[plan.result]}** · `{plan.field}` · 计划 {len(plan.roles)} 个角色\n\n{plan.chain}\n")
            approved_boot = None if plan.demo else (await provider.backend.call("system.ping"))["boot_id"]
            scope = {**vars(plan), "chain": plan.chain} if single else vars(plan)
            await permissions.authorize(
                tool_name=root_tool, arguments=scope, call_id=root,
                session_id=context.session_id, workspace_id="rcore-guest",
                approval_mode=context.approval_mode, emit=emit)
            async with (demo_guest() if plan.demo else nullcontext(provider.backend)) as backend:
                task = Patrol(backend, plan, config, notify)
                await task.run(approved_boot)
            summary = (f"{RESULTS[plan.result]}完成，团队已回收。" if single else
                       f"已回收监听进程，共核验 {len(task.reports)} 份报告。")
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
            for key in list(running):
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

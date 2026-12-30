"""
对话API路由
"""
from agents.exceptions import MaxTurnsExceeded
from fastapi import APIRouter, HTTPException, UploadFile, File, Form, Request
from fastapi.responses import Response, StreamingResponse
from openai import APIConnectionError, APIStatusError, APITimeoutError, BadRequestError
from pydantic import BaseModel, ConfigDict, Field
from typing import List, Dict, Literal, Optional
import asyncio
import logging
import time
import httpx
from support.model_stream_policy import ModelStreamTimeout
from uuid import uuid4
from app.services.aiservice import AIService
from app.config import settings
from app.api.chat_compaction import router as compaction_router
from app.ai_engine.model_runtime import (
    list_system_runtime_models,
    model_capability_summary,
    resolve_system_runtime_config,
)
from app.llm.chat_stream import ChatStreamEvent, ChatStreamEventType
from app.tools import get_chat_tool_runtime
from app.tools.guest_watch_report import WatchReport
from app.tools.permissions import (
    ApprovalDecision,
    ChatApprovalMode,
    ApprovalResolutionError,
    get_chat_permission_service,
)
from adapters.kernel.protocols import KernelAdapterError

router = APIRouter()

router.include_router(compaction_router)
from app.api.chat_inbox import router as inbox_router
router.include_router(inbox_router)

# 依赖注入AI服务
ai_service = AIService()
logger = logging.getLogger(__name__)

class ChatRequest(BaseModel):
    text: str
    role_id: Optional[str] = None
    context_id: Optional[str] = None
    context: Optional[List[Dict[str, str]]] = None
    context_projection: bool = False
    defer_history: bool = False
    model: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    thinking_mode: Optional[str] = None
    reasoning_effort: Optional[str] = None
    tool_mode: Literal["auto", "disabled"] = "auto"
    approval_mode: ChatApprovalMode = "ask"
    workspace_target: Literal["local", "rcore"] = "local"
    inbox_workspace: dict | None = None
    inbox_profile: str | None = None

    def resolved_thinking_mode(self) -> str:
        if self.thinking_mode:
            return self.thinking_mode
        effort = (self.reasoning_effort or "").strip().lower()
        if effort in {"", "none", "off", "disabled"}:
            return "disabled"
        # Keep the exact provider value in provider_parameters(); this is only
        # the legacy coarse mode used before capability adaptation.
        return "standard" if effort in {"low", "medium", "minimal"} else "deep"

    def provider_parameters(self) -> Dict[str, str]:
        return {"reasoning_effort": self.reasoning_effort} if self.reasoning_effort else {}

class ChatResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    text: str
    context_id: Optional[str] = Field(default=None, alias="contextId")
    confidence: float
    tokens_used: int
    animation: Optional[Dict] = None
    model_info: Optional[str] = None
    metadata: Optional[Dict] = None
    sources: Optional[List[Dict]] = None


class ChatApprovalDecisionRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    decision: ApprovalDecision
    session_id: str = Field(alias="sessionId", min_length=1)
    invocation_id: Optional[str] = Field(default=None, alias="invocationId")
    capability_id: Optional[str] = Field(default=None, alias="capabilityId")
    relative_path: Optional[str] = Field(default=None, alias="relativePath")


class ChatExecutionCancelRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    request_id: str = Field(alias="requestId", min_length=1)


@router.delete('/chat/sessions/{context_id}')
async def delete_chat_protocol_session(context_id: str):
    from app.llm.chat_session import forget_chat_sessions_safely
    try:
        await forget_chat_sessions_safely(context_id)
    except RuntimeError:
        raise HTTPException(409, '会话仍在执行，请先停止生成') from None
    return {'deleted': True}


@router.post("/chat/approvals/{approval_id}")
async def resolve_chat_approval(
    approval_id: str,
    request: ChatApprovalDecisionRequest,
):
    """Resolve one pending Chat approval without exposing Host Grant authority."""
    try:
        await get_chat_permission_service().resolve(
            approval_id,
            decision=request.decision,
            session_id=request.session_id,
            invocation_id=request.invocation_id,
            capability_id=request.capability_id,
            relative_path=request.relative_path,
        )
    except ApprovalResolutionError as error:
        raise HTTPException(
            status_code=error.status_code,
            detail={"code": error.code, "message": str(error),
                **({"approval": error.approval.model_dump(by_alias=True, mode="json")}
                   if error.approval is not None else {})},
        ) from error
    return {
        "approvalId": approval_id,
        "status": "resolved",
        "decision": request.decision.value,
    }


@router.get("/chat/models")
async def chat_models():
    """Return models available through the server-managed API connection."""
    return await list_system_runtime_models()


@router.get("/chat/model-capabilities")
async def chat_model_capabilities(model: str, base_url: str = ""):
    """Per-model capability metadata (thinking modes / efforts) without secrets.

    base_url 省略时按服务端当前激活供应商解析；自定义连接显式传入 base_url。
    """
    if not base_url.strip():
        _, resolved_base_url, _ = resolve_system_runtime_config(model)
        base_url = resolved_base_url
    return model_capability_summary(model, base_url, "")


@router.get("/chat/capabilities")
async def chat_capabilities():
    """Report server-managed model and Chat tool availability without secrets."""
    models = await list_system_runtime_models()
    return {**models, "toolRuntime": get_chat_tool_runtime().capabilities()}


@router.get("/chat/guest-workspace")
async def guest_workspace():
    return {"status": await get_chat_tool_runtime().catalog.guest_workspace_status()}


def _guest_kernel_provider():
    provider = getattr(get_chat_tool_runtime().catalog, "_kernel_tool_provider", None)
    if provider is None:
        raise HTTPException(503, detail={"code": "GUEST_WORKSPACE_DISABLED", "message": "rCore 桥接未启用"})
    return provider


class GuestLabTuning(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    boot_id: str = Field(pattern=r"^[0-9a-f]{16}$")
    domain_id: int = Field(gt=0, le=2**53 - 1)
    generation: int = Field(gt=0, le=2**53 - 1)
    parameter: Literal["weight", "heartbeat_ms"]
    value: int = Field(ge=0, le=60000)


async def _lab_rpc(params: dict | None = None):
    backend = _guest_kernel_provider().backend
    change = params is not None
    method = "lab.tune" if change else "lab.sample"
    try:
        reply = await backend.call(method, params or {}, side_effect=change, tool_name=method)
    except KernelAdapterError as exc:
        status, message = {
            "LAB_STALE": (409, "Guest 已重启或域代次已变，请刷新后再操作"),
            "KERNEL_METHOD_UNSUPPORTED": (501, "当前 Guest 镜像未提供实验室接口，请启动新版 OSCODE 镜像"),
            "NOT_AUTHORIZED": (403, "当前会话没有绑定权限，请检查 Bridge 会话配置"),
            "OUTCOME_UNKNOWN": (409, "调参结果未确认，请先刷新内核读数"),
            "KERNEL_TIMEOUT": (504, "Guest 响应超时，请检查 OSCODE 镜像和串口连接"),
        }.get(exc.code, (503, "无法读取 rCore Guest，请检查 Bridge 连接"))
        raise HTTPException(status, detail={"code": exc.code, "message": message}) from exc
    result = reply["result"]
    if not isinstance(result, dict) or result.get("boot_id") != backend.boot_id:
        raise HTTPException(502, detail={"message": "Guest 启动标识校验失败"})
    if change and any(result.get(k) != v for k, v in params.items()):
        raise HTTPException(409, detail={"message": "内核回读值与请求不符，请刷新"})
    return result


@router.get("/chat/guest-lab")
async def guest_lab(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await _lab_rpc()


class GuestAcgProbe(BaseModel):
    model_config = ConfigDict(extra="forbid")


@router.post("/chat/guest-lab/acg-probe")
async def guest_acg_probe(request: GuestAcgProbe):
    """Run only the P16 self-test in the Guest's separate one-shot shell."""
    provider = _guest_kernel_provider()
    try:
        first = (await provider.execute("kernel.shell.run", {"command": "acg_demo probe ka"})).output
        frame = first
        output = first["output"]
        # A provider collection window is four seconds. Continue the same PID
        # on a slow Guest, never restart an unconfirmed probe.
        for _ in range(3):
            if not frame["running"]:
                break
            frame = (await provider.execute("kernel.shell.poll", {"pid": first["pid"]})).output
            if any(frame[key] != first[key] for key in ("boot_id", "session_id", "pid")):
                raise HTTPException(409, detail={
                    "code": "GUEST_SHELL_SESSION_CHANGED",
                    "message": "Guest 会话已切换，已丢弃本次回执。",
                })
            output += frame["output"]
    except KernelAdapterError as exc:
        status, message = {
            "GUEST_SHELL_BUSY": (409, "Guest 正在执行其他命令，请在命令结束后重试。"),
            "KERNEL_METHOD_UNSUPPORTED": (501, "Guest 镜像缺少独立命令接口，请更新 OSCODE 镜像。"),
            "METHOD_NOT_FOUND": (501, "Guest 镜像缺少独立命令接口，请更新 OSCODE 镜像。"),
            "OUTCOME_UNKNOWN": (409, "探针执行结果未知，未自动重发。"),
            "KERNEL_TIMEOUT": (
                504,
                "Guest 尚未就绪或串口响应超时，请确认 P16 QEMU 已启动后重试。",
            ),
            "GUEST_SHELL_SESSION_CHANGED": (409, "Guest 会话已切换，已丢弃本次回执。"),
        }.get(exc.code, (503, "无法获取探针回执，请检查 rCore Bridge 和 QEMU。"))
        raise HTTPException(status, detail={"code": exc.code, "message": message}) from exc
    if frame["running"]:
        raise HTTPException(504, detail={
            "code": "GUEST_PROBE_TIMEOUT",
            "message": "等待探针超时，未自动重发。",
        })
    return {"boot_id": first["boot_id"], "pid": first["pid"],
            "exit_code": frame["exit_code"], "output": output}


@router.post("/chat/guest-lab/tune")
async def tune_guest_lab(request: GuestLabTuning):
    if request.parameter == "weight":
        valid = 1 <= request.value <= 16
    else:
        valid = request.value == 0 or 10 <= request.value <= 60000
    if not valid:
        raise HTTPException(422, detail={"message": "权重范围为 1–16，心跳为 0 或 10–60000 ms"})
    return await _lab_rpc({
        "boot_id": request.boot_id, "domain_id": request.domain_id,
        "generation": request.generation, request.parameter: request.value,
    })


class GuestTerminalInput(BaseModel):
    input: str = ""


async def _guest_terminal_rpc(method: str, parameters: dict):
    provider = _guest_kernel_provider()
    try:
        response = await provider.backend.call(method, parameters, side_effect=True, tool_name=method)
    except KernelAdapterError as exc:
        status, message = {
            "METHOD_NOT_FOUND": (501, "当前 rCore 镜像未启用 Guest 终端"),
            "GUEST_TERMINAL_CLOSED": (409, "Guest 终端已退出，请重新连接"),
        }.get(exc.code, (503, str(exc)))
        raise HTTPException(status, detail={"code": exc.code, "message": message}) from exc
    return response["result"]


@router.post("/chat/guest-terminal/open")
async def open_guest_terminal():
    return await _guest_terminal_rpc("terminal.open", {})


@router.post("/chat/guest-terminal/exchange")
async def exchange_guest_terminal(request: GuestTerminalInput):
    if len(request.input.encode("utf-8")) > 32:
        raise HTTPException(400, detail={"code": "GUEST_TERMINAL_INPUT_LIMIT", "message": "单次输入最多 32 字节"})
    return await _guest_terminal_rpc("terminal.exchange", {"input": request.input})


@router.get("/chat/guest-files")
async def guest_files(offset: int = 0):
    """Read the Guest root directory through the AOB bridge (never the host filesystem)."""
    if offset < 0 or offset > 4096:
        raise HTTPException(400, detail={"code": "GUEST_FILE_OFFSET_INVALID", "message": "目录偏移无效"})
    provider = _guest_kernel_provider()
    try:
        response = await provider.backend.call("fs.list", {"offset": offset}, tool_name="guest.files.list")
    except KernelAdapterError as exc:
        raise HTTPException(503, detail={"code": exc.code, "message": str(exc)}) from exc
    return response.get("result", {})


@router.get("/chat/guest-agent-files")
async def guest_agent_files(after: int = 0):
    if not 0 <= after < 1 << 64:
        raise HTTPException(400, detail={"message": "Guest 文件游标无效"})
    provider = _guest_kernel_provider()
    try:
        response = await provider.backend.call("file.search", {"after": after}, tool_name="guest.agent-files.list")
    except KernelAdapterError as exc:
        raise HTTPException(503, detail={"code": exc.code, "message": str(exc)}) from exc
    page = response["result"]
    return {"entries": page["files"], "next_offset": page["next"], "has_more": bool(page["next"])}


@router.get("/chat/guest-agent-file")
async def guest_agent_file(file_id: int, offset: int = 0):
    if not 0 < file_id < 1 << 64 or not 0 <= offset <= 64 * 1024:
        raise HTTPException(400, detail={"message": "Guest 文件 ID 或读取位置无效"})
    provider = _guest_kernel_provider()
    try:
        response = await provider.backend.call(
            "file.read_content", {"file_id": file_id, "offset": offset, "limit": 480},
            tool_name="guest.agent-files.read",
        )
    except KernelAdapterError as exc:
        status = 403 if exc.code == "NOT_AUTHORIZED" else 503
        raise HTTPException(status, detail={"code": exc.code, "message": str(exc)}) from exc
    return response["result"]


class GuestFileWatchStart(BaseModel):
    file_id: int = Field(gt=0, lt=1 << 64)
    generate_report: bool = False


_watch_report: WatchReport | None = None
_watch_start_lock = asyncio.Lock()


async def _guest_watch_rpc(method: str, params: dict, *, side_effect: bool = False):
    provider = _guest_kernel_provider()
    try:
        response = await provider.backend.call(method, params, side_effect=side_effect, tool_name=method)
    except KernelAdapterError as exc:
        status, message = {
            "METHOD_NOT_FOUND": (501, "当前 rCore 镜像不支持指定文件监视"),
            "GUEST_WATCH_BUSY": (409, "已有巡检等待中，请先停止该巡检"),
            "NOT_AUTHORIZED": (403, "Guest 拒绝监视此文件"),
        }.get(exc.code, (503, str(exc)))
        raise HTTPException(status, detail={"code": exc.code, "message": message}) from exc
    return {**response["result"], "boot_id": response.get("boot_id")}


@router.post("/chat/guest-file-watch")
async def guest_file_watch_start(request: GuestFileWatchStart):
    global _watch_report
    async with _watch_start_lock:
        if _watch_report and _watch_report.task and not _watch_report.task.done():
            raise HTTPException(409, detail={"message": "已有自动巡检在运行"})
        if request.generate_report:
            manifest = await _guest_watch_rpc("system.capabilities", {})
            if "agent.worker_snapshot" not in manifest["features"]:
                raise HTTPException(501, detail={"message": "当前 rCore 镜像尚未接入 Worker 正文凭证"})
        status = await _guest_watch_rpc("watch.start", {"file_id": request.file_id}, side_effect=True)
        if not request.generate_report:
            return status
        _watch_report = report = WatchReport(status["boot_id"], status["watch_id"], request.file_id)
        report.task = asyncio.create_task(report.run(_guest_kernel_provider()))
        return report.public(status)


@router.get("/chat/guest-file-watch")
async def guest_file_watch_status():
    status = await _guest_watch_rpc("watch.status", {})
    return _watch_report.public(status) if _watch_report else status


@router.delete("/chat/guest-file-watch/{watch_id}")
async def guest_file_watch_cancel(watch_id: int, boot_id: str):
    provider = _guest_kernel_provider()
    if provider.backend.boot_id != boot_id:
        raise HTTPException(409, detail={"message": "Guest 已重启，请刷新巡检状态"})
    return await _guest_watch_rpc("watch.cancel", {"watch_id": watch_id}, side_effect=True)


@router.get("/chat/guest-file")
async def guest_file(path: str, offset: int = 0, limit: int = 256):
    """Read a bounded UTF-8 Guest file preview through the AOB bridge."""
    if not path or len(path) > 127 or path in {".", ".."} or "/" in path or "\\" in path:
        raise HTTPException(400, detail={"code": "GUEST_FILE_PATH_INVALID", "message": "仅支持 Guest 根目录文件"})
    if offset < 0 or offset > 1_048_576 or limit < 1 or limit > 256:
        raise HTTPException(400, detail={"code": "GUEST_FILE_RANGE_INVALID", "message": "读取范围无效"})
    provider = _guest_kernel_provider()
    try:
        response = await provider.backend.call(
            "fs.read", {"path": path, "offset": offset, "limit": limit}, tool_name="guest.files.read"
        )
    except KernelAdapterError as exc:
        status = {
            "FILE_NOT_FOUND": 404,
            "FILE_BINARY": 415,
        }.get(exc.code, 503)
        message = "Guest 文件不是 UTF-8 文本，暂不支持预览" if exc.code == "FILE_BINARY" else str(exc)
        raise HTTPException(status, detail={"code": exc.code, "message": message}) from exc
    return response.get("result", {})


@router.get("/chat/guest-workspace/files")
async def guest_workspace_files(cursor: str = "0:0"):
    """One directory view over files visible to the current Guest Bridge."""
    parts = cursor.split(":")
    if len(parts) != 2 or any(part != "-" and (
        not part.isascii() or not part.isdecimal() or len(part) > 20
    ) for part in parts):
        raise HTTPException(400, detail={"message": "Guest 文件游标无效"})
    agent_after, root_offset = (None if part == "-" else int(part) for part in parts)
    if (agent_after is not None and agent_after >= 1 << 64
            or root_offset is not None and root_offset > 4096):
        raise HTTPException(400, detail={"message": "Guest 文件游标无效"})
    sources = []
    if agent_after is not None:
        sources.append(("agent", "受保护文件", agent_after, guest_agent_files(agent_after)))
    if root_offset is not None:
        sources.append(("root", "用户态根目录", root_offset, guest_files(root_offset)))
    pages = await asyncio.gather(*(request for _, _, _, request in sources), return_exceptions=True)
    entries, warnings = [], []
    next_parts = {"agent": "-", "root": "-"}
    for (source, label, offset, _), page in zip(sources, pages):
        if isinstance(page, HTTPException):
            message = page.detail.get("message") if isinstance(page.detail, dict) else page.detail
            warnings.append(f"{label}：{message}")
            next_parts[source] = str(offset)
            continue
        if isinstance(page, BaseException):
            raise page
        for entry in page["entries"]:
            if source == "agent":
                file_id = entry["file_id"]
                entries.append({"key": f"agent/{file_id}", "path": entry["name"], "fileId": file_id})
            else:
                entries.append({"key": f"root/{entry['name']}", "path": entry["name"]})
        if page["has_more"]:
            next_offset = int(page["next_offset"])
            if next_offset <= offset:
                raise HTTPException(502, detail={"message": f"{label}返回了无效的分页位置"})
            next_parts[source] = str(next_offset)
    if sources and len(warnings) == len(sources):
        raise HTTPException(503, detail={"message": "；".join(warnings)})
    next_cursor = ":".join(next_parts.values())
    return {"entries": entries, "next_cursor": None if next_cursor == "-:-" else next_cursor,
            "warnings": warnings}


@router.get("/chat/guest-workspace/file")
async def guest_workspace_file(key: str, offset: int = 0):
    """Resolve a directory entry to its Guest reader without guessing by filename."""
    source, _, reference = key.partition("/")
    if source == "root":
        return await guest_file(reference, offset)
    if source == "agent" and reference.isascii() and reference.isdecimal() and len(reference) <= 20:
        return await guest_agent_file(int(reference), offset)
    raise HTTPException(400, detail={"message": "Guest 文件标识无效"})


def _workspace_runtime(request: ChatRequest):
    runtime = get_chat_tool_runtime().for_workspace(request.workspace_target)
    return runtime if request.tool_mode == "auto" else runtime.scoped([])


async def _guest_workspace_error(request: ChatRequest) -> str | None:
    if request.workspace_target != "rcore" or request.tool_mode != "auto":
        return None
    status = await get_chat_tool_runtime().catalog.guest_workspace_status()
    if status == "disabled":
        return "rCore 桥接未启用，请启用后重启 OScode 服务。"
    if status != "connected":
        return "无法连接 rCore Guest，请检查 Guest 是否正在运行，或切回本机工作区。"
    return None

@router.post("/chat/text", response_model=ChatResponse)
async def chat_text(request: ChatRequest):
    """文本对话"""
    if request.workspace_target == "rcore" and request.tool_mode == "auto":
        from app.tools.guest_patrol import parse_guest_task
        try:
            if parse_guest_task(request.text):
                raise HTTPException(409, detail="团队任务需要流式对话以完成审批和回收")
        except ValueError as exc:
            raise HTTPException(400, detail=str(exc)) from exc
    if message := await _guest_workspace_error(request):
        raise HTTPException(503, detail={"code": "GUEST_WORKSPACE_UNAVAILABLE", "message": message})
    requested_thinking_mode = request.resolved_thinking_mode()
    model = request.model or ""
    base_url = request.base_url or ""
    api_key = request.api_key or ""
    if model and not base_url and not api_key:
        model, base_url, api_key = resolve_system_runtime_config(model)
    runtime = _workspace_runtime(request)
    session_id = request.context_id or f"chat_{uuid4().hex}"
    response = await runtime.run(
        request.text,
        history=request.context,
        role_id=request.role_id,
        model=model,
        base_url=base_url,
        api_key=api_key,
        thinking_mode=requested_thinking_mode,
        parameters=request.provider_parameters(),
        session_id=session_id,
        approval_mode=request.approval_mode,
        context_projection=request.context_projection,
        **({"oscode_context_compaction": True} if settings.OSCODE_CONTEXT_COMPACTION_ENABLED else {}),
    )
    usage = response.usage
    tool_executions = [item.public_dict() for item in response.tool_executions]
    tools_used = list(dict.fromkeys(item.tool_name for item in response.tool_executions))
    execution_summary = [
        {
            "stage": f"tool:{item.tool_name}:{item.call_id}",
            "status": item.status,
            "description": item.output_summary,
            "durationMs": item.duration_ms,
            "terminal": item.terminal,
            "activity": item.activity,
        }
        for item in response.tool_executions
    ]
    execution_summary.append(
        {
            "stage": "answer_generation",
            "status": "completed",
            "description": "模型完成最终回答生成",
        }
    )
    return ChatResponse(
        text=response.text,
        contextId=session_id,
        confidence=0.95,
        tokens_used=int(usage.get("total_tokens") or 0),
        model_info=response.model,
        sources=[source.public_dict() for source in response.sources],
        metadata={
            **response.metadata,
            "inputTokens": usage.get("input_tokens"),
            "outputTokens": usage.get("output_tokens"),
            "totalTokens": usage.get("total_tokens"),
            "thinkingEnabled": response.metadata.get("effectiveThinkingMode", requested_thinking_mode) != "disabled",
            "executionSummary": execution_summary,
            "toolsUsed": tools_used,
            "toolExecutions": tool_executions,
            "fallbackUsed": False,
        },
    )

def _stream_failure(error: BaseException) -> Dict[str, object]:
    """Classify a stream exception into a stable, client-facing failure payload.

    Provider payloads, request bodies and exception text are never forwarded:
    the client receives only a fixed message and a retry hint, so a stream that
    dies mid-generation is still diagnosable from the code alone.
    """
    if getattr(error, 'code', None) == 'CONTEXT_HARD_LIMIT':
        return {'code': 'AI_CONTEXT_OVERFLOW', 'message': '工作输入超出模型硬上限，且无法安全收缩。请压缩历史或缩小当前材料。', 'retryable': False}
    if str(error) == 'CHAT_SESSION_BUSY':
        return {'code': 'CHAT_SESSION_BUSY', 'message': '这个对话仍在回复，请先停止生成再继续', 'retryable': False}
    if str(error) == 'CHAT_CONTEXT_PROJECTION_STALE':
        return {'code': 'CHAT_CONTEXT_PROJECTION_STALE', 'message': '压缩投影与会话日志不一致，请刷新后重新压缩', 'retryable': False}
    if isinstance(error, MaxTurnsExceeded):
        return {
            "code": "AI_TURN_LIMIT_EXCEEDED",
            "message": "本次回复达到工具轮数上限，请重试",
            "retryable": False,
        }
    cause = error
    seen = set()
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        if isinstance(cause, ModelStreamTimeout):
            codes = {
                "first_response": ("AI_MODEL_FIRST_RESPONSE_TIMEOUT", "等待模型开始响应超时，请重试"),
                "idle": ("AI_MODEL_IDLE_TIMEOUT", "模型输出长时间停顿，本次回复已中断"),
                "total": ("AI_MODEL_TOTAL_TIMEOUT", "本次模型请求已达到时间上限"),
            }
            code, message = codes[cause.phase]
            return {"code": code, "message": message, "retryable": False}
        cause = cause.__cause__
    if isinstance(error, (asyncio.TimeoutError, TimeoutError, APITimeoutError, httpx.TimeoutException)):
        return {"code": "AI_UPSTREAM_TIMEOUT", "message": "模型响应超时，请重试", "retryable": True}
    if isinstance(error, (APIConnectionError, httpx.TransportError)):
        return {
            "code": "AI_UPSTREAM_UNREACHABLE",
            "message": "无法连接模型服务，请检查网络或代理后重试",
            "retryable": True,
        }
    if isinstance(error, BadRequestError) and "context_length" in str(error):
        return {
            "code": "AI_CONTEXT_OVERFLOW",
            "message": "上下文超出模型窗口，请缩短对话后重试",
            "retryable": False,
        }
    if isinstance(error, APIStatusError):
        status = int(getattr(error, "status_code", 0) or 0)
        return {
            "code": "AI_UPSTREAM_REJECTED",
            "message": f"模型服务拒绝了本次请求（HTTP {status}）",
            "retryable": status == 429 or status >= 500,
        }
    return {"code": "AI_STREAM_FAILED", "message": "回复生成失败，请重试", "retryable": True}


async def _stream_sse_events(
    chunks,
    http_request: Request,
    heartbeat_interval: float,
    *,
    request_id: str = "anonymous",
    context_id: Optional[str] = None,
):
    """Forward model chunks while emitting comments and promptly cancelling the iterator."""
    iterator = chunks.__aiter__()
    pending_chunk = None
    sequence = 0
    saw_done = False
    try:
        while True:
            if await http_request.is_disconnected():
                logger.info("SSE client disconnected before next model chunk")
                return

            pending_chunk = asyncio.create_task(iterator.__anext__())
            while not pending_chunk.done():
                done, _ = await asyncio.wait({pending_chunk}, timeout=heartbeat_interval)
                if pending_chunk in done:
                    break
                if await http_request.is_disconnected():
                    logger.info("SSE client disconnected while awaiting model chunk")
                    return
                # Keep the comment for legacy clients, and emit a real event
                # because the Java WebClient SSE bridge drops comments.
                sequence += 1
                heartbeat = ChatStreamEvent(
                    event=ChatStreamEventType.HEARTBEAT,
                    request_id=request_id,
                    sequence=sequence,
                    data={"status": "waiting"},
                )
                yield ": heartbeat\n\n"
                yield f"event: {heartbeat.event.value}\ndata: {heartbeat.sse_data()}\n\n"

            try:
                chunk = pending_chunk.result()
            except StopAsyncIteration:
                if not saw_done:
                    sequence += 1
                    done = ChatStreamEvent(
                        event=ChatStreamEventType.DONE,
                        request_id=request_id,
                        sequence=sequence,
                        data={"status": "completed", "contextId": context_id},
                    )
                    yield f"event: {done.event.value}\ndata: {done.sse_data()}\n\n"
                return

            sequence += 1
            if isinstance(chunk, ChatStreamEvent):
                # 心跳也占用传输序号。沿用 Runtime 的局部序号会在等待后倒退，
                # 因此由 SSE 边界统一编号，保留原事件供协议日志等调用方使用。
                stream_event = chunk.model_copy(update={"sequence": sequence})
            else:
                stream_event = ChatStreamEvent(
                    event=ChatStreamEventType.CONTENT_DELTA,
                    request_id=request_id,
                    sequence=sequence,
                    data={"delta": str(chunk)},
                )
            if stream_event.event == ChatStreamEventType.DONE:
                saw_done = True
                if context_id:
                    stream_event.data.setdefault("contextId", context_id)
            yield f"event: {stream_event.event.value}\ndata: {stream_event.sse_data()}\n\n"
            pending_chunk = None
    except asyncio.CancelledError:
        logger.info("SSE generation cancelled by downstream")
        raise
    except Exception as error:
        failure = _stream_failure(error)
        logger.exception(
            "SSE model stream failed. type=%s code=%s", type(error).__name__, failure["code"]
        )
        sequence += 1
        stream_event = ChatStreamEvent(
            event=ChatStreamEventType.ERROR,
            request_id=request_id,
            sequence=sequence,
            data=dict(failure),
        )
        yield f"event: error\ndata: {stream_event.sse_data()}\n\n"
    finally:
        if pending_chunk is not None and not pending_chunk.done():
            pending_chunk.cancel()
            await asyncio.gather(pending_chunk, return_exceptions=True)
        close = getattr(iterator, "aclose", None)
        if close is not None:
            await close()


@router.post("/chat/text/stream")
async def chat_text_stream(chat_request: ChatRequest, http_request: Request):
    """流式文本对话 (SSE)"""
    if chat_request.defer_history and chat_request.context is None:
        from app.llm.chat_session import has_protocol_history
        # Resolve the same provider route used by AgentsToolRuntime before any side effects.
        if not chat_request.base_url and not chat_request.api_key:
            model, base, key = resolve_system_runtime_config(chat_request.model or "")
            chat_request.model, chat_request.base_url, chat_request.api_key = model, base, key
        if chat_request.inbox_profile or not await asyncio.to_thread(
            has_protocol_history, chat_request.context_id, chat_request.model or "",
            chat_request.base_url or "", chat_request.role_id,
        ):
            return Response(status_code=428, headers={"X-Chat-Bootstrap": "required"})

    async def event_stream():
        preparation_started = time.perf_counter()
        request_id = f"chat_{uuid4().hex}"
        session_id = chat_request.context_id or request_id
        if message := await _guest_workspace_error(chat_request):
            failure = ChatStreamEvent(event=ChatStreamEventType.ERROR, request_id=request_id, sequence=1,
                data={"code": "GUEST_WORKSPACE_UNAVAILABLE", "message": message})
            yield f"event: error\ndata: {failure.sse_data()}\n\n"
            return
        if chat_request.inbox_profile:
            from app.llm.profiles import get_profile_store
            if chat_request.inbox_profile == 'environment':
                model, base, key = resolve_system_runtime_config(chat_request.model or '')
            else:
                profile = next((item for item in get_profile_store().list_profiles()
                    if 'stored:' + item.name == chat_request.inbox_profile and item.is_usable()), None)
                if profile is None:
                    raise ValueError('INBOX_MODEL_PROFILE_UNAVAILABLE')
                model, base, key = chat_request.model or profile.model, profile.base_url, profile.resolved_api_key()
            if base.rstrip('/') != (chat_request.base_url or '').rstrip('/'):
                raise ValueError('INBOX_MODEL_PROFILE_CHANGED')
            chat_request.model, chat_request.base_url, chat_request.api_key = model, base, key
        if chat_request.model and not chat_request.base_url and not chat_request.api_key:
            chat_request.model, chat_request.base_url, chat_request.api_key = resolve_system_runtime_config(chat_request.model)
        config_resolved = time.perf_counter()
        runtime = _workspace_runtime(chat_request)
        chunks = runtime.stream(
            chat_request.text,
            history=chat_request.context,
            role_id=chat_request.role_id,
            model=chat_request.model or "",
            base_url=chat_request.base_url or "",
            api_key=chat_request.api_key or "",
            thinking_mode=chat_request.resolved_thinking_mode(),
            parameters=chat_request.provider_parameters(),
            request_id=request_id,
            session_id=session_id,
            approval_mode=chat_request.approval_mode,
            context_projection=chat_request.context_projection,
            _expected_workspace=chat_request.inbox_workspace,
            _started_at=preparation_started,
            _preparation_timings={'profileResolveMs': round((config_resolved - preparation_started) * 1000),
                'catalogBuildMs': round((time.perf_counter() - config_resolved) * 1000)},
            **({"oscode_context_compaction": True} if settings.OSCODE_CONTEXT_COMPACTION_ENABLED else {}),
        )
        async for event in _stream_sse_events(
                chunks,
                http_request,
                max(settings.SSE_HEARTBEAT_INTERVAL, 0.1),
                request_id=request_id,
                context_id=session_id,
        ):
            yield event
    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/chat/text/cancel")
async def chat_text_cancel(request: ChatExecutionCancelRequest):
    """Cancel the active Local Runtime process for one Chat stream."""
    cancelled = await get_chat_tool_runtime().cancel(request.request_id)
    return {"requestId": request.request_id, "cancelled": cancelled}


@router.post("/chat/voice")
async def chat_voice(
    audio: UploadFile = File(...),
    role_id: Optional[str] = Form(None)
):
    """语音对话"""
    audio_data = await audio.read()
    response = await ai_service.recognize_speech(audio_data)

    # 根据识别的文本生成回复
    chat_response = await ai_service.generate_text(
        text=response["text"],
        role_id=role_id
    )

    return {
        "text": chat_response["text"],
        "confidence": chat_response["confidence"],
        "recognized_text": response["text"]
    }


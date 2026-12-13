"""Mission explorer routes for frozen Run workspaces and legacy single-root hosts."""
from __future__ import annotations

import base64
import logging
from collections.abc import Awaitable, Callable
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from app.security.internal_auth import current_trusted_user
from app.tools.permissions import normalize_relative_path


class WorkspaceBinaryFallbackNeeded(Exception):
    """文本编辑链拒绝（FS_NOT_TEXT/FS_TOO_LARGE）：读取端点改走二进制读 + 预览提取。

    只在读取链内做控制流；保存/列表调用方各自映射回 409/413/415。
    """
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class WorkspaceFileSaveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    path: str = Field(min_length=1, max_length=4096)
    content: str = Field(max_length=1_048_576)
    expected_version: str = Field(alias="expectedVersion", min_length=1, max_length=512)
    operation_id: str = Field(alias="operationId", pattern=r"^[a-zA-Z0-9_-]{16,80}$")


logger = logging.getLogger(__name__)

_FILE_CAPABILITIES = {'read_file': 'fs.read', 'list_files': 'fs.list', 'write_file': 'fs.write'}


def workspace_failure(code: str, tool_name: str):
    if code in {"FS_NOT_TEXT", "FS_TOO_LARGE"}:
        if tool_name == "read_file":
            raise WorkspaceBinaryFallbackNeeded(code)
        raise HTTPException(413 if code == "FS_TOO_LARGE" else 415, code)
    if code in {"FS_STALE_VERSION", "FS_NOT_OBSERVED"}:
        raise HTTPException(status_code=409, detail="File changed on disk; reload before saving")
    if code in {"PATH_INVALID", "DIRECTORY_REQUIRED", "LIST_LIMIT_EXCEEDED"}:
        raise HTTPException(status_code=400, detail=code)
    if code in {"PATH_NOT_FOUND", "PARENT_NOT_FOUND", "FS_NOT_FOUND"}:
        raise HTTPException(status_code=404, detail="workspace path not found")
    if code in {
        "PATH_OUTSIDE_WORKSPACE", "CAPABILITY_DENIED", "GRANT_REVOKED", "GRANT_EXPIRED"
    }:
        raise HTTPException(status_code=403, detail="workspace access denied")
    raise HTTPException(status_code=503, detail="workspace file capability unavailable")


def listing_children(relative_path: str, entries, max_entries: int) -> list[dict]:
    # Hands entries have name/type; derive child paths from the authorized
    # directory instead of requiring an executor-specific path field.
    if not isinstance(entries, list):
        raise HTTPException(status_code=502, detail="workspace listing response is invalid")
    if len(entries) > max_entries:
        raise HTTPException(status_code=400, detail="LIST_LIMIT_EXCEEDED")
    children = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if (not isinstance(name, str) or name in {"", ".", ".."}
                or any(c in name for c in "/\\:\x00") or item.get("type") not in {"file", "directory"}):
            continue
        child_path = name if relative_path == "." else relative_path.rstrip("/") + "/" + name
        children.append({"name": name, "type": item["type"], "path": child_path})
    return children


def text_snapshot(result: dict) -> tuple[str, object]:
    content = result.get("content", result.get("text"))
    if (not isinstance(content, str) or result.get("binary") or result.get("isBinary")
            or result.get("encoding") == "base64" or "\x00" in content):
        raise HTTPException(status_code=415, detail="Only text files can be previewed")
    if len(content.encode("utf-8")) > 1_048_576:
        raise HTTPException(status_code=413, detail="File exceeds the 1 MiB preview limit")
    return content, result.get("version")


def binary_preview(workspace_root: str, relative_path: str, result: dict) -> dict:
    """二进制重读的结果交给 workspace_preview 生成只读载荷（与桌面链同一合同）。"""
    if result.get("binary") is not True or result.get("encoding") != "base64" or not isinstance(result.get("content"), str):
        raise HTTPException(status_code=502, detail="workspace response is invalid")
    from app.services import workspace_preview
    try:
        raw = base64.b64decode(result["content"], validate=True)
    except Exception as exc:
        raise HTTPException(status_code=502, detail="workspace response is invalid") from exc
    payload = workspace_preview.extract_preview(relative_path, raw)
    return {"workspaceRoot": workspace_root, "path": relative_path, "version": None, **payload}


async def read_file_preview(execute_file: Callable[[dict], Awaitable[tuple[str, str, dict]]]) -> dict:
    """Read through `execute_file(arguments)` for one fixed path; non-text files fall back to a binary preview."""
    try:
        workspace_root, relative_path, result = await execute_file({"versioned": True})
    except WorkspaceBinaryFallbackNeeded:
        try:
            workspace_root, relative_path, result = await execute_file({"binary": True})
        except WorkspaceBinaryFallbackNeeded as exc:
            # 旧执行器不支持二进制读取，或文件超出 32 MiB 预览上限：保留原状态码。
            if exc.code == "FS_TOO_LARGE":
                raise HTTPException(status_code=413, detail="File exceeds the 32 MiB preview limit") from exc
            raise HTTPException(status_code=415, detail="Only UTF-8 text files can be opened") from exc
        return binary_preview(workspace_root, relative_path, result)
    content, version = text_snapshot(result)
    return {"workspaceRoot": workspace_root, "path": relative_path, "content": content,
            "version": version}


def register_workspace_files(router: APIRouter, runtime, require_mission_access: Callable, load_run: Callable):
    def workspace_run_id(mission_id: str, run_id: str | None):
        require_mission_access(mission_id)
        if run_id:
            if getattr(runtime, "workspace_authority", None) is None:
                if load_run(run_id, readonly=True).mission_id != mission_id:
                    raise HTTPException(404, "run not found")
            return run_id
        if getattr(runtime, "workspace_authority", None) is None:
            return None
        # Legacy callers without runId are unambiguous only for a single Run.
        actor = current_trusted_user()
        runs = runtime.workflow_store.list_run_overviews(
            mission_id=mission_id, page_size=2,
            owner_user_id=actor.user_id if actor else None,
            owner_tenant_id=actor.tenant_id if actor else None,
        )
        if not runs.total:
            raise HTTPException(403, "Mission has no frozen workspace Run")
        if runs.total != 1:
            raise HTTPException(409, "Select a Run before opening workspace files")
        return runs.items[0].run_id

    async def execute_workspace_file(mission_id: str, path: str, tool_name: str, arguments: dict, *, run_id: str | None, save_operation: str | None = None):
        """Revalidate the frozen grant on every read or write, including a preview retry."""
        relative_path = normalize_relative_path(path)
        if relative_path is None or len(relative_path) > 4096:
            raise HTTPException(status_code=400, detail="workspace-relative path is invalid")

        client = getattr(runtime, "local_runtime_client", None)
        authority = getattr(runtime, "workspace_authority", None)
        authorization = getattr(runtime, "local_runtime_authorization", None)
        if client is None or (authority is None and authorization is None):
            raise HTTPException(status_code=503, detail="workspace file capability unavailable")

        if authority is not None:
            if not run_id:
                raise HTTPException(409, "Workspace Run is required")
            selected_run = load_run(run_id, readonly=True)
            if selected_run.mission_id != mission_id:
                raise HTTPException(404, "run not found")
            try:
                authorization = authority.resolve(selected_run)
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from exc
            from contracts.capability import CapabilityInvocation
            from contracts.local_runtime import LocalRuntimeExecutionLimits
            capability = _FILE_CAPABILITIES[tool_name]
            business = dict(arguments, path=relative_path)
            business.pop('maxEntries', None)
            call_id = f'workspace-human:{mission_id}:{run_id}:{save_operation or uuid4().hex}'
            result = await client.execute(CapabilityInvocation(invocationId=call_id, capabilityId=capability, input=business),
                resource_id=runtime.local_runtime_resource.profile.runtime_id, authorization=authorization,
                limits=LocalRuntimeExecutionLimits(timeoutSeconds=30, maxStdoutBytes=64000, maxStderrBytes=32000),
                idempotency_key=call_id)
            if result.status != 'completed':
                workspace_failure(result.error.code if result.error else 'LOCAL_RUNTIME_FAILED', tool_name)
            frozen = selected_run.input.get('workspaceBinding')
            workspace_root = frozen['workspaceRoot'] if isinstance(frozen, dict) else await client.workspace_root(authorization)
            if not isinstance(result.output, dict):
                raise HTTPException(502, "workspace response is invalid")
            return workspace_root, relative_path, result.output

        try:
            workspace_root = await client.workspace_root(authorization)
            from app.tools import get_chat_tool_runtime

            catalog = get_chat_tool_runtime().catalog
            session_id = f"workspace-explorer:{mission_id}"
            call_id = f"workspace-save:{mission_id}:{save_operation}" if save_operation else f"workspace-explorer:{uuid4().hex}"

            async def confirm_user_save(event, data):
                # This authenticated endpoint represents the human's explicit Save
                # action. Resolve only this invocation, once; DENY policy still wins.
                if event == "approval_required" and save_operation:
                    from app.tools.permissions import ApprovalDecision
                    approval = data["approval"]
                    await catalog.permission_service.resolve(
                        approval["approvalId"], decision=ApprovalDecision.ALLOW_ONCE,
                        session_id=session_id, invocation_id=call_id,
                        capability_id="fs.write", relative_path=relative_path)

            payload = await catalog.execute(
                tool_name,
                {"path": relative_path, **arguments},
                call_id=call_id,
                session_id=session_id,
                **({"permission_event_sink": confirm_user_save} if save_operation else {}),
            )
        except HTTPException:
            raise
        except Exception as exc:
            from app.tools.local_runtime import LocalRuntimeToolError
            from app.tools.permissions import PermissionDeniedError

            if isinstance(exc, PermissionDeniedError):
                raise HTTPException(status_code=403, detail="workspace access denied") from exc
            if isinstance(exc, LocalRuntimeToolError):
                workspace_failure(exc.code, tool_name)
            logger.warning("Workspace file listing unavailable: %s", type(exc).__name__)
            raise HTTPException(status_code=503, detail="workspace file capability unavailable") from exc

        result = payload.data.get("result") if isinstance(payload.data, dict) else None
        if not isinstance(result, dict):
            raise HTTPException(status_code=502, detail="workspace response is invalid")
        return workspace_root, relative_path, result

    @router.get("/missions/{mission_id}/workspace/files")
    async def list_workspace_files(
        mission_id: str, path: str = Query(default="."),
        max_entries: int = Query(default=1000, alias="maxEntries", ge=1, le=1000),
        run_id: str | None = Query(default=None, alias="runId", min_length=1),
    ):
        workspace_root, relative_path, result = await execute_workspace_file(
            mission_id, path, "list_files", {"maxEntries": max_entries}, run_id=workspace_run_id(mission_id, run_id))
        return {
            "workspaceRoot": workspace_root,
            "path": relative_path,
            "entries": listing_children(relative_path, result.get("entries"), max_entries),
        }

    @router.get("/missions/{mission_id}/workspace/file")
    async def read_workspace_file(mission_id: str, path: str = Query(min_length=1),
                                  run_id: str | None = Query(default=None, alias="runId", min_length=1)):
        return await read_workspace_snapshot(mission_id, path, workspace_run_id(mission_id, run_id))

    async def read_workspace_snapshot(mission_id: str, path: str, run_id: str | None):
        return await read_file_preview(lambda arguments: execute_workspace_file(
            mission_id, path, "read_file", arguments, run_id=run_id))

    @router.post("/missions/{mission_id}/workspace/file")
    async def save_workspace_file(mission_id: str, body: WorkspaceFileSaveRequest,
                                  run_id: str | None = Query(default=None, alias="runId", min_length=1)):
        # No client-selected root, Grant or security profile. Never fall back to
        # a plain overwrite if this backend lacks conditional-write support.
        run_id = workspace_run_id(mission_id, run_id)
        if "\x00" in body.content:
            raise HTTPException(status_code=415, detail="Only text files can be saved")
        if len(body.content.encode("utf-8")) > 1_048_576:
            raise HTTPException(status_code=413, detail="File exceeds the 1 MiB editor limit")
        snapshot = await read_workspace_snapshot(mission_id, body.path, run_id)
        if not snapshot.get("version"):
            raise HTTPException(status_code=409, detail="This runtime supports read-only editing; conditional writes unavailable")
        if snapshot["version"] != body.expected_version:
            raise HTTPException(status_code=409, detail="File changed on disk; reload before saving")
        root, path, result = await execute_workspace_file(
            mission_id, body.path, "write_file",
            {"content": body.content, "expectedVersion": body.expected_version, "overwrite": True},
            run_id=run_id, save_operation=body.operation_id)
        return {"workspaceRoot": root, "path": path, "version": result.get("version")}

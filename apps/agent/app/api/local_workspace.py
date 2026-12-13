"""User-visible selection of any accessible directory through backend-issued grants.

The default native environment supports live selection. Legacy integrations that
do not configure a workspace authority retain their startup-scoped grant.
"""
import logging
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from app.api.mission_workspace_files import (
    WorkspaceBinaryFallbackNeeded, listing_children, read_file_preview, workspace_failure,
)
from app.security.internal_auth import current_trusted_user
from app.tools.permissions import normalize_relative_path

logger = logging.getLogger(__name__)


class WorkspaceSelection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    path: str


def create_router(runtime):
    router = APIRouter()

    async def binding():
        if current_trusted_user() is None:
            raise HTTPException(401, 'Authenticated user required')
        authority = getattr(runtime, 'workspace_authority', None)
        if authority is not None:
            selected = authority.current(current_trusted_user())
            return selected or {'workspaceRoot': '', 'scope': 'unselected', 'selected': False}
        client = getattr(runtime, 'local_runtime_client', None)
        authorization = getattr(runtime, 'local_runtime_authorization', None)
        if client is None or authorization is None:
            raise HTTPException(503, 'Local workspace is not configured')
        root = await client.workspace_root(authorization)
        return {'workspaceRoot': root, 'workspaceId': authorization.workspace_id,
                'grantId': authorization.grant_id, 'scope': 'startup-workspace',
                'capabilities': ['fs.list', 'fs.read', 'fs.write', 'fs.patch']}

    @router.get('/local-workspace')
    @router.get('/agentos/v2/workspaces/current')
    async def get_workspace():
        return await binding()

    @router.post('/local-workspace/select')
    @router.post('/agentos/v2/workspaces/select')
    async def select_workspace(request: WorkspaceSelection):
        authority = getattr(runtime, 'workspace_authority', None)
        if authority is not None:
            try:
                return authority.select(current_trusted_user(), request.path)
            except (PermissionError, OSError, ValueError) as exc:
                raise HTTPException(403, str(exc)) from exc
        selected = await binding()
        try:
            matches = Path(request.path).resolve(strict=True) == Path(selected['workspaceRoot']).resolve(strict=True)
        except (OSError, ValueError):
            matches = False
        if not matches:
            raise HTTPException(403, 'Directory is outside the startup-issued Workspace Grant; relaunch with -Workspace')
        return {**selected, 'selected': True}

    @router.get('/local-workspace/authorizations')
    @router.get('/agentos/v2/workspaces')
    async def list_authorizations():
        authority = getattr(runtime, 'workspace_authority', None)
        if authority is None:
            raise HTTPException(503, 'Dynamic workspace authority unavailable')
        try:
            return {'workspaces': authority.list(current_trusted_user())}
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc

    @router.post('/local-workspace/{workspace_id}/revoke')
    @router.post('/agentos/v2/workspaces/{workspace_id}/revoke')
    async def revoke_workspace(workspace_id: str):
        authority = getattr(runtime, 'workspace_authority', None)
        if authority is None:
            raise HTTPException(503, 'Dynamic workspace authority unavailable')
        try:
            return authority.revoke(current_trusted_user(), workspace_id)
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc

    def explorer_path(value: str):
        relative_path = normalize_relative_path(value)
        if relative_path is None or len(relative_path) > 4096:
            raise HTTPException(status_code=400, detail='workspace-relative path is invalid')
        return relative_path

    async def current_workspace_file(relative_path, tool_name, arguments):
        """Read the selected workspace through its live grant; the caller never chooses a root."""
        actor = current_trusted_user()
        if actor is None:
            raise HTTPException(401, 'Authenticated user required')
        client = getattr(runtime, 'local_runtime_client', None)
        authority = getattr(runtime, 'workspace_authority', None)
        authorization = getattr(runtime, 'local_runtime_authorization', None)
        if client is None or (authority is None and authorization is None):
            raise HTTPException(503, 'workspace file capability unavailable')
        if authority is not None:
            try:
                authorization = authority.resolve_current(actor)
            except PermissionError as exc:
                raise HTTPException(403, 'workspace access denied') from exc
            except OSError as exc:
                # Only the grant check reaches here: the trusted directory is gone or changed identity.
                raise HTTPException(409, 'Workspace directory is no longer available; select it again') from exc
            if authorization is None:
                raise HTTPException(409, 'Select a directory before browsing workspace files')
        from contracts.capability import CapabilityInvocation
        from contracts.local_runtime import LocalRuntimeExecutionLimits
        capability = {'read_file': 'fs.read', 'list_files': 'fs.list'}[tool_name]
        call_id = f'workspace-human:current:{uuid4().hex}'
        try:
            result = await client.execute(
                CapabilityInvocation(invocationId=call_id, capabilityId=capability,
                                     input=dict(arguments, path=relative_path)),
                resource_id=runtime.local_runtime_resource.profile.runtime_id, authorization=authorization,
                limits=LocalRuntimeExecutionLimits(timeoutSeconds=30, maxStdoutBytes=64000, maxStderrBytes=32000),
                idempotency_key=call_id)
            if result.status != 'completed':
                workspace_failure(result.error.code if result.error else 'LOCAL_RUNTIME_FAILED', tool_name)
            if not isinstance(result.output, dict):
                raise HTTPException(502, 'workspace response is invalid')
            workspace_root = await client.workspace_root(authorization)
        except (HTTPException, WorkspaceBinaryFallbackNeeded):
            raise
        except PermissionError as exc:
            raise HTTPException(403, 'workspace access denied') from exc
        except Exception as exc:
            # Transport or protocol failures (connection refused, timeouts) never become a file answer.
            logger.warning('Selected workspace file read unavailable: %s', type(exc).__name__)
            raise HTTPException(503, 'workspace file capability unavailable') from exc
        return workspace_root, relative_path, result.output

    @router.get('/local-workspace/files')
    @router.get('/agentos/v2/workspaces/current/files')
    async def current_workspace_files(path: str = '.',
                                      max_entries: int = Query(default=1000, alias='maxEntries', ge=1, le=1000)):
        relative_path = explorer_path(path)
        workspace_root, relative_path, result = await current_workspace_file(relative_path, 'list_files', {})
        return {'workspaceRoot': workspace_root, 'path': relative_path,
                'entries': listing_children(relative_path, result.get('entries'), max_entries)}

    @router.get('/local-workspace/file')
    @router.get('/agentos/v2/workspaces/current/file')
    async def current_workspace_file_preview(path: str = Query(min_length=1)):
        relative_path = explorer_path(path)
        return await read_file_preview(lambda arguments: current_workspace_file(relative_path, 'read_file', arguments))

    return router

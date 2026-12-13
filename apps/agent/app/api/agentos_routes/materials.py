"""AgentOS materials endpoints."""

from __future__ import annotations

from typing import Any

from components.attachments import AttachmentError
from contracts.attachments import InputAttachmentStatus
from contracts.content import ContentKind
from fastapi import (
    APIRouter,
    File,
    HTTPException,
    UploadFile,
    status,
)
from runtime import ExecutionRuntime

from app.api.agentos_routes.requests import (
    MaterialCreateRequest,
)
from app.security.internal_auth import current_trusted_user


def register_materials(
    router: APIRouter,
    runtime: ExecutionRuntime,
    *,
    require_manifest_access,
) -> None:
    @router.post("/materials", status_code=status.HTTP_201_CREATED)
    async def create_material(request: MaterialCreateRequest):
        actor = current_trusted_user()
        manifest = runtime.content_manifest_store.create_from_bytes(
            content=request.content.encode("utf-8"),
            kind=ContentKind.MATERIAL,
            owner_type="user",
            owner_id=(actor.user_id if actor is not None else "internal"),
            media_type=request.media_type,
        )
        return manifest.model_dump(by_alias=True, mode="json")

    def attachment_projection(attachment: Any) -> dict[str, Any]:
        projected = attachment.model_dump(
            by_alias=True,
            mode="json",
            exclude={"owner_user_id", "owner_tenant_id", "storage_key"},
        )
        projected["filename"] = attachment.original_filename
        if attachment.status is InputAttachmentStatus.FAILED:
            projected["errorCode"] = "PARSING_FAILED"
        return projected

    @router.post("/attachments", status_code=status.HTTP_201_CREATED)
    async def upload_attachment(file: UploadFile = File(...)):
        service = getattr(runtime, "attachment_service", None)
        if service is None:
            raise HTTPException(status_code=503, detail={"code": "UPLOAD_FAILED", "message": "attachment service is unavailable"})
        actor = current_trusted_user()
        owner_user_id = actor.user_id if actor is not None else "internal"
        try:
            content = await file.read(
                service.limits.max_file_bytes + 1
                if service.limits.max_file_bytes is not None else -1
            )
            attachment = service.upload(
                content=content,
                filename=file.filename or "",
                mime_type=file.content_type,
                owner_user_id=owner_user_id,
                owner_tenant_id=(actor.tenant_id if actor is not None else None),
            )
            return attachment_projection(attachment)
        except AttachmentError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail={"code": exc.code, "message": str(exc)},
            ) from exc
        finally:
            await file.close()

    @router.get("/attachments/{attachment_id}")
    async def get_attachment(attachment_id: str):
        service = getattr(runtime, "attachment_service", None)
        if service is None:
            raise HTTPException(status_code=503, detail={"code": "UPLOAD_FAILED", "message": "attachment service is unavailable"})
        actor = current_trusted_user()
        try:
            attachment = service.get(
                attachment_id,
                owner_user_id=(actor.user_id if actor is not None else "internal"),
            )
            return attachment_projection(attachment)
        except AttachmentError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)}) from exc

    @router.delete("/attachments/{attachment_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_attachment(attachment_id: str):
        service = getattr(runtime, "attachment_service", None)
        if service is None:
            raise HTTPException(status_code=503, detail={"code": "UPLOAD_FAILED", "message": "attachment service is unavailable"})
        actor = current_trusted_user()
        try:
            service.delete(
                attachment_id,
                owner_user_id=(actor.user_id if actor is not None else "internal"),
            )
        except AttachmentError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)}) from exc

    @router.get("/materials/{manifest_id}")
    async def get_material(manifest_id: str):
        manifest = require_manifest_access(manifest_id)
        return manifest.model_dump(by_alias=True, mode="json")

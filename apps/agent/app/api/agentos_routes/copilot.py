"""AgentOS copilot endpoints."""

from __future__ import annotations

import json
import logging

from contracts.workflow import (
    WorkflowStatus,
)
from fastapi import (
    APIRouter,
    HTTPException,
)
from fastapi.responses import StreamingResponse
from runtime import ExecutionRuntime
from runtime.orchestration.planning.planning_interaction import (
    CopilotMessageRequest,
    CopilotPermissionRequest,
    PlannerAnswerRequest,
)
from runtime.orchestration.planning.planning_operations import (
    TaskOperationApplyRequest,
    TaskOperationPreviewRequest,
)
from runtime.orchestration.review.service import ReviewConflictError

from app.security.internal_auth import current_trusted_user

logger = logging.getLogger(__name__)


def register_copilot(
    router: APIRouter,
    runtime: ExecutionRuntime,
    *,
    coordinator,
    interaction,
    load_run,
) -> None:
    @router.get("/runs/{run_id}/copilot")
    async def get_copilot(run_id: str):
        run = load_run(run_id, readonly=True)
        from app.tools.task_approval import TaskApprovalCoordinator
        return {**interaction.view(run_id, run),
                **TaskApprovalCoordinator(runtime, None).policy_projection(run)}

    @router.post("/runs/{run_id}/copilot/permission")
    async def copilot_permission(run_id: str, request: CopilotPermissionRequest):
        source = load_run(run_id, mutable=True)
        from contracts.task_operator_policy import TaskOperatorPolicyConflict

        from app.tools.permissions import get_chat_permission_service
        from app.tools.task_approval import TaskApprovalCoordinator
        try:
            return TaskApprovalCoordinator(runtime, get_chat_permission_service()).update(
                source, request, current_trusted_user())
        except TaskOperatorPolicyConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @router.post("/runs/{run_id}/copilot/messages")
    async def copilot_message(run_id: str, request: CopilotMessageRequest):
        load_run(run_id)
        try:
            return await interaction.message(run_id, request)
        except ReviewConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Invalid conversation request or model response") from exc
        except Exception as exc:
            logger.exception("Copilot model unavailable", extra={"runId": run_id})
            raise HTTPException(status_code=503, detail="任务模型暂时不可用，请稍后重试") from exc

    @router.post("/runs/{run_id}/copilot/messages/stream")
    async def copilot_message_stream(run_id: str, request: CopilotMessageRequest):
        load_run(run_id)

        async def events():
            async for event in interaction.stream_message(run_id, request):
                yield "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"

        return StreamingResponse(events(), media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @router.post("/runs/{run_id}/copilot/answers", status_code=202)
    async def copilot_answer(run_id: str, request: PlannerAnswerRequest):
        load_run(run_id, mutable=True)
        try:
            run = await interaction.answer(run_id, request)
        except ReviewConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if run.status == WorkflowStatus.RETRYING:
            await coordinator.submit(run_id)
        return interaction.view(run_id)

    @router.post("/runs/{run_id}/copilot/actions/preview")
    async def copilot_action_preview(run_id: str, request: TaskOperationPreviewRequest):
        load_run(run_id, mutable=True)
        try:
            return await interaction.preview_operation(run_id, request)
        except (ValueError, KeyError, ReviewConflictError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail="semantic access denied") from exc

    @router.post("/runs/{run_id}/copilot/actions", status_code=202)
    async def copilot_action_apply(run_id: str, request: TaskOperationApplyRequest):
        load_run(run_id, mutable=True)
        try:
            receipt = await interaction.operations.apply(run_id, request)
        except (ValueError, KeyError, ReviewConflictError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail="semantic access denied") from exc
        target_id = receipt["receipt"]["runId"]
        target = load_run(target_id)
        if target.status in {WorkflowStatus.PENDING, WorkflowStatus.RETRYING}:
            await coordinator.submit(target_id)
        return receipt

"""AgentOS review endpoints."""

from __future__ import annotations

import hashlib

from components.mission.state_machine import InvalidStateTransition
from contracts.workflow import (
    ReviewDecision,
    ReviewDecisionType,
    RunRecordState,
)
from fastapi import (
    APIRouter,
    HTTPException,
)
from runtime import ExecutionRuntime
from support.stores.workflow_store import RuntimeRunRecordNotTerminalError

from app.api.agentos_contracts import (
    OperationResponse,
    ReviewResponse,
    project_control_run,
)
from app.api.agentos_routes.projections import (
    _require_access,
)
from app.api.agentos_routes.requests import (
    ReviewApplyRequest,
    RunCancelRequest,
)
from app.security.internal_auth import current_semantic_principal


def register_review(
    router: APIRouter,
    runtime: ExecutionRuntime,
    *,
    coordinator,
    identity_repositories,
    load_run,
    require_run_write_scope,
) -> None:
    @router.post(
        "/runs/{run_id}/reviews",
        response_model=ReviewResponse,
        response_model_by_alias=True,
    )
    async def apply_review(run_id: str, request: ReviewApplyRequest):
        source_run = load_run(run_id, mutable=True)
        try:
            run = await runtime.apply_review(
                ReviewDecision(
                    runId=run_id,
                    stepId=request.step_id,
                    decision=request.decision,
                    reviewer=request.reviewer,
                    comment=request.comment,
                    operationId=request.operation_id,
                    expectedRunUpdatedAt=request.expected_run_updated_at,
                    expectedStepStatus=request.expected_step_status,
                )
            )
            if request.decision is ReviewDecisionType.RERUN:
                operation_key = hashlib.sha256(
                    f"review-rerun:{run_id}:{request.operation_id}".encode()
                ).hexdigest()
                operation_fingerprint = hashlib.sha256(
                    f"{run_id}:{request.step_id}:{request.operation_id}".encode()
                ).hexdigest()
                _, run = runtime.prepare_run(
                    source_run.mission_id,
                    semantic_principal=current_semantic_principal(),
                    workflow_id=source_run.workflow_id,
                    review_mode=source_run.review_mode,
                    idempotency_key=operation_key,
                    idempotency_fingerprint=operation_fingerprint,
                    enabled_plugin_ids=source_run.enabled_plugin_ids,
                    defer_acg_planning=True,
                    input_override=dict(source_run.input),
                    parent_run_id=source_run.run_id,
                    rerun_reason="review_rerun",
                )
                await coordinator.submit(run.run_id)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail="semantic access denied") from exc
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=409, detail="review conflict") from exc
        return project_control_run(
            run,
            ReviewResponse,
            operationId=request.operation_id,
            decision=request.decision.value,
        )

    @router.post(
        "/runs/{run_id}/cancel",
        response_model=OperationResponse,
        response_model_by_alias=True,
    )
    async def cancel_run(run_id: str, request: RunCancelRequest | None = None):
        """协作式终止一个活跃运行；幂等，且对不可取消的终态返回固定冲突提示。"""
        source = load_run(run_id, mutable=True)
        if source.status.value not in {'pending', 'planning', 'running', 'retrying', 'waiting_review'}:
            raise HTTPException(409, 'run cannot be cancelled')
        try:
            run = (runtime.cancel(run_id, expected_runtime_revision=request.expected_runtime_revision)
                if request is not None and request.expected_runtime_revision is not None else runtime.cancel(run_id))
            await coordinator.cancel(run_id)
        except (InvalidStateTransition, ValueError) as exc:
            raise HTTPException(status_code=409, detail="run cannot be cancelled") from exc
        return project_control_run(run, OperationResponse, operation="cancel")

    @router.delete("/runs/{run_id}")
    async def delete_run(run_id: str):
        """软删除一个终态 Run：runtime 记录状态置 deleted，Identity 行并入同标记。

        两侧列表查询随即过滤，直达读取按 404 收敛；重复删除幂等返回当前状态。
        这里不走 ``load_run``——它对已删 Run 抛 404，会挡住幂等重放。
        """
        try:
            existing = getattr(runtime, "get_status_cached", runtime.get_status)(run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="run not found") from exc
        _require_access(existing)
        require_run_write_scope(existing)
        try:
            updated = runtime.workflow_store.set_run_record_state(run_id, RunRecordState.DELETED)
        except RuntimeRunRecordNotTerminalError as exc:
            raise HTTPException(status_code=409, detail="run is not terminal") from exc
        except ValueError as exc:
            if str(exc) == "deleted run record state is immutable":
                # DELETE 在 API 边界幂等：identity 行可能仍持旧标记，重复删除
                # 应收敛到当前状态而不是抛出误导性冲突。
                updated = existing
            else:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
        if identity_repositories is not None and identity_repositories.runs.get(run_id) is not None:
            identity_repositories.runs.mark_deleted(run_id)
        return {
            "runId": updated.run_id,
            "missionId": updated.mission_id,
            "recordState": updated.record_state.value,
            "deletedAt": updated.deleted_at.isoformat() if updated.deleted_at else None,
        }

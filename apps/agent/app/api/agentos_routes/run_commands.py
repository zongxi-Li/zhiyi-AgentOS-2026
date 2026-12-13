"""AgentOS run creation and retry endpoints."""

from __future__ import annotations

import logging
from sqlite3 import Error as SQLiteError

from contracts.workflow import (
    RunRecordState,
)
from fastapi import (
    APIRouter,
    HTTPException,
    status,
)
from runtime import ExecutionRuntime

from app.api.agentos_contracts import (
    RunResponse,
    project_control_run,
)
from app.api.agentos_routes.projections import (
    _idempotency,
    _require_access,
    _single_step_retry_idempotency,
)
from app.api.agentos_routes.requests import (
    MissionRunCreateRequest,
    SingleStepRetryRequest,
)
from app.execution.run_capabilities import assert_mutable_run
from app.security.internal_auth import current_semantic_principal

logger = logging.getLogger(__name__)


def register_run_commands(
    router: APIRouter,
    runtime: ExecutionRuntime,
    *,
    coordinator,
    interaction,
    load_run,
    prepare_execution_input,
    require_mission_access,
) -> None:
    @router.post(
        "/missions/{mission_id}/runs",
        status_code=status.HTTP_202_ACCEPTED,
        response_model=RunResponse,
        response_model_by_alias=True,
    )
    async def create_mission_run(mission_id: str, request: MissionRunCreateRequest):
        """Create a new Run under an existing Mission using the submitted configuration snapshot."""

        require_mission_access(mission_id)
        source_run = load_run(request.source_run_id, write=True)
        if source_run.mission_id != mission_id:
            raise HTTPException(status_code=409, detail="source run belongs to another mission")
        if source_run.status.value not in {"completed", "failed", "cancelled", "superseded"}:
            raise HTTPException(status_code=409, detail="source run must be terminal before rerun")
        key, fingerprint = _idempotency(request)
        if key:
            existing = runtime.workflow_store.find_run_by_idempotency_key(key)
            if existing is not None:
                _require_access(existing)
                if existing.mission_id != mission_id or existing.idempotency_fingerprint != fingerprint:
                    raise HTTPException(status_code=409, detail="clientRequestId conflict")
                if existing.record_state is RunRecordState.DELETED:
                    raise HTTPException(status_code=404, detail="run not found")
                try:
                    await coordinator.submit(existing.run_id)
                except Exception as exc:
                    raise HTTPException(status_code=503, detail="run submission interrupted; retry the same clientRequestId and body") from exc
                return project_control_run(existing)
        try:
            assert_mutable_run(source_run)
            run_input = prepare_execution_input(
                request.input, request.material_refs, request.attachment_ids
            )
            _, run = runtime.prepare_run(
                mission_id,
                semantic_principal=current_semantic_principal(),
                workflow_id=request.workflow_id or source_run.workflow_id,
                review_mode=request.review_mode,
                idempotency_key=key,
                idempotency_fingerprint=fingerprint,
                enabled_plugin_ids=request.enabled_plugin_ids,
                defer_acg_planning=True,
                input_override=run_input,
                parent_run_id=source_run.run_id,
                rerun_reason=request.rerun_reason,
            )
            await coordinator.submit(run.run_id)
            return project_control_run(runtime.get_status(run.run_id))
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail="semantic access denied") from exc
        except (KeyError, ValueError) as exc:
            logger.exception(
                "agentos_run_create_failed",
                extra={"missionId": mission_id, "sourceRunId": request.source_run_id},
            )
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except (RuntimeError, SQLiteError) as exc:
            raise HTTPException(status_code=503, detail="run preparation or submission interrupted; retry the same clientRequestId and body") from exc

    @router.post(
        "/runs/{run_id}/steps/{step_id}/retry",
        status_code=status.HTTP_202_ACCEPTED,
        response_model=RunResponse,
        response_model_by_alias=True,
    )
    async def retry_failed_step(run_id: str, step_id: str, request: SingleStepRetryRequest):
        """Reuse committed outputs and continue from the selected failed step."""

        source_run = load_run(run_id, write=True)
        key, fingerprint = _single_step_retry_idempotency(run_id, step_id, request)
        existing = (
            runtime.workflow_store.find_run_by_idempotency_key(key)
            if request.mode == "successor_run"
            else None
        )
        if existing is not None:
            _require_access(existing)
            if existing.idempotency_fingerprint != fingerprint:
                raise HTTPException(status_code=409, detail="clientRequestId conflict")
            if existing.record_state is RunRecordState.DELETED:
                raise HTTPException(status_code=404, detail="run not found")
            try:
                await coordinator.submit(existing.run_id)
            except Exception as exc:
                raise HTTPException(status_code=503, detail="run submission interrupted; retry the same clientRequestId and body") from exc
            return project_control_run(existing)
        try:
            assert_mutable_run(source_run)
            retry = (interaction.operations.prepare_current_run_recovery if request.mode == "current_run"
                     else runtime.prepare_single_step_retry)
            retry_run = retry(
                source_run.run_id,
                step_id=step_id,
                reason=request.reason,
                expected_runtime_revision=request.expected_runtime_revision,
                idempotency_key=key,
                idempotency_fingerprint=fingerprint,
            )
            await coordinator.submit(retry_run.run_id)
            return project_control_run(runtime.get_status(retry_run.run_id))
        except (KeyError, ValueError) as exc:
            logger.warning(
                "agentos_single_step_retry_rejected",
                extra={"sourceRunId": run_id, "stepId": step_id, "errorType": type(exc).__name__},
            )
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail="semantic access denied") from exc
        except (RuntimeError, SQLiteError) as exc:
            raise HTTPException(status_code=503, detail="step retry preparation or submission interrupted; retry the same clientRequestId and body") from exc

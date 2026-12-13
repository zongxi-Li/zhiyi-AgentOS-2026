"""AgentOS semantics endpoints."""

from __future__ import annotations

import logging
import sqlite3
from sqlite3 import Error as SQLiteError

from components.attachments import AttachmentError
from components.mission.mission_revision import (
    MissionRevisionConflict,
    MissionRevisionDecision,
    revision_observation,
    revision_successor_key,
)
from components.mission.semantic_resolver import MissionSemanticResolver
from components.planner import ACGPlanningError, TaskDecompositionError
from contracts.mission_semantic import (
    MissionSemanticEditRequest,
    MissionSemanticRequest,
)
from contracts.workflow import (
    MissionRecordState,
    RunRecordState,
)
from fastapi import (
    APIRouter,
    HTTPException,
    status,
)
from runtime import ExecutionRuntime

from app.api.agentos_contracts import (
    MissionResponse,
    project_control_run,
)
from app.api.agentos_routes.projections import (
    _idempotency,
    _require_access,
)
from app.api.agentos_routes.requests import (
    MissionCreateRequest,
)
from app.security.internal_auth import current_semantic_principal, current_trusted_user

logger = logging.getLogger(__name__)


def register_semantics(
    router: APIRouter,
    runtime: ExecutionRuntime,
    *,
    coordinator,
    load_run,
    prepare_execution_input,
) -> None:
    def require_semantic_service():
        service = getattr(runtime, "mission_semantic_service", None)
        if service is None:
            raise HTTPException(status_code=409, detail="mission semantics are disabled")
        principal = current_semantic_principal()
        if principal is None:
            raise HTTPException(status_code=403, detail="trusted semantic principal is required")
        return service, principal

    def require_visible_semantic_mission(service, principal, mission_id):
        # Authorization precedes existence checks; soft deletion hides public
        # commands and receipts while internal semantic history is retained.
        try:
            service.require_read_access(principal, mission_id)
            mission = runtime.workflow_store.get_mission(mission_id)
            if mission.record_state is MissionRecordState.DELETED:
                raise HTTPException(status_code=404, detail="mission not found")
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail="semantic access denied") from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="mission not found") from exc

    def revision_context(mission_id, run_id):
        service, principal = require_semantic_service()
        require_visible_semantic_mission(service, principal, mission_id)
        run = load_run(run_id)
        if run.mission_id != mission_id:
            raise HTTPException(status_code=409, detail="MISSION_SCOPE_CONFLICT")
        if run.record_state.value != "active":
            raise HTTPException(status_code=404, detail="run not found")
        return service, principal, run

    @router.get("/missions/{mission_id}/runs/{run_id}/revision")
    async def get_run_revision(mission_id: str, run_id: str):
        service, principal, run = revision_context(mission_id, run_id)
        try:
            observation = revision_observation(run, service.get_effective_snapshot(principal, mission_id),
                service.list_run_revision_decisions(principal, mission_id, run_id))
            for decision in reversed(service.list_run_revision_decisions(principal, mission_id, run_id)):
                successor = runtime.workflow_store.find_run_by_idempotency_key(revision_successor_key(decision)[0])
                if successor:
                    observation.update(decisionStatus="SUCCESSOR_CREATED", successorRunId=successor.run_id)
                    break
            return observation
        except (RuntimeError, sqlite3.Error) as exc:
            raise HTTPException(status_code=503, detail="revision decision schema requires explicit upgrade") from exc

    @router.post("/missions/{mission_id}/runs/{run_id}/revision")
    async def decide_run_revision(mission_id: str, run_id: str, request: MissionRevisionDecision):
        service, principal, _ = revision_context(mission_id, run_id)
        load_run(run_id, mutable=True)
        try:
            result = service.decide_run_revision(principal, mission_id, run_id, request)
            return result.model_dump(by_alias=True, mode="json")
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail="semantic access denied") from exc
        except MissionRevisionConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (RuntimeError, sqlite3.Error) as exc:
            raise HTTPException(status_code=503, detail="revision decision storage unavailable; retry same operation") from exc

    @router.post("/missions/{mission_id}/runs/{run_id}/revision/{operation_id}/apply", status_code=202)
    async def apply_run_revision(mission_id: str, run_id: str, operation_id: str):
        service, principal, source = revision_context(mission_id, run_id)
        try:
            service.require_write_access(principal, mission_id)
            receipt = next((r for r in service.list_run_revision_decisions(principal, mission_id, run_id)
                            if r.operation_id == operation_id), None)
            if receipt is None:
                raise HTTPException(status_code=404, detail="decision not found")
            if receipt.actor_id != principal.actor_id or receipt.tenant_id != principal.tenant_id:
                raise HTTPException(status_code=403, detail="decision principal mismatch")
            if receipt.decision != "REQUEST_REPLAN":
                raise HTTPException(status_code=409, detail="decision does not request replanning")
            # Stable namespace is independent of URL encoding and process lifetime.
            key, fingerprint = revision_successor_key(receipt)
            existing = runtime.workflow_store.find_run_by_idempotency_key(key)
            if existing is not None:
                if existing.record_state.value != "active":
                    raise HTTPException(status_code=409, detail="successor was deleted")
                await coordinator.submit(existing.run_id)
                return {"status": "SUCCESSOR_CREATED", "runId": existing.run_id}
            if source.status.value != "cancelled":
                raise HTTPException(status_code=409, detail="SOURCE_NOT_CANCELLED; explicitly cancel the source Run first")
            if coordinator.is_active(run_id):
                return {"status": "WAITING_CANCELLATION", "runId": run_id}
            choices = service.list_run_revision_decisions(principal, mission_id, run_id)
            if choices[-1].operation_id != operation_id:
                raise HTTPException(status_code=409, detail="DECISION_SUPERSEDED")
            # Original execution configuration, no inherited TaskPlan/ACG package.
            run_input = {k: v for k, v in source.input.items()
                         if k not in {"acgBlueprint", "taskPlan", "taskBindings"}}
            _, successor = runtime.prepare_run(mission_id, semantic_principal=principal,
                workflow_id=source.workflow_id, review_mode=source.review_mode,
                idempotency_key=key, idempotency_fingerprint=fingerprint,
                defer_acg_planning=True, input_override=run_input, parent_run_id=run_id,
                execution_scope_override=source.execution_scope,
                rerun_reason="mission_revision", mission_revision_decision=receipt.model_dump(by_alias=True, mode="json"))
            await coordinator.submit(successor.run_id)
            return {"status": "SUCCESSOR_CREATED", "runId": successor.run_id}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail="semantic access denied") from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (RuntimeError, sqlite3.Error) as exc:
            raise HTTPException(status_code=503, detail="revision application unavailable; retry same operation") from exc

    @router.post("/missions/{mission_id}/semantics")
    async def edit_mission_semantics(mission_id: str, request: MissionSemanticEditRequest):
        service, principal = require_semantic_service()
        require_visible_semantic_mission(service, principal, mission_id)
        try:
            result = service.commit(principal, MissionSemanticRequest(missionId=mission_id, **request.model_dump()))
            if result.status in {"REVISION_CONFLICT", "OPERATION_CONFLICT"}:
                from fastapi.responses import JSONResponse
                return JSONResponse(status_code=409, content=result.model_dump(by_alias=True, mode="json"))
            return result
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail="semantic access denied") from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="mission not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="invalid semantic request") from exc
        except (RuntimeError, SQLiteError) as exc:
            raise HTTPException(status_code=503, detail="semantic commit interrupted; retry the same operationId and body") from exc

    @router.get("/missions/{mission_id}/semantics")
    async def get_mission_semantics(mission_id: str):
        service, principal = require_semantic_service()
        require_visible_semantic_mission(service, principal, mission_id)
        try:
            return MissionSemanticResolver.resolve(service.get_effective_snapshot(principal, mission_id))
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail="semantic access denied") from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="mission not found") from exc
        except (ValueError, RuntimeError, SQLiteError) as exc:
            raise HTTPException(status_code=503, detail="mission semantic source unavailable") from exc

    @router.get("/missions/{mission_id}/semantics/commits")
    async def list_mission_semantic_commits(mission_id: str):
        service, principal = require_semantic_service()
        require_visible_semantic_mission(service, principal, mission_id)
        try:
            return {"items": service.list_commits(principal, mission_id)}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail="semantic access denied") from exc

    @router.get("/missions/{mission_id}/semantics/receipts/{operation_id}")
    async def get_mission_semantic_receipt(mission_id: str, operation_id: str):
        service, principal = require_semantic_service()
        require_visible_semantic_mission(service, principal, mission_id)
        try:
            receipt = service.get_receipt(principal, mission_id, operation_id)
            if receipt is None:
                raise HTTPException(status_code=404, detail="semantic receipt not found")
            return receipt
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail="semantic access denied") from exc

    @router.post("/mission-launches/reconcile")
    async def reconcile_mission_launch(request: MissionCreateRequest):
        """Read caller-scoped creation anchors, including Mission-without-Run.

        The original wire body is hashed by the same server authority as POST
        missions. No client fingerprint, request contents or other owner's IDs
        are returned. This endpoint never submits or repairs an execution.
        """
        actor = current_trusted_user()
        if actor is None:
            raise HTTPException(status_code=401, detail="trusted user context required")
        if not request.client_request_id or not request.client_request_id.strip():
            raise HTTPException(status_code=422, detail="clientRequestId is required")
        key, fingerprint = _idempotency(request)
        task = runtime.workflow_store.find_mission_by_creation_key(key)
        run = runtime.workflow_store.find_run_by_idempotency_key(key)
        # Missing ownership is not an implicit grant for this new lookup API.
        for record in (task, run):
            if record is not None and (
                str(record.input.get("authenticatedUserId") or "") != actor.user_id
                or str(record.input.get("authenticatedTenantId") or "") != (actor.tenant_id or "")
            ):
                return {"status": "NOT_FOUND"}
        if task is None:
            return {"status": "REQUIRES_REVIEW" if run is not None else "NOT_FOUND"}
        if task.creation_fingerprint != fingerprint or (run is not None and run.idempotency_fingerprint != fingerprint):
            return {"status": "CONFLICT", "missionId": task.mission_id}
        if task.record_state is not MissionRecordState.ACTIVE or (run is not None and (
            run.mission_id != task.mission_id or run.record_state is RunRecordState.DELETED
        )):
            return {"status": "REQUIRES_REVIEW", "missionId": task.mission_id}
        if run is None:
            if request.semantics is not None and getattr(runtime, "mission_semantic_service", None) is not None:
                receipt = runtime.workflow_store.get_semantic_receipt(task.mission_id, "create:" + key)
                if receipt is not None and receipt.result.status not in {"COMMITTED", "NO_OP"}:
                    return {"status": "REQUIRES_REVIEW", "missionId": task.mission_id}
            return {"status": "CREATING", "missionId": task.mission_id}
        return {"status": "CREATED", "missionId": task.mission_id, "runId": run.run_id,
                "run": project_control_run(run)}

    @router.post(
        "/missions",
        status_code=status.HTTP_202_ACCEPTED,
        response_model=MissionResponse,
        response_model_by_alias=True,
    )
    async def create_mission(request: MissionCreateRequest):
        service = getattr(runtime, "mission_semantic_service", None)
        if service is not None:
            require_semantic_service()
        if service is not None and not runtime.allow_legacy_mission_intent and request.semantics is None:
            raise HTTPException(status_code=422, detail="explicit semantics are required")
        if request.semantics is not None and (not request.client_request_id or not request.client_request_id.strip()):
            raise HTTPException(status_code=422, detail="clientRequestId is required for semantic creation")
        key, fingerprint = _idempotency(request)
        if key:
            existing = runtime.workflow_store.find_run_by_idempotency_key(key)
            if existing is not None:
                _require_access(existing)
                if existing.record_state is RunRecordState.DELETED:
                    raise HTTPException(status_code=404, detail="run not found")
                if existing.idempotency_fingerprint != fingerprint:
                    raise HTTPException(status_code=409, detail="clientRequestId conflict",
                                        headers={"X-Mission-Launch-Conflict": "CLIENT_REQUEST_ID_CONFLICT"})
                if service is not None:
                    require_visible_semantic_mission(service, current_semantic_principal(), existing.mission_id)
                try:
                    await coordinator.submit(existing.run_id)
                except Exception as exc:
                    raise HTTPException(status_code=503, detail="run submission interrupted; retry the same clientRequestId and body") from exc
                return project_control_run(existing, MissionResponse)
        try:
            mission_input = prepare_execution_input(
                request.input, request.material_refs, request.attachment_ids
            )
            # Stable creation key plus insert-only persistence is the durable recovery
            # anchor. Identity projection and semantic receipt are replayed below.
            task = runtime.create_mission(
                title=request.title,
                domain=request.domain,
                intent=request.intent,
                input=mission_input,
                security_level=request.security_level,
                priority=request.priority,
                workflow_id=request.workflow_id,
                enabled_plugin_ids=request.enabled_plugin_ids,
                defer_identity_projection=True,
                **({"creation_key": key, "creation_fingerprint": fingerprint} if key else {}),
            )
            if service is not None and request.semantics is not None:
                result = service.commit(current_semantic_principal(), MissionSemanticRequest(
                    missionId=task.mission_id, operationId="create:" + key,
                    expectedMissionRevision=0, **request.semantics.model_dump()))
                if result.status not in {"COMMITTED", "NO_OP"}:
                    raise HTTPException(status_code=409, detail=result.model_dump(by_alias=True, mode="json"),
                                        headers={"X-Mission-Launch-Conflict": "MISSION_SEMANTIC_CONFLICT"})
            _, run = runtime.prepare_run(
                task.mission_id,
                semantic_principal=current_semantic_principal(),
                workflow_id=request.workflow_id,
                review_mode=request.review_mode,
                idempotency_key=key,
                idempotency_fingerprint=fingerprint,
                enabled_plugin_ids=request.enabled_plugin_ids,
                defer_acg_planning=True,
            )
            await coordinator.submit(run.run_id)
            return project_control_run(runtime.get_status(run.run_id), MissionResponse)
        except AttachmentError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail={"code": exc.code, "message": str(exc)},
                headers={"X-Mission-Launch-Conflict": exc.code} if exc.status_code == 409 else None,
            ) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail="semantic access denied") from exc
        except (KeyError, ValueError) as exc:
            if str(exc) == "mission creation request conflict":
                raise HTTPException(status_code=409, detail="clientRequestId conflict",
                                    headers={"X-Mission-Launch-Conflict": "CLIENT_REQUEST_ID_CONFLICT"}) from exc
            logger.exception(
                "mission_start_rejected",
                extra={"errorType": type(exc).__name__},
            )
            if isinstance(exc, TaskDecompositionError):
                detail = "ACG task planning validation failed after one repair (TASK_PLAN_VALIDATION_FAILED)"
            elif isinstance(exc, ACGPlanningError):
                detail = "ACG planning failed (ACG_PLANNING_FAILED)"
            else:
                detail = "invalid workflow request"
            raise HTTPException(status_code=422, detail=detail) from exc
        except HTTPException:
            raise
        except Exception as exc:
            logger.exception("mission_creation_interrupted")
            raise HTTPException(status_code=503, detail="mission creation interrupted; retry the same clientRequestId and body") from exc

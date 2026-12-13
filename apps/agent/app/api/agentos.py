"""Reference-first HTTP projection of the single ``ExecutionRuntime``."""

from __future__ import annotations

import json
from sqlite3 import Error as SQLiteError
from typing import Any

from components.attachments import AttachmentError
from contracts.attachments import InputAttachmentStatus
from contracts.content import ContentKind
from contracts.runtime_events import RuntimeEvent
from contracts.workflow import (
    MissionRecordState,
    RunRecordState,
    RuntimeRunRecord,
    WorkflowStatus,
)
from domain.models import MissionStatus
from domain.repository import EntityNotFoundError
from fastapi import (
    APIRouter,
    HTTPException,
    Query,
)
from fastapi.responses import StreamingResponse
from runtime import ExecutionRuntime, IdentityQueryService
from runtime.events.live_events import RuntimeEventOverflow, runtime_event_broker
from runtime.orchestration.planning.planning_interaction import (
    RuntimePlanningInteraction,
)
from support.stores.workflow_store import RuntimeRunRecordNotTerminalError

from app.api.agentos_c2 import create_c2_router
from app.api.agentos_routes.agents import register_agents
from app.api.agentos_routes.artifacts import (
    register_artifact_downloads,
    register_artifacts,
)
from app.api.agentos_routes.copilot import register_copilot
from app.api.agentos_routes.evolution import register_evolution
from app.api.agentos_routes.materials import register_materials
from app.api.agentos_routes.observations import register_observations
from app.api.agentos_routes.projections import (
    _actor_input,
    _identity_run_deleted,
    _model_call_projection as _model_call_projection,
    _require_access,
    project_graph,
    project_run,
)
from app.api.agentos_routes.requests import (
    EvolutionApprovalRequest,
    EvolutionRollbackRequest,
    MaterialCreateRequest,
    MissionCreateRequest,
    MissionRunCreateRequest,
    ReviewApplyRequest,
    SingleStepRetryRequest as SingleStepRetryRequest,
)
from app.api.agentos_routes.resources import register_resources
from app.api.agentos_routes.review import register_review
from app.api.agentos_routes.run_commands import register_run_commands
from app.api.agentos_routes.runs import register_runs
from app.api.agentos_routes.semantics import register_semantics
from app.api.agentos_routes.workspace import register_workspace
from app.api.mission_workspace_files import register_workspace_files
from app.execution.coordinator import RunExecutionCoordinator
from app.execution.run_capabilities import assert_mutable_run
from app.security.internal_auth import current_semantic_principal, current_trusted_user


def create_router(
    runtime: ExecutionRuntime,
    coordinator: RunExecutionCoordinator,
) -> APIRouter:
    router = APIRouter(prefix="/agentos/v2")
    router.include_router(create_c2_router(runtime, coordinator))
    interaction = RuntimePlanningInteraction(runtime)
    identity_adapter = getattr(runtime, "identity_lifecycle", None)
    identity_repositories = getattr(identity_adapter, "repositories", None)
    identity_queries = (
        IdentityQueryService(
            identity_repositories,
            getattr(runtime, "content_manifest_store", None),
        )
        if identity_repositories is not None
        else None
    )

    def require_identity_queries() -> IdentityQueryService:
        if identity_queries is None:
            raise HTTPException(status_code=503, detail="identity query source unavailable")
        return identity_queries

    def require_mission_owner_access(mission_id: str):
        require_identity_queries()
        mission = identity_repositories.missions.get(mission_id)
        if mission is None:
            raise HTTPException(status_code=404, detail="mission not found")
        actor = current_trusted_user()
        tenant = str(mission.metadata.get("tenantId") or "")
        if actor is not None and (
            mission.user_id != actor.user_id
            or (tenant and tenant != actor.tenant_id)
        ):
            raise HTTPException(status_code=404, detail="mission not found")
        return mission

    def require_mission_access(mission_id: str):
        query = require_identity_queries()
        require_mission_owner_access(mission_id)
        try:
            detail = query.get_mission(mission_id)
        except EntityNotFoundError as exc:
            raise HTTPException(status_code=404, detail="mission not found") from exc
        return detail

    def require_run_access(run_id: str):
        query = require_identity_queries()
        run = identity_repositories.runs.get(run_id)
        if run is None or _identity_run_deleted(run):
            raise HTTPException(status_code=404, detail="run not found")
        require_mission_owner_access(run.mission_id)
        return query, run

    def require_run_write_scope(run):
        # Reuse current Mission write authority, not the last UI offer.
        mission = runtime.workflow_store.get_mission(run.mission_id)
        if mission.record_state != MissionRecordState.ACTIVE:
            raise HTTPException(409, 'Mission is not active')
        semantic = getattr(runtime, 'mission_semantic_service', None)
        if semantic:
            principal = current_semantic_principal()
            if principal is None:
                raise HTTPException(403, 'trusted principal required')
            try:
                semantic.require_write_access(principal, run.mission_id)
            except PermissionError as exc:
                raise HTTPException(403, 'semantic access denied') from exc

    def load_run(run_id: str, *, readonly: bool = False, mutable: bool = False, write: bool = False) -> RuntimeRunRecord:
        try:
            read = runtime.workflow_store.get_run if mutable else (
                getattr(runtime, "get_status_cached", runtime.get_status) if readonly else runtime.get_status)
            run = read(run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="run not found") from exc
        _require_access(run)
        if run.record_state is RunRecordState.DELETED:
            raise HTTPException(status_code=404, detail="run not found")
        if mutable or write:
            require_run_write_scope(run)
        if mutable:
            try:
                assert_mutable_run(run)
            except ValueError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
        return run

    def require_current_mission_read(mission_id: str, *, required: bool = False):
        """Use the formal authority on every read; never cache a grant here."""
        service = getattr(runtime, "mission_semantic_service", None)
        if service is None:
            if required:
                raise HTTPException(status_code=503, detail="mission semantic source unavailable")
            return None  # Existing, non-semantic legacy hosts retain their contract.
        principal = current_semantic_principal()
        if principal is None:
            raise HTTPException(status_code=403, detail="trusted semantic principal is required")
        try:
            snapshot = service.get_effective_snapshot(principal, mission_id)
            mission = runtime.workflow_store.get_mission(mission_id)
            if mission.record_state is MissionRecordState.DELETED:
                raise HTTPException(status_code=404, detail="mission not found")
            return snapshot, mission
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail="semantic access denied") from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="mission not found") from exc
        except (ValueError, RuntimeError, SQLiteError, AttributeError, TypeError) as exc:
            raise HTTPException(status_code=503, detail="mission semantic source unavailable") from exc

    def load_content_run(run_id: str) -> RuntimeRunRecord:
        run = load_run(run_id, readonly=True)
        require_current_mission_read(
            run.mission_id, required="missionIntentBasis" in run.execution_state,
        )
        return run

    def project(run: RuntimeRunRecord) -> dict[str, Any]:
        try:
            title = runtime.workflow_store.get_mission(run.mission_id).title
        except KeyError:
            title = None
        result = project_run(run, title=title)
        if identity_queries is not None:
            identity_run = identity_repositories.runs.get(run.run_id)
            if identity_run is not None:
                result["identity"] = {
                    "source": "agentos-v2",
                    "blueprintId": identity_run.blueprint_id,
                    "graphVersion": identity_run.graph_version,
                    "status": identity_run.status.value,
                }
        return result

    def require_manifest_access(manifest_id: str):
        try:
            manifest = runtime.content_manifest_store.get_manifest(manifest_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="content manifest not found") from exc
        actor = current_trusted_user()
        if manifest.owner_type == "user" and actor is not None and manifest.owner_id != actor.user_id:
            raise HTTPException(status_code=404, detail="content manifest not found")
        if manifest.owner_type == "run":
            run = load_content_run(manifest.owner_id)
            if identity_repositories is not None:
                identity_run = identity_repositories.runs.get(run.run_id)
                if identity_run is not None:
                    from runtime.projections.workspace import artifact_is_public
                    for binding in identity_repositories.run_artifact_bindings.list_for_run(run.run_id):
                        artifact = identity_repositories.artifacts.get(binding.artifact_id)
                        if artifact is not None and artifact.content_ref == manifest_id:
                            if not artifact_is_public(identity_run, artifact):
                                raise HTTPException(status_code=404, detail="content manifest not found")
                            return manifest
            # The content store can seal bytes before the Identity outbox is
            # projected. A formal manual-review Run cannot use that raw-content
            # fallback to publish an unapproved final during the projection gap.
            if (run.review_mode == 'human_in_loop' and run.execution_state.get('planningCommitRequired')
                    and run.status is not WorkflowStatus.COMPLETED):
                raise HTTPException(status_code=404, detail="content manifest not found")
        return manifest

    def project_identity_artifact(detail: Any) -> dict[str, Any]:
        """Join a RunArtifactBinding with its sealed ContentManifest metadata."""
        artifact = detail.artifact
        try:
            manifest = runtime.content_manifest_store.get_manifest(artifact.content_ref)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="artifact content not found") from exc
        if manifest.kind is not ContentKind.ARTIFACT or not manifest.sealed:
            raise HTTPException(status_code=404, detail="artifact content not found")
        if manifest.owner_type != "run" or manifest.owner_id != artifact.origin_run_id:
            raise HTTPException(status_code=404, detail="artifact content not found")
        load_content_run(manifest.owner_id)
        return {
            **manifest.model_dump(by_alias=True, mode="json"),
            **artifact.model_dump(by_alias=True, mode="json"),
            **detail.binding.model_dump(by_alias=True, mode="json"),
            "manifestId": artifact.content_ref,
        }

    def require_resource_operator(owner_scope: str) -> None:
        actor = current_trusted_user()
        if actor is None:
            raise HTTPException(status_code=401, detail="trusted operator context required")
        if actor.role.strip().lower() not in {"admin", "operator", "system"}:
            raise HTTPException(status_code=403, detail="resource registration requires operator role")
        if actor.tenant_id and actor.tenant_id != owner_scope:
            raise HTTPException(status_code=403, detail="resource owner scope does not match operator tenant")

    def prepare_execution_input(
        payload: dict[str, Any],
        material_refs: list[str] | None,
        attachment_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """Resolve actor ownership and sealed materials for a Mission or Run command."""
        if any(key in payload for key in ('workspaceBinding', 'allowedRoot', 'grantId', 'workspaceId', 'resourceId', 'securityProfile')):
            raise HTTPException(status_code=422, detail='Workspace authority cannot be supplied as input')
        if runtime.mission_semantic_service is not None and current_semantic_principal() is None:
            raise HTTPException(status_code=403, detail="trusted semantic principal is required")
        if any(key in payload for key in ("missionIntentBasis", "missionIntentBasisRef", "semanticPrincipal", "inheritParentBasis")):
            raise HTTPException(status_code=422, detail="semantic control fields cannot be supplied as input")
        if runtime.planning_commit_authority is not None and any(key in payload for key in (
            "principal", "executionPermit", "executionPermitId", "graphActivation", "graphId", "graphVersion",
            "executionReceipt", "executionState", "planningCommitRequired", "compiledACGPackage", "handoffId",
        )):
            raise HTTPException(status_code=422, detail="C2 control fields cannot be supplied as input")
        execution_input = _actor_input(payload)
        refs = list(dict.fromkeys([
            *(material_refs or []),
            *(execution_input.get("materialRefs") or []),
        ]))
        requested_attachments = list(dict.fromkeys([
            *(attachment_ids or []),
            *(execution_input.get("attachmentIds") or []),
        ]))
        if requested_attachments:
            attachment_service = getattr(runtime, "attachment_service", None)
            if attachment_service is None:
                raise AttachmentError(
                    "UPLOAD_FAILED", "attachment service is unavailable", status_code=503
                )
            actor = current_trusted_user()
            owner_user_id = actor.user_id if actor is not None else "internal"
            attachments = [
                attachment_service.get(item, owner_user_id=owner_user_id)
                for item in requested_attachments
            ]
            failed = [item for item in attachments if item.status is InputAttachmentStatus.FAILED]
            if failed:
                raise AttachmentError(
                    "PARSING_FAILED", "one or more attachments failed parsing", status_code=422
                )
            not_ready = [
                item.attachment_id for item in attachments
                if item.status is not InputAttachmentStatus.READY or not item.extracted_content_ref
            ]
            if not_ready:
                raise AttachmentError(
                    "ATTACHMENT_NOT_READY", "attachment is not ready", status_code=409
                )
            if attachment_service.limits.max_total_bytes is not None and sum(item.size_bytes for item in attachments) > attachment_service.limits.max_total_bytes:
                raise AttachmentError(
                    "ATTACHMENT_CONTEXT_TOO_LARGE",
                    "total attachment size exceeds the configured Mission limit",
                    status_code=413,
                )
            refs.extend(str(item.extracted_content_ref) for item in attachments)
            execution_input["attachmentIds"] = requested_attachments
            execution_input["inputAttachments"] = [
                {
                    "attachmentId": item.attachment_id,
                    "filename": item.original_filename,
                    "mimeType": item.mime_type,
                    "extension": item.extension,
                    "sizeBytes": item.size_bytes,
                    "sha256": item.sha256,
                    "status": item.status.value,
                    "materialRef": item.extracted_content_ref,
                    "characterCount": item.character_count,
                    "parser": item.parser,
                }
                for item in attachments
            ]
        inline_material = execution_input.pop("materialText", None)
        if isinstance(inline_material, str) and inline_material:
            actor = current_trusted_user()
            inline_manifest = runtime.content_manifest_store.create_from_bytes(
                content=inline_material.encode("utf-8"),
                kind=ContentKind.MATERIAL,
                owner_type="user",
                owner_id=(actor.user_id if actor is not None else "internal"),
                media_type="text/plain",
            )
            refs.append(inline_manifest.manifest_id)
        for manifest_id in refs:
            manifest = require_manifest_access(manifest_id)
            if manifest.kind is not ContentKind.MATERIAL or not manifest.sealed:
                raise ValueError("materialRefs must reference sealed material manifests")
        if refs:
            execution_input["materialRefs"] = list(dict.fromkeys(refs))
            execution_input["sourceMaterials"] = [
                runtime.content_manifest_store.get_manifest(item).model_dump(
                    by_alias=True, mode="json"
                )
                for item in execution_input["materialRefs"]
            ]
        return execution_input

    register_materials(
        router, runtime,
        require_manifest_access=require_manifest_access,
    )

    @router.get("/identity/health")
    async def get_identity_health():
        require_identity_queries()
        projection_stats = identity_repositories.projection_events.stats()
        inbox_stats = identity_repositories.inbox_events.stats()
        startup = getattr(runtime, "identity_reconciliation_report", None)
        startup_failures = list(getattr(startup, "failures", []) or [])
        backlog_count = (
            projection_stats["backlog"]
            + inbox_stats["backlog"]
            + int(getattr(startup, "outbox_backlog", 0) or 0)
        )
        failed_count = (
            projection_stats["failed"]
            + inbox_stats["failed"]
            + int(getattr(startup, "outbox_failed_count", 0) or 0)
        )
        timestamps = [
            value for value in (
                projection_stats["oldestEventAt"],
                inbox_stats["oldestEventAt"],
                getattr(startup, "oldest_event_at", None),
            )
            if value is not None
        ]
        return {
            "status": "healthy" if not backlog_count and not failed_count and not startup_failures else "degraded",
            "source": "agentos-v2",
            "backlogCount": backlog_count,
            "failedCount": failed_count,
            "oldestEventAt": min(timestamps) if timestamps else None,
            "unappliedEventCount": projection_stats["backlog"],
            "inboxBacklog": inbox_stats["backlog"],
            "outboxBacklog": int(getattr(startup, "outbox_backlog", 0) or 0),
            "startupReconciliation": {
                "examinedMissions": int(getattr(startup, "examined_tasks", 0) or 0),
                "examinedRuns": int(getattr(startup, "examined_runs", 0) or 0),
                "repairedMissions": int(getattr(startup, "repaired_tasks", 0) or 0),
                "repairedRuns": int(getattr(startup, "repaired_runs", 0) or 0),
                "replayedEvents": int(getattr(startup, "replayed_events", 0) or 0),
                "failureCount": len(startup_failures),
            },
        }

    register_resources(
        router, runtime,
        load_content_run=load_content_run,
        require_resource_operator=require_resource_operator,
    )

    register_agents(
        router, runtime,
        coordinator=coordinator,
        require_current_mission_read=require_current_mission_read,
        require_resource_operator=require_resource_operator,
    )

    @router.get("/missions")
    def list_missions(
        status_value: str | None = Query(default=None, alias="status"),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=20, alias="pageSize", ge=1, le=100),
    ):
        query = require_identity_queries()
        actor = current_trusted_user()
        try:
            mission_status = MissionStatus(status_value) if status_value else None
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="invalid mission status") from exc

        visible_mission_ids = runtime.workflow_store.list_mission_ids(
            mission_record_state=MissionRecordState.ACTIVE,
        )

        items, total = query.list_mission_items(
            user_id=(actor.user_id if actor else None),
            tenant_id=(actor.tenant_id if actor else None),
            status=mission_status,
            page=page,
            page_size=page_size,
            visible_mission_ids=visible_mission_ids,
            include_run_summaries=False,
        )
        runtime_summaries = runtime.workflow_store.list_mission_run_summaries(
            [item.mission_id for item in items],
            mission_record_state=MissionRecordState.ACTIVE,
            owner_user_id=(actor.user_id if actor else None),
            owner_tenant_id=(actor.tenant_id if actor else None),
        )
        projected_items: list[dict[str, Any]] = []
        for item in items:
            projected = item.model_dump(by_alias=True, mode="json")
            runtime_summary = runtime_summaries.get(item.mission_id)
            if runtime_summary is not None and runtime_summary.latest_run is not None:
                latest = runtime_summary.latest_run
                projected["latestRunId"] = latest.run_id
                projected["latestRunStatus"] = latest.status.value
                projected["runCount"] = runtime_summary.run_count
                projected["updatedAt"] = latest.updated_at.isoformat()
            projected_items.append(projected)
        return {
            "items": projected_items,
            "total": total,
            "page": page,
            "pageSize": page_size,
            "source": "agentos-v2",
        }

    @router.get("/missions/{mission_id}")
    async def get_mission(mission_id: str):
        return require_mission_access(mission_id).model_dump(by_alias=True, mode="json")

    @router.get("/missions/{mission_id}/runs")
    async def get_mission_runs(mission_id: str):
        require_mission_access(mission_id)
        history = require_identity_queries().mission_run_history(mission_id)
        return history.model_dump(by_alias=True, mode="json")

    register_workspace(
        router, runtime,
        identity_repositories=identity_repositories,
        require_current_mission_read=require_current_mission_read,
        require_identity_queries=require_identity_queries,
        require_mission_access=require_mission_access,
        require_mission_owner_access=require_mission_owner_access,
    )

    register_workspace_files(router, runtime, require_mission_access, load_run)

    def change_mission_record_state(mission_id: str, state: MissionRecordState) -> dict[str, Any]:
        require_mission_access(mission_id)
        try:
            task, affected_runs = runtime.workflow_store.set_mission_record_state(mission_id, state)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="mission not found") from exc
        except RuntimeRunRecordNotTerminalError as exc:
            raise HTTPException(status_code=409, detail="mission has active runs") from exc
        except ValueError as exc:
            if (
                state is MissionRecordState.DELETED
                and str(exc) == "deleted mission record state is immutable"
            ):
                # DELETE is idempotent at the API boundary. The identity
                # projection can retain a stale row until its next read, so a
                # repeated delete should converge it instead of surfacing a
                # misleading conflict.
                try:
                    task = runtime.workflow_store.get_mission(mission_id)
                except KeyError as missing:
                    raise HTTPException(status_code=404, detail="mission not found") from missing
                affected_runs = 0
            else:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {
            "missionId": task.mission_id,
            "recordState": task.record_state.value,
            "affectedRunCount": affected_runs,
            "archivedAt": task.archived_at,
            "deletedAt": task.deleted_at,
        }

    @router.post("/missions/{mission_id}/archive")
    async def archive_mission(mission_id: str):
        return change_mission_record_state(mission_id, MissionRecordState.ARCHIVED)

    @router.post("/missions/{mission_id}/restore")
    async def restore_mission(mission_id: str):
        return change_mission_record_state(mission_id, MissionRecordState.ACTIVE)

    @router.delete("/missions/{mission_id}")
    async def delete_mission(mission_id: str):
        return change_mission_record_state(mission_id, MissionRecordState.DELETED)

    @router.get("/runs/{run_id}/execution-tree")
    async def get_execution_tree(run_id: str):
        query, _ = require_run_access(run_id)
        return query.run_execution_tree(run_id).model_dump(
            by_alias=True,
            mode="json",
        )

    @router.get("/runs/{run_id}/attempts")
    async def get_attempt_history(
        run_id: str,
        task_id: str | None = Query(default=None, alias="taskId"),
    ):
        query, _ = require_run_access(run_id)
        return query.attempt_history(run_id, task_id=task_id).model_dump(
            by_alias=True,
            mode="json",
        )

    @router.get("/attempts/{attempt_id}")
    async def get_attempt(attempt_id: str):
        query = require_identity_queries()
        try:
            detail = query.get_attempt(attempt_id)
        except EntityNotFoundError as exc:
            raise HTTPException(status_code=404, detail="attempt not found") from exc
        run = identity_repositories.runs.get(detail.attempt.run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="attempt not found")
        require_mission_access(run.mission_id)
        return detail.model_dump(by_alias=True, mode="json")

    @router.get("/step-executions/{step_execution_id}")
    async def get_step_execution(step_execution_id: str):
        query = require_identity_queries()
        try:
            detail = query.step_execution_detail(step_execution_id)
        except EntityNotFoundError as exc:
            raise HTTPException(status_code=404, detail="step execution not found") from exc
        require_mission_access(detail.origin.mission.mission_id)
        return detail.model_dump(by_alias=True, mode="json")

    @router.get("/step-executions/{step_execution_id}/provenance")
    async def get_step_execution_provenance(step_execution_id: str):
        query = require_identity_queries()
        try:
            detail = query.step_execution_detail(step_execution_id)
            provenance = query.execution_provenance(step_execution_id)
        except EntityNotFoundError as exc:
            raise HTTPException(status_code=404, detail="step execution not found") from exc
        require_mission_access(detail.origin.mission.mission_id)
        return provenance.model_dump(by_alias=True, mode="json")

    register_semantics(
        router, runtime,
        coordinator=coordinator,
        load_run=load_run,
        prepare_execution_input=prepare_execution_input,
    )

    register_runs(
        router, runtime,
        identity_queries=identity_queries,
        identity_repositories=identity_repositories,
        load_content_run=load_content_run,
        load_run=load_run,
        project=project,
        require_current_mission_read=require_current_mission_read,
        require_run_access=require_run_access,
    )

    get_artifact = register_artifacts(
        router, runtime,
        identity_queries=identity_queries,
        identity_repositories=identity_repositories,
        load_content_run=load_content_run,
        load_run=load_run,
        project_identity_artifact=project_identity_artifact,
        require_manifest_access=require_manifest_access,
        require_mission_owner_access=require_mission_owner_access,
        require_run_access=require_run_access,
    )

    register_run_commands(
        router, runtime,
        coordinator=coordinator,
        interaction=interaction,
        load_run=load_run,
        prepare_execution_input=prepare_execution_input,
        require_mission_access=require_mission_access,
    )
    register_artifact_downloads(router, runtime, get_artifact=get_artifact, load_run=load_run)

    @router.get("/runs/{run_id}/events")
    async def stream_runtime_events(run_id: str):
        # Authorize before opening the long-lived broker subscription.  The
        # broker is run-scoped, but it is not an access-control boundary.
        run = load_run(run_id)

        async def body():
            runtime_event_broker.bind_run(run_id, runtime.workflow_store)
            def encode(event):
                payload = json.dumps(event.model_dump(by_alias=True, mode="json"), ensure_ascii=False)
                return f"event: {event.event_type}\ndata: {payload}\n\n"
            terminal_event = {
                "completed": "run.completed",
                "failed": "run.failed",
                "cancelled": "run.cancelled",
                "superseded": "run.superseded",
            }.get(run.status.value)
            if terminal_event:
                baseline = runtime_event_broker.snapshot(run_id)
                if baseline is not None:
                    yield encode(baseline)
                event = RuntimeEvent(
                    eventType=terminal_event, runId=run_id, sequence=baseline.sequence + 1 if baseline else 0,
                    payload={"status": run.status.value},
                )
                yield encode(event)
                return
            try:
                async for event in runtime_event_broker.subscribe(run_id):
                    yield encode(event)
                    if event.event_type == "runtime.display.snapshot":
                        # Register first, then reconcile durable status: completion
                        # between authorization and subscription cannot leave an
                        # observer waiting forever, including after a restart.
                        current = runtime.workflow_store.get_run(run_id)
                        terminal = {"completed", "failed", "cancelled", "superseded"}
                        if current.status.value in terminal:
                            yield encode(RuntimeEvent(eventType=f"run.{current.status.value}",
                                runId=run_id, sequence=event.sequence + 1, payload={"status": current.status.value}))
                            break
                    if event.event_type in {"run.completed", "run.failed", "run.cancelled"}:
                        break
            except RuntimeEventOverflow:
                # A slow observer is disconnected explicitly; the workflow is
                # never cancelled because an SSE consumer fell behind.
                yield (
                    "event: runtime.subscriber.overflow\n"
                    "data: {\"errorCode\":\"RUNTIME_SSE_SLOW_SUBSCRIBER\"}\n\n"
                )
        return StreamingResponse(
            body(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    register_observations(
        router, runtime,
        load_run=load_run,
    )

    register_evolution(
        router, runtime,
        load_run=load_run,
    )

    register_copilot(
        router, runtime,
        coordinator=coordinator,
        interaction=interaction,
        load_run=load_run,
    )

    register_review(
        router, runtime,
        coordinator=coordinator,
        identity_repositories=identity_repositories,
        load_run=load_run,
        require_run_write_scope=require_run_write_scope,
    )

    return router


__all__ = ["EvolutionApprovalRequest", "EvolutionRollbackRequest", "MaterialCreateRequest", "MissionCreateRequest", "MissionRunCreateRequest", "ReviewApplyRequest", "create_router", "project_graph", "project_run"]

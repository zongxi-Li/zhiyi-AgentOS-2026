"""AgentOS workspace endpoints."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from components.mission.semantic_resolver import MissionSemanticResolver
from contracts.workflow import (
    MissionRecordState,
    RunRecordState,
    RuntimeRunRecord,
)
from domain.models import RunStatus
from domain.repository import EntityNotFoundError
from fastapi import (
    APIRouter,
    HTTPException,
    Query,
)
from fastapi.responses import StreamingResponse
from runtime import ExecutionRuntime
from runtime.projections.workspace import (
    MissionWorkspaceProjection,
    WorkspaceDiagnostic,
    WorkspaceEntryKind,
    WorkspaceRunSummary,
)
from runtime.projections.workspace_review import with_workspace_review
from storage.workspace_projection import workspace_changes

from app.api.agentos_routes.projections import (
    _require_access,
)
from app.execution.run_capabilities import project_run_capabilities
from app.security.internal_auth import current_trusted_user


def register_workspace(
    router: APIRouter,
    runtime: ExecutionRuntime,
    *,
    identity_repositories,
    require_current_mission_read,
    require_identity_queries,
    require_mission_access,
    require_mission_owner_access,
) -> None:
    def workspace_revision(mission_id: str) -> int:
        # Sum committed source counters, independently of authorization revision.
        identity_storage = getattr(identity_repositories, "storage", None)
        return sum(getattr(source, "workspace_projection_revision", lambda _: 0)(mission_id)
                   for source in (identity_storage, runtime.workflow_store))

    @router.get("/missions/{mission_id}/workspace/events")
    async def stream_workspace_projection(mission_id: str):
        require_current_mission_read(mission_id)
        require_mission_access(mission_id)

        async def body():
            # Register before the first read, avoiding a subscription race.
            async with workspace_changes.subscribe() as queue:
                previous = -1
                while True:
                    revision = workspace_revision(mission_id)
                    if revision > previous:
                        payload = json.dumps({"eventType": "workspace.projection.updated",
                            "missionId": mission_id, "projectionRevision": revision,
                            "schemaVersion": 1}, separators=(",", ":"))
                        yield f"id: {revision}\nevent: workspace.projection.updated\ndata: {payload}\n\n"
                        previous = revision
                    try:
                        # Immediate local commit wakeups; a cheap watermark check
                        # also catches other workers and keeps proxies alive.
                        await asyncio.wait_for(queue.get(), timeout=15)
                    except asyncio.TimeoutError:
                        yield ": workspace heartbeat\n\n"
        return StreamingResponse(body(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @router.get("/missions/{mission_id}/workspace")
    def get_mission_workspace(
        mission_id: str,
        run_id: str | None = Query(default=None, alias="runId"),
        include_recovery: bool = Query(default=True, alias="includeRecovery"),
    ):
        # Capture BEFORE composing: concurrent writes require another refresh.
        projection_revision = workspace_revision(mission_id)
        semantic_view = None
        semantic_read = require_current_mission_read(mission_id)
        if semantic_read is not None:
            snapshot, semantic_record = semantic_read
            try:
                semantic_view = MissionSemanticResolver.resolve(snapshot)
            except (ValueError, RuntimeError) as exc:
                raise HTTPException(status_code=503, detail="mission semantic source unavailable") from exc
        require_mission_owner_access(mission_id)
        identity_queries = require_identity_queries()
        actor = current_trusted_user()
        runtime_runs_by_id: dict[str, RuntimeRunRecord | None] = {}
        selected_semantic_run = None

        def read_runtime_run(selected_id: str) -> RuntimeRunRecord | None:
            if selected_id not in runtime_runs_by_id:
                try:
                    runtime_runs_by_id[selected_id] = getattr(runtime, "get_status_cached", runtime.get_status)(selected_id)
                except KeyError:
                    runtime_runs_by_id[selected_id] = None
            return runtime_runs_by_id[selected_id]

        if run_id:
            # 显式请求的 Run 若已被软删除，工作区按 404 收敛，避免残留投影
            # 让已删 Run 通过直达链接复活动。
            requested_runtime_run = read_runtime_run(run_id)
            if requested_runtime_run is not None and requested_runtime_run.record_state is RunRecordState.DELETED:
                raise HTTPException(status_code=404, detail="run not found")

        runtime_status_map = {
            "pending": RunStatus.PENDING,
            "planning": RunStatus.PENDING,
            "running": RunStatus.RUNNING,
            "retrying": RunStatus.RUNNING,
            "waiting_review": RunStatus.RUNNING,
            "completed": RunStatus.SUCCEEDED,
            "failed": RunStatus.FAILED,
            "cancelled": RunStatus.CANCELLED,
            "superseded": RunStatus.SUPERSEDED,
        }
        terminal_run_statuses = {
            RunStatus.SUCCEEDED,
            RunStatus.FAILED,
            RunStatus.CANCELLED,
            RunStatus.SUPERSEDED,
        }

        def list_runtime_runs() -> list[Any]:
            """Load every visible Run so Workspace and Project use one Run set."""
            items: list[Any] = []
            page = 1
            page_size = 100
            while True:
                result = runtime.workflow_store.list_run_overviews(
                    mission_id=mission_id,
                    owner_user_id=(actor.user_id if actor else None),
                    owner_tenant_id=(actor.tenant_id if actor else None),
                    page=page,
                    page_size=page_size,
                )
                items.extend(result.items)
                if not result.items or page * result.page_size >= result.total:
                    return items
                page += 1

        def runtime_run_summary(item: Any, *, is_active: bool) -> WorkspaceRunSummary:
            raw_status = getattr(item.status, "value", item.status)
            status = runtime_status_map.get(str(raw_status), RunStatus.PENDING)
            execution_state = getattr(item, "execution_state", {})
            execution_state = execution_state if isinstance(execution_state, dict) else {}
            # Identity already carries lineage for materialized runs. Only
            # deferred runs without an Identity row need their runtime body.
            if not execution_state and identity_repositories.runs.get(item.run_id) is None:
                source = read_runtime_run(item.run_id)
                state = getattr(source, "execution_state", {})
                execution_state = state if isinstance(state, dict) else {}
            completed_at = (
                item.updated_at
                if status in terminal_run_statuses
                else None
            )
            return WorkspaceRunSummary(
                runId=item.run_id,
                status=status,
                parentRunId=getattr(item, "parent_run_id", None) or execution_state.get("parentRunId"),
                sourceRunId=getattr(item, "source_run_id", None) or execution_state.get("sourceRunId"),
                createdAt=item.created_at,
                completedAt=completed_at,
                isActive=is_active,
            )

        if not run_id:
            runtime_runs = runtime.workflow_store.list_run_overviews(
                mission_id=mission_id,
                mission_record_state=MissionRecordState.ACTIVE,
                owner_user_id=(actor.user_id if actor else None),
                owner_tenant_id=(actor.tenant_id if actor else None),
                page=1,
                page_size=1,
            )
            if runtime_runs.items:
                run_id = runtime_runs.items[0].run_id
        try:
            projection = identity_queries.mission_workspace(
                mission_id,
                run_id=run_id,
            )
        except EntityNotFoundError as exc:
            if not run_id:
                raise HTTPException(status_code=404, detail="workspace source not found") from exc
            runtime_run = read_runtime_run(run_id)
            if runtime_run is None:
                raise HTTPException(status_code=404, detail="workspace source not found") from exc
            _require_access(runtime_run)
            if runtime_run.mission_id != mission_id:
                raise HTTPException(status_code=404, detail="workspace source not found") from exc
            mission_detail = require_mission_access(mission_id)

            status_map = {
                "completed": RunStatus.SUCCEEDED,
                "failed": RunStatus.FAILED,
                "cancelled": RunStatus.CANCELLED,
                "superseded": RunStatus.SUPERSEDED,
                "running": RunStatus.RUNNING,
            }
            projected_status = status_map.get(runtime_run.status.value, RunStatus.PENDING)
            error = runtime_run.error if isinstance(runtime_run.error, dict) else {}
            terminal_statuses = {
                RunStatus.SUCCEEDED,
                RunStatus.FAILED,
                RunStatus.CANCELLED,
                RunStatus.SUPERSEDED,
            }

            def run_summary(item: Any, *, is_active: bool) -> WorkspaceRunSummary:
                metadata = item.metadata if isinstance(getattr(item, "metadata", None), dict) else {}
                return WorkspaceRunSummary(
                    runId=item.run_id,
                    status=item.status,
                    parentRunId=metadata.get("parentRunId"),
                    sourceRunId=metadata.get("sourceRunId"),
                    createdAt=item.created_at,
                    completedAt=item.finished_at,
                    isActive=is_active,
                )

            historical_summaries = [
                run_summary(item, is_active=False)
                for item in mission_detail.runs
                if item.run_id != runtime_run.run_id
            ]
            runtime_state = getattr(runtime_run, "execution_state", None)
            runtime_state = runtime_state if isinstance(runtime_state, dict) else {}
            runtime_parent_id = runtime_state.get("parentRunId")
            runtime_source_id = runtime_state.get("sourceRunId")
            runtime_summary = WorkspaceRunSummary(
                runId=runtime_run.run_id,
                status=projected_status,
                parentRunId=runtime_parent_id,
                sourceRunId=runtime_source_id,
                createdAt=runtime_run.created_at,
                completedAt=(runtime_run.updated_at if projected_status in terminal_statuses else None),
                isActive=True,
            )
            projection = MissionWorkspaceProjection(
                mission=mission_detail.mission,
                activeRun=runtime_summary,
                runs=sorted(
                    [*historical_summaries, runtime_summary],
                    key=lambda item: (item.created_at, item.run_id),
                ),
                inputAttachments=[
                    item.model_dump(
                        by_alias=True,
                        mode="json",
                        exclude={"owner_user_id", "owner_tenant_id", "storage_key"},
                    )
                    for item in identity_repositories.input_attachments.list_for_mission(
                        mission_id
                    )
                ],
                diagnostics=[WorkspaceDiagnostic(
                    code="PLANNING_PROJECTION_PENDING",
                    message="Run exists in the execution runtime; its identity graph is not available yet.",
                    severity="warning",
                    details={
                        "runtimeStatus": runtime_run.status.value,
                        "lifecyclePhase": (
                            runtime_run.lifecycle_phase.value
                            if runtime_run.lifecycle_phase is not None
                            else None
                        ),
                        "errorCode": error.get("code"),
                    },
                )],
            )

        # A deferred planning failure is intentionally not materialized into
        # the Identity graph. Keep it in the Workspace Run navigator anyway:
        # every user-triggered Run is a real historical Run, even when it has
        # no Blueprint or TaskPlan to project.
        runtime_runs = list_runtime_runs()
        runtime_summaries = {
            item.run_id: runtime_run_summary(
                item,
                is_active=item.run_id == (
                    projection.active_run.run_id
                    if projection.active_run is not None
                    else run_id
                ),
            )
            for item in runtime_runs
        }
        merged_runs: list[WorkspaceRunSummary] = []
        projected_run_ids: set[str] = set()
        for item in projection.runs:
            runtime_summary = runtime_summaries.get(item.run_id)
            if runtime_summary is None:
                merged_runs.append(item)
            else:
                projected_run_ids.add(item.run_id)
                merged_runs.append(item.model_copy(update={
                    "status": runtime_summary.status,
                    "parent_run_id": runtime_summary.parent_run_id or item.parent_run_id,
                    "source_run_id": runtime_summary.source_run_id or item.source_run_id,
                    "completed_at": runtime_summary.completed_at or item.completed_at,
                }))
        merged_runs.extend(
            item
            for run_id_value, item in runtime_summaries.items()
            if run_id_value not in projected_run_ids
        )
        active_run = projection.active_run
        if active_run is not None:
            runtime_summary = runtime_summaries.get(active_run.run_id)
            if runtime_summary is not None:
                active_run = active_run.model_copy(update={
                    "status": runtime_summary.status,
                    "parent_run_id": runtime_summary.parent_run_id or active_run.parent_run_id,
                    "source_run_id": runtime_summary.source_run_id or active_run.source_run_id,
                    "completed_at": runtime_summary.completed_at or active_run.completed_at,
                })
        projection = projection.model_copy(update={
            "active_run": active_run,
            "runs": sorted(
                merged_runs,
                key=lambda item: (item.created_at, item.run_id),
            ),
        })

        # Identity owns stable task semantics; the execution runtime owns
        # transient/persisted node results. Join only their references here so
        # the workspace can expose a stage result without promoting it to a
        # formal Artifact or embedding the potentially large output body.
        if run_id:
            runtime_run = read_runtime_run(run_id)
            if runtime_run is not None and runtime_run.mission_id == mission_id:
                # The Execution Runtime is the authoritative source for Run
                # lifecycle state. Identity projection can lag after a
                # restart, so do not expose an old ``running`` snapshot to
                # Workspace while the reconciler catches up.
                raw_runtime_status = getattr(runtime_run, "status", None)
                runtime_status_value = getattr(
                    raw_runtime_status,
                    "value",
                    raw_runtime_status,
                )
                runtime_status_map = {
                    "pending": RunStatus.PENDING,
                    "planning": RunStatus.PENDING,
                    "running": RunStatus.RUNNING,
                    "retrying": RunStatus.RUNNING,
                    "waiting_review": RunStatus.RUNNING,
                    "completed": RunStatus.SUCCEEDED,
                    "failed": RunStatus.FAILED,
                    "cancelled": RunStatus.CANCELLED,
                    "superseded": RunStatus.SUPERSEDED,
                }
                projected_runtime_status = runtime_status_map.get(runtime_status_value)
                if projected_runtime_status is not None:
                    runtime_finished_at = (
                        getattr(runtime_run, "updated_at", None)
                        if projected_runtime_status in {
                            RunStatus.SUCCEEDED,
                            RunStatus.FAILED,
                            RunStatus.CANCELLED,
                            RunStatus.SUPERSEDED,
                        }
                        else None
                    )
                    projection = projection.model_copy(update={
                        "active_run": (
                            projection.active_run.model_copy(update={
                                "status": projected_runtime_status,
                                "completed_at": runtime_finished_at or projection.active_run.completed_at,
                            })
                            if projection.active_run is not None
                            and projection.active_run.run_id == runtime_run.run_id
                            else projection.active_run
                        ),
                        "runs": [
                            item.model_copy(update={
                                "status": projected_runtime_status,
                                "completed_at": runtime_finished_at or item.completed_at,
                            })
                            if item.run_id == runtime_run.run_id
                            else item
                            for item in projection.runs
                        ],
                    })
                runtime_state = getattr(runtime_run, "execution_state", None)
                runtime_state = runtime_state if isinstance(runtime_state, dict) else {}
                output_refs = runtime_state.get("outputRefs") or {}
                output_summaries = runtime_state.get("outputSummaries") or {}
                if isinstance(output_refs, dict):
                    projection = projection.model_copy(update={
                        "entries": [
                            entry.model_copy(update={
                                "metadata": {
                                    **entry.metadata,
                                    "outputRef": output_refs.get(entry.acg_node_id),
                                    "outputSummary": output_summaries.get(entry.acg_node_id),
                                },
                            })
                            if entry.kind is WorkspaceEntryKind.TASK and entry.acg_node_id in output_refs
                            else entry
                            for entry in projection.entries
                        ],
                    })
        if semantic_view is not None:
            from contracts.mission_semantic import run_intent_basis
            from runtime.projections.workspace import with_mission_semantics
            selected_id = projection.active_run.run_id if projection.active_run is not None else None
            basis = None
            basis_status = "NO_RUN"
            if selected_id:
                try:
                    selected = runtime.workflow_store.get_run(selected_id)
                except KeyError:
                    basis_status = "RUNTIME_UNAVAILABLE"
                else:
                    _require_access(selected)
                    if selected.mission_id != mission_id or selected.record_state is RunRecordState.DELETED:
                        raise HTTPException(status_code=404, detail="run not found")
                    try:
                        basis = run_intent_basis(selected)
                    except ValueError as exc:
                        raise HTTPException(status_code=503, detail="run semantic basis unavailable") from exc
                    basis_status = "BOUND" if basis is not None else "UNBOUND"
                    selected_semantic_run = selected
            try:
                projection = with_mission_semantics(projection, semantic_view, basis=basis,
                    basis_status=basis_status, legacy_input=semantic_record.input, legacy_title=semantic_record.title)
            except (KeyError, ValueError) as exc:
                raise HTTPException(status_code=503, detail="mission semantic projection unavailable") from exc
        payload = projection.model_dump(
            by_alias=True,
            mode="json",
            exclude_none=True,
        )
        selected = payload.get("activeRun")
        if selected and payload.get("activeGraph"):
            source = read_runtime_run(selected["runId"])
            if source is not None and source.mission_id == mission_id:
                _require_access(source)
                payload["activeGraph"] = with_workspace_review(payload["activeGraph"], source)
        # Runtime facts can lead Identity through its durable outbox. Read each
        # Run independently; selected/isActive and timestamps never grant action.
        capabilities = {}
        selected = payload.get('activeRun')
        for summary in [*payload['runs'], *([selected] if selected else [])]:
            selected_id = summary['runId']
            if selected_id not in capabilities:
                try:
                    source = (selected_semantic_run
                        if selected_semantic_run is not None and selected_semantic_run.run_id == selected_id
                        else runtime.workflow_store.get_run(selected_id))
                except (KeyError, AttributeError):
                    capabilities[selected_id] = None
                else:
                    _require_access(source)
                    capabilities[selected_id] = (project_run_capabilities(runtime, source, include_recovery=include_recovery)
                        if source.mission_id == mission_id else None)
            summary['actionCapabilities'] = capabilities[selected_id]
        payload['projectionRevision'] = projection_revision
        payload['projectionSchemaVersion'] = 1
        return payload

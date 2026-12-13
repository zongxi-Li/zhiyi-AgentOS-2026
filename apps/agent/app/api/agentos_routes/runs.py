"""AgentOS runs endpoints."""

from __future__ import annotations

from datetime import datetime
from sqlite3 import Error as SQLiteError

from contracts.content import ContentKind
from contracts.planning import TaskPlan
from contracts.workflow import (
    MissionRecordState,
    RunRecordState,
    WorkflowStatus,
)
from fastapi import (
    APIRouter,
    HTTPException,
    Query,
)
from runtime import ExecutionRuntime
from runtime.projections.copilot_projection import (
    initial_plan_summary,
    task_plan_summary,
)

from app.api.agentos_c2 import project_initial_control
from app.api.agentos_graph_history import graph_history
from app.api.agentos_routes.projections import (
    _csv_values,
    _current_graph_payload,
    _declared_capability_hint,
    _model_call_projection,
    _require_access,
    _scheduler_usage,
    project_graph,
    project_history_config,
)
from app.api.agentos_routes.requests import (
    ExecutionStorageRequest,
)
from app.execution.run_capabilities import project_run_capabilities
from app.security.internal_auth import current_trusted_user


def register_runs(
    router: APIRouter,
    runtime: ExecutionRuntime,
    *,
    identity_queries,
    identity_repositories,
    load_content_run,
    load_run,
    project,
    require_current_mission_read,
    require_run_access,
) -> None:
    @router.get("/runs")
    async def list_runs(
        status_value: str | None = Query(default=None, alias="status"),
        statuses_value: str | None = Query(default=None, alias="statuses"),
        domain: str | None = None,
        workflow_id: str | None = Query(default=None, alias="workflowId"),
        mission_id: str | None = Query(default=None, alias="missionId"),
        lifecycle_phase: str | None = Query(default=None, alias="lifecyclePhase"),
        source: str | None = None,
        sources_value: str | None = Query(default=None, alias="sources"),
        record_state: MissionRecordState = Query(default=MissionRecordState.ACTIVE, alias="recordState"),
        _summary: bool = Query(default=True, alias="summary"),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=20, alias="pageSize", ge=1, le=100),
    ):
        actor = current_trusted_user()
        common = dict(
            status=status_value,
            statuses=_csv_values(statuses_value),
            domain=domain,
            workflow_id=workflow_id,
            mission_id=mission_id,
            lifecycle_phase=lifecycle_phase,
            source=source,
            sources=_csv_values(sources_value),
            mission_record_state=record_state,
            owner_user_id=(actor.user_id if actor else None),
            owner_tenant_id=(actor.tenant_id if actor else None),
            page=page,
            page_size=page_size,
        )
        if _summary:
            # Payload-free fast path: summary columns + mission title only.
            # Heavy keys keep their project_run shape so list consumers that
            # tolerate missing bodies see empty collections, not new contracts.
            result = runtime.workflow_store.list_run_overviews(**common)
            return {
                "items": [
                    {
                        "runId": item.run_id,
                        "missionId": item.mission_id,
                        "title": item.title,
                        "workflowId": item.workflow_id,
                        "domain": item.domain,
                        "source": item.source,
                        "status": item.status.value,
                        "lifecyclePhase": item.lifecycle_phase,
                        "lifecycleMessage": item.lifecycle_message,
                        "currentStepId": item.current_step_id,
                        "completedStepIds": [],
                        "activeStepIds": [],
                        "skippedStepIds": [],
                        "outputRef": None,
                        "runtimeRevision": item.runtime_revision,
                        "executionState": {},
                        "steps": [],
                        "createdAt": item.created_at,
                        "updatedAt": item.updated_at,
                        "startedAt": item.started_at,
                    }
                    for item in result.items
                ],
                "total": result.total,
                "page": result.page,
                "pageSize": result.page_size,
            }
        result = runtime.workflow_store.list_runs(**common)
        return {
            "items": [project(run) for run in result.items],
            "total": result.total,
            "page": result.page,
            "pageSize": result.page_size,
        }

    @router.get("/runs/{run_id}")
    def get_run(run_id: str):
        # A capability snapshot and its displayed Run must share one authority
        # revision; do not combine a cached status with fresh permission offers.
        try:
            run = runtime.workflow_store.get_run(run_id)
        except KeyError as exc:
            raise HTTPException(404, 'run not found') from exc
        _require_access(run)
        if run.record_state == RunRecordState.DELETED:
            raise HTTPException(404, 'run not found')
        require_current_mission_read(run.mission_id)
        result = project(run)
        if run.execution_state.get("planningCommitRequired"):
            result["formalControl"] = project_initial_control(runtime, run)
        result["initialPlan"] = initial_plan_summary(runtime, run)
        result['actionCapabilities'] = project_run_capabilities(runtime, run, formal_control=result.get('formalControl'))
        return result

    @router.get("/runs/{run_id}/tool-approvals")
    async def formal_tool_approvals(run_id: str):
        load_content_run(run_id)
        from app.tools.permissions import get_chat_permission_service
        service = get_chat_permission_service()
        pending = getattr(runtime, "formal_tool_pending", {})
        return {"items": [item for key,item in pending.items()
                          if item["sessionId"] == run_id and service.pending(key) is not None]}

    @router.post("/runs/{run_id}/tool-approvals/{approval_id}")
    async def resolve_formal_tool_approval(run_id: str, approval_id: str, decision: dict):
        source = load_run(run_id, mutable=True)
        if source.status != WorkflowStatus.RUNNING or not source.execution_state.get('executionPermitId'):
            raise HTTPException(409, 'Run is not awaiting a formal tool decision')
        from app.tools.permissions import (
            ApprovalDecision,
            ApprovalResolutionError,
            get_chat_permission_service,
        )
        pending = getattr(runtime, "formal_tool_pending", {}).get(approval_id)
        if not pending or pending["sessionId"] != run_id:
            raise HTTPException(404,"approval not found")
        if decision.get("decision") not in {"allow_once","deny"}:
            raise HTTPException(400,"one operation decision required")
        try:
            from app.tools.task_approval import user_approval_decision
            result = await get_chat_permission_service().resolve(approval_id,
                decision=ApprovalDecision(decision["decision"]),session_id=run_id,
                invocation_id=pending["invocationId"],capability_id=pending["capabilityId"],
                relative_path=pending["relativePath"],
                decision_metadata=user_approval_decision(current_trusted_user()))
        except ApprovalResolutionError as exc:
            raise HTTPException(exc.status_code,exc.code) from exc
        except (PermissionError, RuntimeError) as exc:
            raise HTTPException(409, "Tool approval execution scope changed") from exc
        runtime.formal_tool_pending.pop(approval_id,None)
        return {"resolved":True}

    @router.get("/runs/{run_id}/history-config")
    async def get_history_config(run_id: str):
        run = load_run(run_id)
        try:
            title = runtime.workflow_store.get_mission(run.mission_id).title
        except KeyError:
            title = None
        return project_history_config(run, title=title)

    @router.get("/runs/{run_id}/resource-usage")
    async def get_run_resource_usage(run_id: str):
        run = load_run(run_id, readonly=True)
        from app.api.model_usage import cache_groups, cache_scopes, cache_summary
        calls = _model_call_projection(run)
        usage = {
            key: sum(int(call["usage"][key]) for call in calls)
            for key in (
                "inputTokens", "outputTokens", "cacheReadTokens", "cacheWriteTokens",
                "reasoningTokens", "totalTokens",
            )
        }
        pressures = [call["contextPressure"] for call in calls if call["contextPressure"] is not None]
        observed_capability = next((call["capability"] for call in reversed(calls) if call["capability"]), None)
        capability = observed_capability
        output_policy_value = (calls[-1]["outputPolicy"] if calls else None)
        if capability is None:
            capability = _declared_capability_hint(runtime)
            if isinstance(capability, dict):
                output_policy_value = output_policy_value or "catalog_default"
        if observed_capability:
            capability_source = "observed"
        elif isinstance(capability, dict) and capability is not observed_capability:
            capability_source = "declared"
        else:
            capability_source = None
        context_window = (
            capability.get("contextWindowTokens")
            if isinstance(capability, dict)
            else None
        )
        input_values = [call["contextUsage"]["inputTokens"] for call in calls if call["contextUsage"]["inputTokens"] is not None]
        latest_context = calls[-1]["contextUsage"] if calls else None
        current_input_tokens = latest_context["inputTokens"] if latest_context else None
        peak_input_tokens = max(input_values) if input_values else None
        manifests = runtime.content_manifest_store.list_manifests(owner_type="run", owner_id=run_id)
        artifact_manifests = [item for item in manifests if item.kind is ContentKind.ARTIFACT]
        intermediate_manifests = [item for item in manifests if item.kind is ContentKind.INTERMEDIATE]
        total_steps = len(run.steps)
        completed_steps = len(run.completed_step_ids)
        return {
            "runId": run_id,
            "capability": capability,
            "capabilitySource": capability_source,
            "outputPolicy": output_policy_value,
            "usage": {
                **usage,
                "callCount": len(calls),
                "retryCount": sum(1 for call in calls if str(call.get("effectiveReason") or "").startswith("retry")
                    or type(call.get("retryIndex")) is int and call["retryIndex"] > 0),
                "latencyMs": sum(int(call["latencyMs"]) for call in calls),
                "usageReportedCalls": sum(call["usageReported"] for call in calls),
                "usageMissingCalls": sum(not call["usageReported"] for call in calls),
                **cache_summary(calls),
            },
            "cacheGroups": cache_groups(calls),
            "cacheScopes": cache_scopes(calls),
            "contextPressure": {
                "current": latest_context["ratio"] if latest_context else None,
                "peak": max(pressures) if pressures else None,
                "currentInputTokens": current_input_tokens,
                "peakInputTokens": peak_input_tokens,
                "contextWindowTokens": latest_context["contextWindowTokens"] if latest_context else context_window,
                "latestRequest": latest_context,
                "source": (
                    "usage_derived" if latest_context and latest_context["measurement"] == "provider"
                    else "estimated" if latest_context and latest_context["measurement"] == "estimate"
                    else "unknown" if latest_context
                    else "capability_declared"
                    if context_window
                    else "unknown"
                ),
            },
            "composition": {
                "materialManifestCount": len(run.input.get("materialRefs") or []),
                "materialFragmentCount": sum(
                    runtime.content_manifest_store.get_manifest(item).fragment_count
                    for item in run.input.get("materialRefs") or []
                ),
                "taskCount": total_steps,
                "completedTaskCount": completed_steps,
                "persistedResultFragmentCount": sum(item.fragment_count for item in intermediate_manifests),
                "reducerManifestCount": len(intermediate_manifests),
                "chapterCount": sum(item.fragment_count for item in artifact_manifests),
                "artifactCount": len(artifact_manifests),
                "assemblyComplete": bool(artifact_manifests and all(item.sealed for item in artifact_manifests)),
                "taskProgress": round(completed_steps / total_steps, 4) if total_steps else None,
            },
            "scheduler": _scheduler_usage(runtime, run),
        }

    @router.get("/runs/{run_id}/resource-usage/calls")
    async def get_resource_usage_calls(
        run_id: str,
        step_id: str | None = Query(default=None, alias="stepId"),
        cursor: str | None = None,
        page_size: int = Query(default=20, alias="pageSize", ge=1, le=100),
    ):
        run = load_run(run_id, readonly=True)
        calls = _model_call_projection(run)
        if step_id:
            calls = [call for call in calls if call["stepId"] == step_id]
        try:
            start = int(cursor or 0)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail="invalid cursor") from exc
        if start < 0:
            raise HTTPException(status_code=422, detail="invalid cursor")
        items = calls[start:start + page_size]
        next_cursor = str(start + page_size) if start + page_size < len(calls) else None
        return {"runId": run_id, "items": items, "nextCursor": next_cursor, "total": len(calls)}

    @router.get("/runs/{run_id}/storage")
    def get_execution_storage(run_id: str, since: datetime | None = Query(default=None)):
        run = load_content_run(run_id)
        if since is not None and since.utcoffset() is None:
            raise HTTPException(422, "since must include a timezone")
        return runtime.execution_value_store.storage_usage(run_id=run.run_id, since=since)

    @router.post("/runs/{run_id}/storage/maintenance")
    def maintain_execution_storage(run_id: str, request: ExecutionStorageRequest):
        load_run(run_id, readonly=True, write=True)
        # Physical purge is deliberately not a public maintenance operation.
        if request.action not in {"migrate", "archive", "eligible"}:
            raise HTTPException(422, "action must be migrate, archive or eligible")
        try:
            return runtime.maintain_execution_storage(run_id=run_id, older_than=request.older_than,
                action=request.action, limit=request.limit)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @router.get("/runs/{run_id}/plan")
    def get_plan(run_id: str, plan_version: int | None = Query(default=None, alias="planVersion", ge=1)):
        run = load_content_run(run_id)
        if identity_repositories is not None and identity_repositories.runs.get(run_id) is not None:
            require_run_access(run_id)
        try:
            initial = initial_plan_summary(runtime, run)
            raw = run.execution_state.get("taskPlan")
            current = TaskPlan.model_validate(raw) if raw is not None else None
            if current is not None:
                stored_version = run.execution_state.get("taskPlanVersion")
                if (current.mission_id != run.mission_id
                        or stored_version is not None and current.plan_version != stored_version):
                    raise ValueError("TaskPlan does not match the Run")
                if plan_version is None or plan_version == current.plan_version:
                    if initial is not None and initial["planVersion"] == current.plan_version:
                        return {"runId": run_id, "plan": initial}
                    return {"runId": run_id, "plan": task_plan_summary(run, current)}
            else:
                if plan_version is None or initial is not None and plan_version == initial["planVersion"]:
                    return {"runId": run_id, "plan": initial}

            history = graph_history(runtime, run, identity_repositories).projection
            if not any(item["taskPlanVersion"] == plan_version for item in history["items"]):
                raise HTTPException(status_code=404, detail="plan version not found for Run")
            if initial is not None and initial["planVersion"] == plan_version:
                return {"runId": run_id, "plan": initial}
            snapshot = identity_repositories.task_plans.get(run.mission_id, plan_version) if identity_repositories is not None else None
            if snapshot is None:
                raise HTTPException(status_code=404, detail="plan snapshot not available")
            if snapshot.mission_id != run.mission_id or snapshot.plan_version != plan_version:
                raise ValueError("TaskPlan does not match the requested snapshot")
            return {"runId": run_id, "plan": task_plan_summary(run, snapshot)}
        except (ValueError, KeyError, SQLiteError) as exc:
            raise HTTPException(status_code=409, detail="planning snapshot is temporarily inconsistent") from exc

    @router.get("/runs/{run_id}/graph/versions")
    def get_graph_versions(run_id: str):
        runtime_run = load_run(run_id, readonly=True)
        if identity_queries is not None:
            require_run_access(run_id)
        try:
            return graph_history(runtime, runtime_run, identity_repositories).projection
        except (ValueError, KeyError, SQLiteError) as exc:
            raise HTTPException(status_code=409, detail="graph history is temporarily inconsistent") from exc

    @router.get("/runs/{run_id}/graph")
    def get_graph(run_id: str, blueprint_id: str | None = Query(default=None, alias="blueprintId", min_length=1, max_length=256)):
        runtime_run = load_run(run_id, readonly=blueprint_id is not None)
        if blueprint_id is not None:
            if identity_queries is not None:
                require_run_access(run_id)
            try:
                snapshot = graph_history(runtime, runtime_run, identity_repositories).snapshots.get(blueprint_id)
            except (ValueError, KeyError, SQLiteError) as exc:
                raise HTTPException(status_code=409, detail="graph history is temporarily inconsistent") from exc
            if snapshot is None:
                raise HTTPException(status_code=404, detail="graph version not found for Run")
            return snapshot
        if identity_queries is None:
            return project_graph(runtime_run)
        query, _ = require_run_access(run_id)
        tree = query.run_execution_tree(run_id)
        graph = tree.blueprint.graph
        if runtime_run.acg_blueprint and runtime_run.acg_blueprint != graph:
            return {**project_graph(runtime_run), "blueprintId": None, "source": "agentos-v2"}
        return {
            **_current_graph_payload(
                runtime_run,
                graph,
                graph_id=tree.blueprint.graph_id,
                graph_version=graph.get("version") or tree.run.graph_version,
            ),
            "blueprintId": tree.blueprint.blueprint_id,
            "taskBindings": [
                {
                    "nodeId": node.task.task_id,
                    "acgNodeId": node.acg_node_id,
                }
                for node in tree.nodes
                if node.acg_node_id is not None
            ],
            "source": "agentos-v2",
        }

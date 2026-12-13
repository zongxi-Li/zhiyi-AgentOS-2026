"""Shared projections, request scoping and command identity."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any

from contracts.resource import (
    NodeProfile,
    RuntimeProfile,
)
from contracts.workflow import (
    RuntimeRunRecord,
    WorkflowStatus,
)
from fastapi import (
    HTTPException,
)
from runtime import ExecutionRuntime
from runtime.orchestration.execution.binding import queued_step_attempts
from runtime.projections.workspace_review import with_workspace_review

from app.api.agentos_routes.requests import (
    MissionCreateRequest,
    MissionRunCreateRequest,
    SingleStepRetryRequest,
)
from app.security.internal_auth import current_trusted_user

logger = logging.getLogger(__name__)


_SENSITIVE_KEYS = (
    "authorization", "password", "secret", "token", "cookie", "api_key",
    "apikey", "prompt", "arguments", "response", "content", "input",
)


def _redact(value: Any, *, depth: int = 0) -> Any:
    if depth > 6:
        return "[truncated]"
    if isinstance(value, dict):
        return {
            str(key): (
                "[redacted]"
                if any(marker in str(key).lower().replace("-", "_") for marker in _SENSITIVE_KEYS)
                else _redact(item, depth=depth + 1)
            )
            for key, item in list(value.items())[:100]
        }
    if isinstance(value, list):
        return [_redact(item, depth=depth + 1) for item in value[:100]]
    if isinstance(value, str):
        return value[:2000]
    return value


def _actor_input(payload: dict[str, Any]) -> dict[str, Any]:
    actor = current_trusted_user()
    if actor is None:
        return dict(payload)
    result = {
        **payload,
        "authenticatedUserId": actor.user_id,
        "authenticatedSubject": actor.subject,
        "authenticatedRole": actor.role,
    }
    if actor.tenant_id:
        result["authenticatedTenantId"] = actor.tenant_id
    else:
        result.pop("authenticatedTenantId", None)
    return result


def _csv_values(value: str | None) -> tuple[str, ...] | None:
    values = tuple(dict.fromkeys(item.strip() for item in (value or "").split(",") if item.strip()))
    return values or None


def _declared_capability_hint(runtime: ExecutionRuntime) -> dict[str, Any] | None:
    """零调用阶段从运行时声明的模型能力推导资源横幅提示。

    历史缺陷：capability 仅从已完成调用的审计投影取值，任务开始时前端只能
    显示“API 未声明”。此回退读取注入的模型运行时静态登记（catalog 声明），
    让模型名/策略/上下文窗口在第一个调用发生前就可见。
    """
    guarded = getattr(runtime, "_model_runtime", None)
    describer = getattr(guarded, "describe_model", None)
    if not callable(describer):
        inner = getattr(guarded, "delegate", None)
        describer = getattr(inner, "describe_model", None)
    if not callable(describer):
        return None
    try:
        envelope = describer()
    except Exception:
        logger.warning("declared capability lookup failed", exc_info=True)
        return None
    data = (
        envelope.model_dump(by_alias=True, mode="json", exclude_none=True)
        if hasattr(envelope, "model_dump")
        else None
    )
    if not isinstance(data, dict) or not (data.get("model") or data.get("provider")):
        return None
    return data


def _require_access(run: RuntimeRunRecord) -> None:
    owner = str(run.input.get("authenticatedUserId") or "")
    if not owner:
        return
    actor = current_trusted_user()
    tenant = str(run.input.get("authenticatedTenantId") or "")
    if actor is None or actor.user_id != owner or (tenant and actor.tenant_id != tenant):
        raise HTTPException(status_code=404, detail="run not found")


def _identity_run_deleted(run: Any) -> bool:
    """Identity 侧 Run 的软删除标记存于 metadata；与 runtime 的 recordState 语义一致。"""
    metadata = getattr(run, "metadata", None)
    return isinstance(metadata, dict) and metadata.get("recordState") == "deleted"


def _state(run: RuntimeRunRecord) -> dict[str, Any]:
    raw = run.execution_state if isinstance(run.execution_state, dict) else {}
    allowed = (
        "graphId", "graphVersion", "checkpointId", "outputRefs", "contextRefs",
        "memoryRefs", "phaseCapsuleRefs", "traceRefs", "provenanceRefs", "graphPatchRefs",
        "outputSummaries", "resourceBindings", "bindingHistory",
        "bindingRequirements", "executionBindings", "schedulingDecisions", "schedulingStates", "schedulingFailures",
        "evolutionPolicyVersion", "parentRunId", "sourceRunId", "rerunReason",
        "supersedesRunId", "supersededByRunId", "sourcePatchId",
        "consensusResults", "controlFrames", "loopIterations",
        "loopPaths", "debateSessions", "recoveryOutcome", "singleStepRetry",
        "retryTargetStepId", "reusedStepIds",
    )
    state = {key: raw[key] for key in allowed if key in raw}
    review_payload = raw.get("reviewPayload")
    if isinstance(review_payload, dict):
        review_fields = {
            "subjectType", "subjectId", "stepId", "controlId", "reasonCode",
            "iteration", "votes", "approvals", "committedParticipants", "quorum",
            "accepted", "strategy", "auditDecisionRef", "auditOutcome", "traceRef",
        }
        state["reviewPayload"] = {
            key: review_payload[key]
            for key in review_fields
            if review_payload.get(key) is not None
        }
    return state


_HISTORY_INPUT_KEYS = (
    "taskName", "taskGoal", "userIntent", "materialText", "materialIds", "materialRefs",
    "attachmentIds", "inputAttachments", "constraints",
    "expectedArtifacts", "planningMode", "planningDiversity", "planningSeed", "webSearchEnabled",
    "capabilityProfile",
    "thinkingMode", "pluginData", "contractText", "contractType", "legalReviewGoal",
    "evidenceFirst", "riskParallel", "conservativeReview",
)


def _history_value(value: Any) -> Any:
    if isinstance(value, str):
        return value
    if isinstance(value, bool) or isinstance(value, (int, float)):
        return value
    if isinstance(value, list):
        return [_history_value(item) for item in value[:100] if isinstance(item, (str, int, float, bool, dict, list))]
    if isinstance(value, dict):
        return {
            str(key): _history_value(item)
            for key, item in list(value.items())[:100]
            if not any(marker in str(key).lower().replace("-", "_") for marker in _SENSITIVE_KEYS)
        }
    return None


def _usage_number(usage: dict[str, Any], *keys: str) -> int:
    for key in keys:
        value = usage.get(key)
        if isinstance(value, (int, float)) and value >= 0:
            return int(value)
    return 0


def _context_pack_summary(step_id: str, context_ref: str, payload: dict[str, Any] | None) -> dict[str, Any]:
    """Project ContextPack metadata without returning the model input body."""
    if not isinstance(payload, dict):
        return {
            "stepId": step_id,
            "contextRef": context_ref,
            "available": False,
        }

    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    source_data = payload.get("sourceData") if isinstance(payload.get("sourceData"), dict) else {}

    def string_list(value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        return [str(item) for item in value[:100] if isinstance(item, str)]

    def bounded_string(value: Any) -> str:
        return str(value or "")[:500]

    def non_negative_int(value: Any) -> int:
        return int(value) if isinstance(value, (int, float)) and value >= 0 else 0

    saving_ratio = payload.get("savingRatio")
    if not isinstance(saving_ratio, (int, float)):
        saving_ratio = 0.0

    return {
        "stepId": step_id,
        "contextRef": context_ref,
        "available": True,
        "objective": bounded_string(payload.get("objective")),
        "stepGoal": bounded_string(payload.get("stepGoal")),
        "sourceStepIds": string_list(payload.get("sourceStepIds")),
        "evidenceRefs": string_list(payload.get("evidenceRefs")),
        "missingFields": string_list(payload.get("missingFields")),
        "contractStatus": bounded_string(payload.get("contractStatus") or "unknown"),
        "tokensDelivered": non_negative_int(payload.get("tokensDelivered")),
        "tokensAvailable": non_negative_int(payload.get("tokensAvailable")),
        "savingRatio": float(saving_ratio),
        "fieldCount": len(data),
        "sourceCount": len(source_data),
        "dataKeys": [str(key) for key in list(data)[:100]],
        "sourceDataKeys": [str(key) for key in list(source_data)[:100]],
    }


_RUNTIME_KIND_TO_LEGACY_TYPE = {
    "execution_backend": "worker",
    "model_server": "model",
    "tool_service": "tool",
}


def _project_runtime_profile(profile: RuntimeProfile, node: NodeProfile | None = None) -> dict[str, Any]:
    """把 Runtime 画像投影为资源中心既有行形状（resourceType/deploymentTier）。"""
    compute = (
        node.compute.model_dump(by_alias=True, mode="json")
        if node is not None
        else {}
    )
    return {
        "resourceId": profile.runtime_id,
        "resourceType": _RUNTIME_KIND_TO_LEGACY_TYPE.get(profile.kind.value, "worker"),
        "runtimeKind": profile.kind.value,
        "hostRuntimeId": profile.host_runtime_id,
        "displayName": profile.display_name,
        "deploymentTier": profile.placement.value,
        "capabilities": list(profile.capabilities),
        "domains": list(profile.domains),
        "labels": dict(profile.labels),
        "location": profile.location,
        "dataZone": profile.data_zone,
        "costMetadata": dict(profile.cost_metadata),
        "capacity": profile.capacity,
        "ownerScope": profile.owner_scope,
        "provider": profile.provider,
        "sourceType": profile.source_type,
        "adapter": profile.adapter,
        "privacyLevel": None,
        "executionEndpoint": (
            profile.endpoint.model_dump(by_alias=True, mode="json")
            if profile.endpoint is not None
            else None
        ),
        "computeCapacity": compute,
        "modelIds": list(profile.model_ids),
        "enabled": profile.enabled,
        "metadata": dict(profile.metadata),
        "version": profile.version,
        "nodeId": profile.node_id,
        "trust": profile.trust.value,
    }


def _project_model_endpoint(endpoint, host_runtime: RuntimeProfile | None = None) -> dict[str, Any]:
    """把模型端点投影为资源中心的 model 行；与执行后端行并列展示。"""
    capabilities = ["model.generate"]
    features = endpoint.features.model_dump(by_alias=True)
    capabilities.extend(sorted(key for key, value in features.items() if value is True))
    return {
        "resourceId": endpoint.endpoint_id,
        "resourceType": "model",
        "runtimeKind": "model_endpoint",
        "displayName": endpoint.model,
        "hostRuntimeId": endpoint.runtime_id,
        "provider": endpoint.provider,
        "sourceType": endpoint.source_type,
        "adapter": endpoint.adapter,
        "model": endpoint.model,
        "contextWindowTokens": endpoint.context_window_tokens,
        "maxOutputTokens": endpoint.max_output_tokens,
        "deploymentTier": endpoint.placement.value,
        "capabilities": capabilities,
        "domains": [],
        "labels": dict(endpoint.labels),
        "location": None,
        "dataZone": None,
        "costMetadata": dict(endpoint.cost_metadata),
        "capacity": 1,
        # Runtime 承载端点以宿主归属为权威；注册表共享端点则显式保留自身归属。
        "ownerScope": host_runtime.owner_scope if host_runtime is not None else endpoint.owner_scope,
        "privacyLevel": None,
        "executionEndpoint": None,
        "computeCapacity": {},
        "modelIds": [endpoint.model],
        "enabled": endpoint.enabled,
        "metadata": {
            **dict(endpoint.metadata),
            "provider": endpoint.provider,
            "model": endpoint.model,
            "modelVersion": endpoint.model_version,
            "contextWindowTokens": endpoint.context_window_tokens,
            "maxOutputTokens": endpoint.max_output_tokens,
            "features": features,
            "tier": endpoint.tier,
        },
        "version": endpoint.version,
        "nodeId": None,
        "trust": None,
    }


def _model_call_projection(run: RuntimeRunRecord) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    for event in run.trace:
        if getattr(event.event_type, "value", event.event_type) != "model_called":
            continue
        payload = dict(event.payload) if isinstance(event.payload, dict) else {}
        usage = dict(payload.get("usage") or {})
        completion_details = usage.get("completion_tokens_details") or usage.get("output_tokens_details") or {}
        input_keys = ("input_tokens", "prompt_tokens", "inputTokens")
        measured_input = next((usage[key] for key in input_keys
                               if type(usage.get(key)) is int and usage[key] >= 0), None)
        input_tokens = measured_input if measured_input is not None else _usage_number(usage, *input_keys)
        output_tokens = _usage_number(usage, "output_tokens", "completion_tokens", "outputTokens")
        from app.api.model_usage import cache_usage
        cache_read, cache_reported = cache_usage(usage)
        cache_write = _usage_number(
            usage, "cache_write_tokens", "cache_creation_input_tokens", "cacheWriteTokens"
        )
        reasoning = _usage_number(usage, "reasoning_tokens", "reasoningTokens") or _usage_number(
            completion_details if isinstance(completion_details, dict) else {}, "reasoning_tokens"
        )
        capability = payload.get("capability") if isinstance(payload.get("capability"), dict) else None
        output_policy = str(payload.get("outputPolicy") or "api_controlled").strip().lower()
        context_window = (
            capability.get("contextWindowTokens") if isinstance(capability, dict) else None
        )
        from adapters.model.request_diagnostics import context_usage
        current_context = context_usage(payload.get("requestDiagnostics") or {}, usage, context_window)
        context_pressure = current_context["ratio"]
        calls.append({
            "contextUsage": current_context,
            "usageReported": any(type(usage.get(k)) is int and usage[k] >= 0 for k in ("input_tokens", "prompt_tokens", "inputTokens", "total_tokens", "totalTokens")),
            "scope": payload.get("scope", "node"),
            "outcome": payload.get("outcome"),
            "errorCode": payload.get("errorCode"),
            "retryIndex": payload.get("retryIndex"),
            "cacheUsageReported": cache_reported,
            "inputUsageReported": measured_input is not None,
            "requestDiagnostics": dict(payload.get("requestDiagnostics") or {}),
            "stablePrefixHash": payload.get("stablePrefixHash"),
            "capabilityId": payload.get("capabilityId"),
            "modelVersion": payload.get("modelVersion"),
            "promptTemplateHash": payload.get("promptTemplateHash"),
            "schemaHash": payload.get("schemaHash"),
            "callId": event.event_id,
            "stepId": event.step_id,
            "provider": payload.get("provider"),
            "model": payload.get("model"),
            "createdAt": event.created_at,
            "latencyMs": int(payload.get("latencyMs") or 0),
            "usage": {
                "inputTokens": input_tokens,
                "outputTokens": output_tokens,
                "cacheReadTokens": cache_read,
                "cacheWriteTokens": cache_write,
                "reasoningTokens": reasoning,
                "totalTokens": _usage_number(usage, "total_tokens", "totalTokens") or input_tokens + output_tokens,
            },
            "finishReason": payload.get("finishReason"),
            "outputPolicy": output_policy,
            "requestedOutputTokens": payload.get("requestedOutputTokens"),
            "effectiveOutputTokens": payload.get("effectiveOutputTokens"),
            "effectiveReason": payload.get("effectiveReason"),
            "outputExhausted": bool(payload.get("outputExhausted")),
            "partIndex": payload.get("partIndex"),
            "callChainId": payload.get("callChainId"),
            "capability": capability,
            "contextPressure": context_pressure,
        })
    return calls


def project_history_config(
    run: RuntimeRunRecord,
    *,
    title: str | None = None,
) -> dict[str, Any]:
    """Return only the owner-visible configuration needed to reopen a historical workbench."""
    raw = run.input if isinstance(run.input, dict) else {}
    return {
        "runId": run.run_id,
        "title": title or str(raw.get("taskName") or ""),
        "reviewMode": run.review_mode,
        "enabledPluginIds": list(run.enabled_plugin_ids),
        "input": {
            key: _history_value(raw[key])
            for key in _HISTORY_INPUT_KEYS
            if key in raw
        },
    }


def _scheduler_usage(runtime: ExecutionRuntime, run: RuntimeRunRecord) -> dict[str, int]:
    """Project owned capacity and actual queue admission, not graph readiness."""
    state = run.execution_state
    bindings = state.get("executionBindings") or {}
    coordinator = runtime.resource_binder.coordinator
    now = datetime.now(timezone.utc)
    active_slots = 0
    counted_leases = set()
    for step in run.steps:
        binding = bindings.get(step.step_id)
        if not isinstance(binding, dict) or (binding.get("runId"), binding.get("stepId")) != (run.run_id, step.step_id):
            continue
        lease_id = binding.get("leaseId")
        if not isinstance(lease_id, str) or lease_id in counted_leases:
            continue
        lease = coordinator.get(lease_id, now=now)
        if (lease is not None and lease.status == "active" and lease.expires_at > now
                and lease.owner_id == binding.get("attemptId")
                and (lease.run_id, lease.step_id, lease.attempt_id, lease.resource_id)
                == (run.run_id, step.step_id, binding.get("attemptId"), binding.get("resourceId"))):
            # An UNKNOWN execution can retain real capacity after its Step or
            # Run ends. Lease ownership, rather than lifecycle status, decides.
            counted_leases.add(lease_id)
            active_slots += lease.slot_count
    queued_steps = 0
    if run.status not in {WorkflowStatus.COMPLETED, WorkflowStatus.FAILED,
                          WorkflowStatus.CANCELLED, WorkflowStatus.SUPERSEDED}:
        queued_steps = len(queued_step_attempts(run))
    return {
        "activeSlots": active_slots, "queueDepth": queued_steps,
        "checkpointCount": 1 if state.get("checkpointId") else 0,
        "recoveryCount": len(state.get("graphPatchRefs") or []),
    }


def _legacy_provenance_items(value: Any, allowed: set[str]) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [
        {key: _redact(item[key]) for key in allowed if key in item}
        for item in value[:100]
        if isinstance(item, dict)
    ]


def project_run(run: RuntimeRunRecord, *, title: str | None = None) -> dict[str, Any]:
    """Project lifecycle and references without task input or output bodies."""
    state = _state(run)
    return {
        "runId": run.run_id,
        "missionId": run.mission_id,
        "title": title,
        "workflowId": run.workflow_id,
        "domain": run.domain,
        "source": str(run.input.get("source") or "") or None,
        "runtimeEngine": run.runtime_engine,
        "status": run.status.value,
        "lifecyclePhase": run.lifecycle_phase.value if run.lifecycle_phase else None,
        "lifecycleMessage": run.lifecycle_message,
        "currentStepId": run.current_step_id,
        "completedStepIds": list(run.completed_step_ids),
        "activeStepIds": list(run.active_step_ids),
        "skippedStepIds": list(run.execution_state.get("skippedStepIds") or []),
        "outputRef": run.output.get("outputRef") if isinstance(run.output, dict) else None,
        "runtimeRevision": run.runtime_revision,
        "executionState": state,
        "steps": [
            {
                "stepId": step.step_id,
                "name": step.name,
                "agentName": step.agent_name,
                "capability": step.capability,
                "status": step.status.value,
                "attempt": step.attempt,
                "retryCount": step.retry_count,
                "reviewRequired": step.requires_review,
                "outputRef": (state.get("outputRefs") or {}).get(step.step_id),
                "outputSummary": (state.get("outputSummaries") or {}).get(step.step_id, ""),
                "startedAt": step.started_at,
                "completedAt": step.completed_at,
            }
            for step in run.steps
        ],
        "createdAt": run.created_at,
        "updatedAt": run.updated_at,
        "startedAt": run.started_at,
    }


def _current_graph_payload(
    run: RuntimeRunRecord,
    blueprint: dict[str, Any],
    *,
    graph_id: str | None,
    graph_version: int | None,
) -> dict[str, Any]:
    state = run.execution_state
    return {
        "runId": run.run_id,
        "graphId": graph_id,
        "graphVersion": graph_version,
        "nodes": list(blueprint.get("nodes") or []),
        "edges": list(blueprint.get("edges") or []),
        "completedStepIds": list(run.completed_step_ids),
        "activeStepIds": list(run.active_step_ids),
        "skippedStepIds": list(state.get("skippedStepIds") or []),
        "graphPatchRefs": list(state.get("graphPatchRefs") or []),
        "resourceBindings": dict(state.get("resourceBindings") or {}),
    }


def project_graph(run: RuntimeRunRecord) -> dict[str, Any]:
    blueprint = run.acg_blueprint or {}
    payload = _current_graph_payload(
        run,
        blueprint,
        graph_id=blueprint.get("graphId") or run.execution_state.get("graphId"),
        graph_version=blueprint.get("version") or run.execution_state.get("graphVersion"),
    )
    return with_workspace_review(payload, run)


def _idempotency(request: MissionCreateRequest | MissionRunCreateRequest) -> tuple[str | None, str | None]:
    if not request.client_request_id:
        return None, None
    actor = current_trusted_user()
    caller = f"{getattr(actor, 'tenant_id', '')}:{getattr(actor, 'user_id', '')}" if actor else "internal"
    key = hashlib.sha256(f"{caller}:agentos-v2:{request.client_request_id}".encode()).hexdigest()
    body = request.model_dump(by_alias=True, mode="json", exclude={"client_request_id"})
    if isinstance(request, MissionCreateRequest) and request.semantics is None:
        body.pop("semantics", None)  # Preserve pre-S00-03 legacy fingerprints.
    fingerprint = hashlib.sha256(
        json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return key, fingerprint


def _single_step_retry_idempotency(
    run_id: str,
    step_id: str,
    request: SingleStepRetryRequest,
) -> tuple[str, str]:
    actor = current_trusted_user()
    caller = f"{getattr(actor, 'tenant_id', '')}:{getattr(actor, 'user_id', '')}" if actor else "internal"
    key = hashlib.sha256(
        f"{caller}:agentos-v2:single-step-retry:{run_id}:{step_id}:{request.client_request_id}".encode()
    ).hexdigest()
    body = {
        "runId": run_id,
        "stepId": step_id,
        **request.model_dump(by_alias=True, mode="json", exclude={"client_request_id"}),
    }
    fingerprint = hashlib.sha256(
        json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return key, fingerprint

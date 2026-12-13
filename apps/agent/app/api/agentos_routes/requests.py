"""HTTP request models for the AgentOS endpoints."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from contracts.mission_semantic import (
    MissionSemanticContent,
)
from contracts.resource import (
    NodeProfile,
    NodeSnapshot,
    RuntimeProfile,
    RuntimeSnapshot,
)
from contracts.workflow import (
    ReviewDecisionType,
    StepStatus,
)
from pydantic import BaseModel, ConfigDict, Field


class ExecutionStorageRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")
    action: str
    older_than: datetime = Field(alias="olderThan")
    limit: int = Field(default=100, ge=1, le=10000)


class RunCancelRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', populate_by_name=True)
    expected_runtime_revision: int | None = Field(default=None, alias='expectedRuntimeRevision', strict=True, ge=0)


class MissionCreateRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    title: str = Field(min_length=1, max_length=500)
    domain: str = "general"
    intent: str = "general"
    workflow_id: str | None = Field(default=None, alias="workflowId")
    review_mode: Literal['auto', 'human_in_loop'] = Field(default="auto", alias="reviewMode")
    input: dict[str, Any] = Field(default_factory=dict)
    security_level: str = Field(default="internal", alias="securityLevel")
    priority: str = "normal"
    enabled_plugin_ids: list[str] | None = Field(default=None, alias="enabledPluginIds")
    material_refs: list[str] | None = Field(default=None, alias="materialRefs")
    attachment_ids: list[str] | None = Field(default=None, alias="attachmentIds")
    client_request_id: str | None = Field(default=None, alias="clientRequestId", max_length=200)
    semantics: MissionSemanticContent | None = None


class MissionRunCreateRequest(BaseModel):
    """Create another execution for an existing Mission without changing task identity."""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    workflow_id: str | None = Field(default=None, alias="workflowId")
    review_mode: Literal['auto', 'human_in_loop'] = Field(default="auto", alias="reviewMode")
    input: dict[str, Any] = Field(default_factory=dict)
    enabled_plugin_ids: list[str] | None = Field(default=None, alias="enabledPluginIds")
    material_refs: list[str] | None = Field(default=None, alias="materialRefs")
    attachment_ids: list[str] | None = Field(default=None, alias="attachmentIds")
    client_request_id: str = Field(alias="clientRequestId", min_length=1, max_length=200)
    source_run_id: str = Field(alias="sourceRunId", min_length=1)
    rerun_reason: str = Field(alias="rerunReason", min_length=1, max_length=80)


class SingleStepRetryRequest(BaseModel):
    """Resume a failed ACG step in a successor or the current Run."""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    client_request_id: str = Field(alias="clientRequestId", min_length=1, max_length=200)
    reason: str = Field(default="operator_requested", min_length=1, max_length=500)
    expected_runtime_revision: int | None = Field(
        default=None, alias="expectedRuntimeRevision", ge=0
    )
    mode: Literal["successor_run", "current_run"] = "successor_run"


class MaterialCreateRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    content: str
    media_type: str = Field(default="text/plain", alias="mediaType", min_length=1)


class RemoteResourceObservationRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    available_slots: int = Field(alias="availableSlots", ge=0)
    observation_sequence: int = Field(alias="observationSequence", ge=0)
    utilization: float = Field(ge=0.0, le=1.0)
    latency_ms: float | None = Field(default=None, alias="latencyMs", ge=0.0)
    observed_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc), alias="observedAt"
    )


class ResourceEnabledRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    enabled: bool


class MarketplaceInstallRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    catalog_id: str = Field(alias="catalogId", min_length=1, max_length=160)


class AgentProvisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    template_id: str = Field(alias="templateId", min_length=1, max_length=160)
    idempotency_key: str = Field(alias="idempotencyKey", min_length=1, max_length=200)


class RemoteNodeObservationRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    observation_sequence: int = Field(alias="observationSequence", ge=0)
    cpu_utilization: float = Field(default=0.0, alias="cpuUtilization", ge=0.0, le=1.0)
    gpu_utilization: float = Field(default=0.0, alias="gpuUtilization", ge=0.0, le=1.0)
    available_memory_mb: int = Field(default=0, alias="availableMemoryMb", ge=0)
    queued_tasks: int = Field(default=0, alias="queuedTasks", ge=0)
    latency_ms: float | None = Field(default=None, alias="latencyMs", ge=0.0)
    observed_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc), alias="observedAt"
    )


class RemoteResourceRegistrationRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    profile: RuntimeProfile
    snapshot: RuntimeSnapshot
    registration_id: str | None = Field(default=None, alias="registrationId", min_length=1, max_length=300)


class NodeRegistrationRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    profile: NodeProfile
    snapshot: NodeSnapshot
    registration_id: str | None = Field(default=None, alias="registrationId", min_length=1, max_length=300)


class ReviewApplyRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    step_id: str = Field(alias="stepId", min_length=1)
    decision: ReviewDecisionType
    reviewer: str = "system"
    comment: str = Field(default="", max_length=2000)
    operation_id: str = Field(alias="operationId", min_length=1)
    expected_run_updated_at: datetime | None = Field(
        default=None, alias="expectedRunUpdatedAt"
    )
    expected_step_status: StepStatus | None = Field(
        default=None, alias="expectedStepStatus"
    )


class EvolutionRollbackRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    target_version: int = Field(alias="targetVersion", ge=0)
    reviewer: str = Field(min_length=1)


class EvolutionApprovalRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    reviewer: str = Field(min_length=1)

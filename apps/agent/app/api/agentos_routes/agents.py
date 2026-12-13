"""AgentOS agents endpoints."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from components.resource.infrastructure.runtime_store import StaleResourceObservation
from components.resource.infrastructure.signing.request_authenticator import (
    NodeRequestAuthenticator,
    ResourceRequestAuthenticator,
    ResourceRequestExpired,
    ResourceRequestInvalid,
    ResourceRequestNotFound,
    ResourceRequestReplay,
)
from contracts.agents import AgentRegistrationRef
from contracts.resource import (
    RuntimeKind,
)
from contracts.workflow import (
    RunRecordState,
    StepStatus,
    WorkflowStatus,
)
from fastapi import (
    APIRouter,
    Header,
    HTTPException,
    Request,
    status,
)
from runtime import ExecutionRuntime

from app.api.agentos_routes.requests import (
    AgentProvisionRequest,
    NodeRegistrationRequest,
    RemoteNodeObservationRequest,
    RemoteResourceObservationRequest,
    RemoteResourceRegistrationRequest,
    ResourceEnabledRequest,
)
from app.security.internal_auth import current_trusted_user


def register_agents(
    router: APIRouter,
    runtime: ExecutionRuntime,
    *,
    coordinator,
    require_current_mission_read,
    require_resource_operator,
) -> None:
    @router.get("/nodes")
    async def get_nodes():
        """Return the Node table's static profiles and last observations."""
        plane = getattr(runtime, "resource_plane", None)
        if plane is None:
            raise HTTPException(status_code=503, detail="node query source unavailable")
        items: list[dict[str, Any]] = []
        for profile in plane.nodes():
            versioned = plane.node_snapshot(profile.node_id)
            health = plane.node_health(profile.node_id)
            items.append({
                "profile": profile.model_dump(by_alias=True, mode="json"),
                "snapshot": versioned.snapshot.model_dump(by_alias=True, mode="json"),
                "snapshotVersion": versioned.version,
                "health": {
                    "status": health.status.value,
                    "lastHeartbeat": (
                        health.last_heartbeat.isoformat()
                        if health.last_heartbeat is not None
                        else None
                    ),
                    "consecutiveFailures": health.consecutive_failures,
                },
            })
        return {"items": items, "total": len(items)}

    @router.post("/nodes/{node_id}/enabled")
    async def set_node_enabled(node_id: str, request: ResourceEnabledRequest):
        """Toggle a customer's Node scheduling switch within its tenant."""
        plane = getattr(runtime, "resource_plane", None)
        if plane is None:
            raise HTTPException(status_code=503, detail="node mutation source unavailable")
        try:
            profile = plane.node(node_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="node not found") from exc
        actor = current_trusted_user()
        if actor is None:
            raise HTTPException(status_code=401, detail="trusted user context required")
        if actor.tenant_id and actor.tenant_id != profile.owner_scope:
            raise HTTPException(status_code=403, detail="node owner scope does not match operator tenant")
        updated = plane.set_node_enabled(node_id, enabled=request.enabled)
        return {"nodeId": updated.node_id, "enabled": updated.enabled}

    @router.get("/agents")
    async def get_agents():
        """Return the logical agents callable through the embedded runtime.

        逻辑 Agent 不是资源；这个投影只描述嵌入式执行后端内可解析的角色，
        选择权威仍在资源平面的 Runtime 绑定。
        """
        agent_registry = getattr(runtime, "agent_registry", None)
        if agent_registry is None:
            raise HTTPException(status_code=503, detail="agent query source unavailable")
        items: list[dict[str, Any]] = []
        for agent in agent_registry.all():
            profile = agent.profile
            agent_id = str(agent_registry.agent_id(agent))
            items.append({
                "profile": {
                    "agentId": agent_id,
                    "agentName": profile.agent_name,
                    "domain": profile.domain,
                    "capabilities": list(profile.capabilities),
                    "riskLevel": profile.risk_level,
                    "description": profile.description,
                    "enabled": profile.enabled,
                    "source": profile.source,
                    "modelProvider": profile.model_provider,
                    "modelName": profile.model_name,
                },
                "snapshotVersion": 1,
            })
        return {"items": items, "total": len(items)}

    def require_agent_provisioner():
        # These executors belong to the shared system pool, not the caller's
        # tenant. Tenant-local operator permission cannot administer this pool.
        require_resource_operator("local")
        provisioner = getattr(runtime, "agent_provisioner", None)
        if provisioner is None:
            raise HTTPException(status_code=503, detail="agent provisioning unavailable")
        return provisioner

    @router.get("/agents/templates")
    async def get_agent_templates():
        provisioner = require_agent_provisioner()
        try:
            items = await asyncio.to_thread(provisioner.templates)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"items": items, "total": len(items)}

    @router.get("/agents/instances")
    async def get_agent_instances():
        provisioner = require_agent_provisioner()
        try:
            items = await asyncio.to_thread(provisioner.instances)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"items": items, "total": len(items)}

    @router.post("/agents/instances", status_code=status.HTTP_201_CREATED)
    async def provision_agent_instance(request: AgentProvisionRequest):
        provisioner = require_agent_provisioner()
        try:
            job = await asyncio.to_thread(provisioner.provision, template_id=request.template_id,
                idempotency_key=request.idempotency_key, owner_scope="local")
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="agent template not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return job.model_dump(by_alias=True, mode="json")

    @router.get("/agents/pool")
    async def get_agent_pool():
        """Return the live local AgentPool plus currently executing Steps."""
        actor = current_trusted_user()
        if actor is None:
            raise HTTPException(status_code=401, detail="trusted user context required")
        pool = getattr(runtime, "agent_pool", None)
        if pool is None:
            provisioner = getattr(runtime, "agent_provisioner", None)
            pool = getattr(provisioner, "pool", None)
        if pool is None:
            raise HTTPException(status_code=503, detail="agent pool unavailable")
        coordinator = getattr(getattr(runtime, "resource_binder", None), "coordinator", None)
        if coordinator is None:
            raise HTTPException(status_code=503, detail="agent lease coordinator unavailable")
        # Only the actor's own non-terminal Runs are eligible for the task
        # projection. Shared local Agent facts are visible; task ownership is not.
        workflow_store = runtime.workflow_store
        run_items = workflow_store.list_runs(
            statuses=(WorkflowStatus.PENDING, WorkflowStatus.PLANNING, WorkflowStatus.RUNNING,
                      WorkflowStatus.WAITING_REVIEW, WorkflowStatus.RETRYING),
            owner_user_id=actor.user_id,
            owner_tenant_id=actor.tenant_id,
            page=1,
            page_size=200,
        ).items
        active_by_resource: dict[str, list[dict[str, Any]]] = {}
        mission_access: dict[str, bool] = {}
        for run in run_items:
            if run.record_state == RunRecordState.DELETED:
                continue
            if run.mission_id not in mission_access:
                try:
                    require_current_mission_read(run.mission_id)
                    mission_access[run.mission_id] = True
                except HTTPException:
                    mission_access[run.mission_id] = False
            if not mission_access[run.mission_id]:
                continue
            bindings = run.execution_state.get("executionBindings") if isinstance(run.execution_state, dict) else None
            if not isinstance(bindings, dict):
                continue
            for step in run.steps:
                if step.status is not StepStatus.RUNNING:
                    continue
                binding = bindings.get(step.step_id)
                if not isinstance(binding, dict) or (binding.get("runId"), binding.get("stepId")) != (run.run_id, step.step_id):
                    continue
                registration = binding.get("agentRegistration")
                step_info = {
                    "runId": run.run_id,
                    "missionId": run.mission_id,
                    "stepId": step.step_id,
                    "stepName": step.name,
                    "status": step.status.value,
                    "startedAt": step.started_at.isoformat() if step.started_at else None,
                }
                host_id = binding.get("resourceId")
                if isinstance(host_id, str):
                    active_by_resource.setdefault(host_id, []).append(step_info)
                if isinstance(registration, dict):
                    ref = AgentRegistrationRef.model_validate(registration)
                    active_by_resource.setdefault(ref.resource_id, []).append(step_info)
        items = []
        for instance in pool.instances():
            ref = instance.ref
            items.append({
                "registration": ref.model_dump(by_alias=True, mode="json"),
                "resourceId": ref.resource_id,
                "agentId": ref.agent_id,
                "agentName": instance.definition.agent_name,
                "domain": instance.definition.domain,
                "capabilities": list(instance.definition.capabilities),
                "definitionVersion": instance.definition.definition_version,
                "host": {
                    "runtimeId": instance.host.runtime_id,
                    "displayName": instance.host.display_name,
                    "environment": instance.host.placement.value,
                    "runtimeKind": instance.host.kind.value,
                    "enabled": instance.host.enabled,
                },
                "enabled": instance.resource.enabled,
                "draining": instance.resource.draining,
                "outcomeUnknown": bool(instance.resource.metadata.get("outcomeUnknown")),
                "health": {
                    "healthy": instance.health.healthy,
                    "lastHeartbeat": instance.health.last_heartbeat.isoformat() if instance.health.last_heartbeat else None,
                },
                "capacity": instance.capacity,
                "activeSlots": coordinator.active_slots(ref.resource_id),
                "activeSteps": active_by_resource.get(ref.resource_id, []),
            })
        hosts = []
        for profile in pool.resource_plane.runtimes():
            if profile.kind is not RuntimeKind.EXECUTION_BACKEND:
                continue
            resource_id = profile.runtime_id
            health = pool.resource_plane.health_monitor.health(resource_id)
            hosts.append({
                "resourceId": resource_id,
                "displayName": profile.display_name,
                "environment": profile.placement.value,
                "remote": profile.endpoint is not None and profile.endpoint.protocol != "local",
                "enabled": profile.enabled,
                "draining": profile.draining,
                "health": {"healthy": health.healthy, "lastHeartbeat": health.last_heartbeat},
                "capacity": profile.capacity,
                "activeSlots": coordinator.active_slots(resource_id),
                "activeSteps": active_by_resource.get(resource_id, []),
            })
        return {"observedAt": datetime.now(timezone.utc).isoformat(), "instances": items, "total": len(items), "hosts": hosts}

    @router.post("/resources/register", status_code=status.HTTP_201_CREATED)
    async def register_remote_resource(request: RemoteResourceRegistrationRequest):
        """Register a remote resource and issue its one-time credential secret."""
        plane = getattr(runtime, "resource_plane", None)
        if plane is None:
            raise HTTPException(status_code=503, detail="resource registration source unavailable")
        profile = request.profile
        if request.snapshot.runtime_id != profile.runtime_id:
            raise HTTPException(status_code=422, detail="profile and snapshot runtimeId must match")
        require_resource_operator(str(profile.owner_scope or ""))
        try:
            issued = plane.register_remote_runtime(
                profile, request.snapshot, registration_id=request.registration_id
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {
            "resourceId": issued.resource_id,
            "credentialId": issued.credential_id,
            "ownerScope": issued.owner_scope,
            "secret": issued.secret,
            "signatureAlgorithm": "HMAC-SHA256-SHA256(secret)",
            "created": issued.created,
        }

    @router.post("/nodes/register", status_code=status.HTTP_201_CREATED)
    async def register_remote_node(request: NodeRegistrationRequest):
        """Register a remote node and issue its one-time credential secret."""
        plane = getattr(runtime, "resource_plane", None)
        if plane is None:
            raise HTTPException(status_code=503, detail="node registration source unavailable")
        profile = request.profile
        if request.snapshot.node_id != profile.node_id:
            raise HTTPException(status_code=422, detail="profile and snapshot nodeId must match")
        require_resource_operator(str(profile.owner_scope or ""))
        try:
            issued = plane.register_remote_node(
                profile, request.snapshot, registration_id=request.registration_id
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {
            "nodeId": issued.node_id,
            "credentialId": issued.credential_id,
            "ownerScope": issued.owner_scope,
            "secret": issued.secret,
            "signatureAlgorithm": "HMAC-SHA256-SHA256(secret)",
            "created": issued.created,
        }

    @router.post("/nodes/{node_id}/observation")
    async def post_remote_node_observation(
        node_id: str,
        request: RemoteNodeObservationRequest,
        raw_request: Request,
        node_credential_id: str | None = Header(default=None, alias="X-Node-Credential-Id"),
        node_timestamp: str | None = Header(default=None, alias="X-Node-Timestamp"),
        node_nonce: str | None = Header(default=None, alias="X-Node-Nonce"),
        node_signature: str | None = Header(default=None, alias="X-Node-Signature"),
    ):
        """Accept a signed remote node heartbeat and update the Node ledger."""
        plane = getattr(runtime, "resource_plane", None)
        if plane is None:
            raise HTTPException(status_code=503, detail="node observation source unavailable")
        if not all((node_credential_id, node_timestamp, node_nonce, node_signature)):
            raise HTTPException(status_code=401, detail="node authentication headers are required")
        try:
            timestamp = int(node_timestamp)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=401, detail="node request timestamp is invalid") from exc
        try:
            NodeRequestAuthenticator(plane).authenticate(
                node_id=node_id,
                credential_id=node_credential_id,
                method=raw_request.method,
                path=raw_request.url.path,
                timestamp=timestamp,
                nonce=node_nonce,
                signature=node_signature,
                body=await raw_request.body(),
            )
        except ResourceRequestNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ResourceRequestExpired as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        except ResourceRequestReplay as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ResourceRequestInvalid as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        try:
            health = plane.observe_node(
                node_id,
                observation_sequence=request.observation_sequence,
                cpu_utilization=request.cpu_utilization,
                gpu_utilization=request.gpu_utilization,
                available_memory_mb=request.available_memory_mb,
                queued_tasks=request.queued_tasks,
                latency_ms=request.latency_ms,
                observed_at=request.observed_at,
            )
            versioned = plane.node_snapshot(node_id)
            coordinator.notify_state_changed()
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="node not found") from exc
        except StaleResourceObservation as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "nodeId": node_id,
            "health": {
                "status": health.status.value,
                "lastHeartbeat": (
                    health.last_heartbeat.isoformat()
                    if health.last_heartbeat is not None
                    else None
                ),
                "consecutiveFailures": health.consecutive_failures,
            },
            "snapshot": versioned.snapshot.model_dump(by_alias=True, mode="json"),
            "snapshotVersion": versioned.version,
        }

    @router.post("/resources/{resource_id}/credential/rotate")
    async def rotate_remote_resource_credential(resource_id: str):
        """Rotate a remote resource credential and return the new secret once."""
        plane = getattr(runtime, "resource_plane", None)
        if plane is None:
            raise HTTPException(status_code=503, detail="resource credential source unavailable")
        try:
            profile = plane.runtime(resource_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="resource not found") from exc
        require_resource_operator(str(profile.owner_scope or ""))
        try:
            issued = plane.rotate_runtime_credential(resource_id)
        except KeyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {
            "resourceId": issued.resource_id,
            "credentialId": issued.credential_id,
            "ownerScope": issued.owner_scope,
            "secret": issued.secret,
            "signatureAlgorithm": "HMAC-SHA256-SHA256(secret)",
        }

    @router.post("/resources/{resource_id}/observation")
    async def post_remote_resource_observation(
        resource_id: str,
        request: RemoteResourceObservationRequest,
        raw_request: Request,
        resource_credential: str | None = Header(default=None, alias="X-Resource-Credential"),
        resource_timestamp: str | None = Header(default=None, alias="X-Resource-Timestamp"),
        resource_nonce: str | None = Header(default=None, alias="X-Resource-Nonce"),
        resource_signature: str | None = Header(default=None, alias="X-Resource-Signature"),
    ):
        """Accept a remote node's heartbeat plus its latest schedulable snapshot."""
        plane = getattr(runtime, "resource_plane", None)
        if plane is None:
            raise HTTPException(status_code=503, detail="resource observation source unavailable")
        if not all((resource_credential, resource_timestamp, resource_nonce, resource_signature)):
            raise HTTPException(status_code=401, detail="resource authentication headers are required")
        try:
            timestamp = int(resource_timestamp)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=401, detail="resource request timestamp is invalid") from exc
        try:
            ResourceRequestAuthenticator(plane).authenticate(
                resource_id=resource_id,
                credential_id=resource_credential,
                method=raw_request.method,
                path=raw_request.url.path,
                timestamp=timestamp,
                nonce=resource_nonce,
                signature=resource_signature,
                body=await raw_request.body(),
            )
        except ResourceRequestNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ResourceRequestExpired as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        except ResourceRequestReplay as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ResourceRequestInvalid as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        try:
            health = plane.observe_remote_runtime(
                resource_id,
                available_slots=request.available_slots,
                utilization=request.utilization,
                latency_ms=request.latency_ms,
                observed_at=request.observed_at,
                observation_sequence=request.observation_sequence,
            )
            versioned = plane.runtime_snapshot(resource_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="resource not found") from exc
        except StaleResourceObservation as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "resourceId": resource_id,
            "health": {
                "healthy": health.healthy,
                "reliability": health.reliability,
                "latencyMs": health.latency_ms,
                "lastHeartbeat": (
                    health.last_heartbeat.isoformat()
                    if health.last_heartbeat is not None
                    else None
                ),
            },
            "snapshot": versioned.snapshot.model_dump(by_alias=True, mode="json"),
            "snapshotVersion": versioned.version,
        }

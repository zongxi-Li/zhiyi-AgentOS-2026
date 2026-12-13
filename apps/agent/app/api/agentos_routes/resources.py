"""AgentOS resources endpoints."""

from __future__ import annotations

import asyncio
from typing import Any

from components.resource.catalog.contracts import CustomResourceRequest
from contracts.resource import (
    RuntimeKind,
)
from fastapi import (
    APIRouter,
    File,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from fastapi.responses import StreamingResponse
from runtime import ExecutionRuntime

from app.api.agentos_routes.projections import (
    _project_model_endpoint,
    _project_runtime_profile,
)
from app.api.agentos_routes.requests import (
    MarketplaceInstallRequest,
    ResourceEnabledRequest,
)
from app.security.internal_auth import current_trusted_user


def register_resources(
    router: APIRouter,
    runtime: ExecutionRuntime,
    *,
    load_content_run,
    require_resource_operator,
) -> None:
    @router.get("/resources")
    async def get_resources():
        """Return the ResourcePlane's runtime and model-endpoint catalog.

        This is a read-only system projection.  In particular, the persisted
        snapshot health is deliberately returned as-is: the API must not turn
        resource registration or scheduler eligibility into an ``online`` or
        ``healthy`` claim.
        """
        plane = getattr(runtime, "resource_plane", None)
        if plane is None:
            raise HTTPException(status_code=503, detail="resource query source unavailable")

        items: list[dict[str, Any]] = []
        current_agent_refs = {item.ref for item in runtime.agent_registry.registrations()}
        for profile in plane.runtimes():
            versioned = plane.runtime_snapshot(profile.runtime_id)
            health = plane.health_monitor.health(profile.runtime_id)
            health_status = (
                "online"
                if health.healthy
                else ("unknown" if health.last_heartbeat is None else "offline")
            )
            try:
                host_node = plane.node(profile.node_id)
            except KeyError:
                host_node = None
            # A previous epoch may still await lease/outcome reconciliation.
            # It cannot be presented as a current callable implementation.
            historical = (profile.kind is RuntimeKind.AGENT_INSTANCE
                          and profile.agent_registration not in current_agent_refs)
            if historical:
                continue
            items.append({
                "profile": _project_runtime_profile(profile, host_node),
                "snapshot": versioned.snapshot.model_dump(by_alias=True, mode="json"),
                "snapshotVersion": versioned.version,
                "health": {
                    "healthy": health.healthy,
                    "status": health_status,
                    "reliability": health.reliability,
                    "latencyMs": health.latency_ms,
                    "lastHeartbeat": (
                        health.last_heartbeat.isoformat()
                        if health.last_heartbeat is not None
                        else None
                    ),
                    "healthSource": type(plane.health_monitor.store).__name__,
                },
            })
        for endpoint in plane.model_endpoints():
            try:
                host_runtime = plane.runtime(endpoint.runtime_id) if endpoint.runtime_id else None
            except KeyError:
                host_runtime = None
            host_health = (
                plane.health_monitor.health(host_runtime.runtime_id)
                if host_runtime is not None else None
            )
            endpoint_status = (
                "online" if host_health is not None and host_health.healthy
                else ("offline" if host_health is not None and host_health.last_heartbeat is not None else "unknown")
            )
            if not endpoint.enabled or (host_runtime is not None and not host_runtime.enabled):
                endpoint_status = "offline"
            items.append({
                "profile": _project_model_endpoint(endpoint, host_runtime),
                "snapshot": {
                    "runtimeId": endpoint.endpoint_id,
                    "healthStatus": endpoint_status,
                    "availableSlots": 0 if endpoint.runtime_id else 1,
                    "utilization": 0.0,
                    "metrics": {},
                },
                "snapshotVersion": endpoint.version,
                "health": {
                    "healthy": endpoint_status == "online",
                    "status": endpoint_status,
                    "reliability": None,
                    "latencyMs": None,
                    "lastHeartbeat": None,
                    "healthSource": "model-endpoint-catalog",
                },
            })
        return {"items": items, "total": len(items)}

    def require_marketplace():
        marketplace = getattr(runtime, "marketplace_service", None)
        if marketplace is None:
            raise HTTPException(status_code=503, detail="resource marketplace unavailable")
        actor = current_trusted_user()
        if actor is None:
            raise HTTPException(status_code=401, detail="trusted user context required")
        owner_scope = str(actor.tenant_id or "local")
        return marketplace, owner_scope

    @router.get("/marketplace/catalog")
    async def list_marketplace_catalog():
        marketplace, _ = require_marketplace()
        return {
            "items": marketplace.public_catalog()
        }

    @router.get("/marketplace/installations")
    async def list_marketplace_installations():
        marketplace, owner_scope = require_marketplace()
        return {
            "items": [
                job.model_dump(by_alias=True, mode="json")
                for job in marketplace.list_installations(owner_scope)
            ]
        }

    @router.post("/marketplace/installations", status_code=status.HTTP_201_CREATED)
    async def install_marketplace_item(request: MarketplaceInstallRequest):
        marketplace, owner_scope = require_marketplace()
        require_resource_operator(owner_scope)
        try:
            job = await asyncio.to_thread(marketplace.install, catalog_id=request.catalog_id, owner_scope=owner_scope)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="marketplace item not found") from exc
        return job.model_dump(by_alias=True, mode="json")

    @router.post("/marketplace/installations/{job_id}/files")
    async def upload_marketplace_tool_file(job_id: str, file: UploadFile = File(...)):
        marketplace, owner_scope = require_marketplace()
        require_resource_operator(owner_scope)
        try:
            content = await file.read(20 * 1024 * 1024 + 1)
            return await asyncio.to_thread(marketplace.upload_tool_file, job_id, owner_scope=owner_scope, filename=file.filename, content=content)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="installation not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="file type, size or tool state invalid") from exc
        finally:
            await file.close()

    @router.post("/marketplace/installations/{job_id}/execute")
    async def execute_marketplace_tool(job_id: str, data: dict[str, Any]):
        marketplace, owner_scope = require_marketplace()
        require_resource_operator(owner_scope)
        try:
            return await asyncio.to_thread(marketplace.execute_tool, job_id, owner_scope=owner_scope, data=data)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="installation not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="tool input or state invalid") from exc

    @router.get("/marketplace/installations/{job_id}/files")
    async def download_marketplace_tool_file(job_id: str, path: str = Query(max_length=512)):
        marketplace, owner_scope = require_marketplace()
        require_resource_operator(owner_scope)
        try:
            content, name = await asyncio.to_thread(marketplace.download_tool_file, job_id, owner_scope=owner_scope, relative_path=path)
            return StreamingResponse(iter([content]), media_type="application/octet-stream", headers={"Content-Disposition": f'attachment; filename="{name}"', "X-Content-Type-Options": "nosniff"})
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="installation not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="output file or tool state invalid") from exc

    @router.post("/marketplace/custom-resources", status_code=status.HTTP_201_CREATED)
    async def register_marketplace_custom_resource(request: CustomResourceRequest):
        marketplace, owner_scope = require_marketplace()
        require_resource_operator(owner_scope)
        try:
            job = marketplace.register_custom(request, owner_scope=owner_scope)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return job.model_dump(by_alias=True, mode="json")

    @router.post("/marketplace/installations/{job_id}/stop")
    async def stop_marketplace_installation(job_id: str):
        marketplace, owner_scope = require_marketplace()
        require_resource_operator(owner_scope)
        try:
            job = await asyncio.to_thread(marketplace.stop, job_id, owner_scope=owner_scope)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="installation not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail="installation cannot be stopped") from exc
        return job.model_dump(by_alias=True, mode="json")

    @router.delete("/marketplace/installations/{job_id}")
    async def uninstall_marketplace_installation(job_id: str):
        marketplace, owner_scope = require_marketplace()
        require_resource_operator(owner_scope)
        try:
            job = await asyncio.to_thread(marketplace.uninstall, job_id, owner_scope=owner_scope)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="installation not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail="installation cannot be removed") from exc
        return job.model_dump(by_alias=True, mode="json")

    @router.get("/resources/{resource_id}/usage")
    async def get_resource_usage(resource_id: str, limit: int = Query(default=12, ge=1, le=50)):
        """Return the resource's most recent attempt bindings from the identity graph.

        Read-only join over ``execution_bindings``/``attempts``: the catalog only
        answers "which attempt used this resource, when, with which agent/model".
        Run lifecycle detail stays owned by the run surfaces.
        """
        plane = getattr(runtime, "resource_plane", None)
        if plane is None:
            raise HTTPException(status_code=503, detail="resource query source unavailable")
        try:
            plane.runtime(resource_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="resource not found") from exc
        repositories = getattr(runtime, "identity_lifecycle", None)
        repositories = getattr(repositories, "repositories", None) if repositories is not None else None
        binding_repository = getattr(repositories, "execution_bindings", None) if repositories is not None else None
        list_for_resource = getattr(binding_repository, "list_for_resource", None)
        if list_for_resource is None:
            raise HTTPException(status_code=503, detail="resource usage source unavailable")
        records = list_for_resource(resource_id, limit=limit)
        visible_runs: dict[str, bool] = {}
        visible_records = []
        for record in records:
            if record.run_id not in visible_runs:
                try:
                    load_content_run(record.run_id)
                    visible_runs[record.run_id] = True
                except HTTPException:
                    visible_runs[record.run_id] = False
            if visible_runs[record.run_id]:
                visible_records.append(record)
        return {
            "resourceId": resource_id,
            "items": [record.model_dump(by_alias=True, mode="json") for record in visible_records],
            "total": len(visible_records),
        }

    @router.get("/resources/{resource_id}/health-history")
    async def get_resource_health_history(resource_id: str, limit: int = Query(default=40, ge=1, le=200)):
        """Return the resource's persisted heartbeat/observation event history."""
        plane = getattr(runtime, "resource_plane", None)
        if plane is None:
            raise HTTPException(status_code=503, detail="resource query source unavailable")
        try:
            plane.runtime(resource_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="resource not found") from exc
        list_events = getattr(plane.health_monitor.store, "list_events", None)
        if list_events is None:
            raise HTTPException(status_code=503, detail="resource health history unavailable")
        events = list_events(resource_id, limit=limit)
        return {
            "resourceId": resource_id,
            "items": [
                {
                    "observedAt": (
                        event.updated_at.isoformat() if event.updated_at is not None else None
                    ),
                    "reliability": event.reliability,
                    "latencyMs": event.latency_ms,
                    "lastHeartbeat": (
                        event.last_heartbeat.isoformat()
                        if event.last_heartbeat is not None
                        else None
                    ),
                    "version": event.version,
                }
                for event in events
            ],
            "total": len(events),
        }

    @router.get("/resources/{resource_id}/credential")
    async def get_resource_credential(resource_id: str):
        """Return credential metadata only (id + age); never the secret material."""
        plane = getattr(runtime, "resource_plane", None)
        if plane is None:
            raise HTTPException(status_code=503, detail="resource credential source unavailable")
        try:
            plane.runtime(resource_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="resource not found") from exc
        try:
            record = plane.runtime_credential(resource_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="resource credential not found") from exc
        return {
            "resourceId": record.resource_id,
            "credentialId": record.credential_id,
            "createdAt": record.created_at.isoformat(),
        }

    @router.post("/resources/{resource_id}/enabled")
    async def set_resource_enabled(resource_id: str, request: ResourceEnabledRequest):
        """Toggle the resource's scheduling switch in the catalog and agent ledger."""
        plane = getattr(runtime, "resource_plane", None)
        if plane is None:
            raise HTTPException(status_code=503, detail="resource mutation source unavailable")
        try:
            profile = plane.runtime(resource_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="resource not found") from exc
        # 启停是本地调度管理动作，不涉及凭据签发：任何已认证用户可操作；
        # 凭据类动作（rotate/register）仍保持 operator 门槛。
        actor = current_trusted_user()
        if actor is None:
            raise HTTPException(status_code=401, detail="trusted user context required")
        if actor.tenant_id and actor.tenant_id != profile.owner_scope:
            raise HTTPException(status_code=403, detail="resource owner scope does not match operator tenant")
        try:
            updated = plane.set_runtime_enabled(resource_id, enabled=request.enabled)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="resource not found") from exc
        return {
            "resourceId": updated.runtime_id,
            "enabled": updated.enabled,
            "agentLedgerSynced": False,
        }

    @router.post("/resources/{resource_id}/probe")
    async def probe_resource(resource_id: str):
        """Actively refresh the wired local runtime's health projection on demand."""
        plane = getattr(runtime, "resource_plane", None)
        if plane is None:
            raise HTTPException(status_code=503, detail="resource probe source unavailable")
        if current_trusted_user() is None:
            raise HTTPException(status_code=401, detail="trusted user context required")
        local_resource = getattr(runtime, "local_runtime_resource", None)
        transport = getattr(runtime, "local_runtime_transport", None)
        projector = getattr(runtime, "local_runtime_health_projector", None)
        wired_profile = getattr(local_resource, "profile", None)
        wired_id = str(getattr(wired_profile, "runtime_id", "") or "")
        if not wired_id or resource_id != wired_id or transport is None or projector is None:
            raise HTTPException(
                status_code=409,
                detail="active probe is only supported for the wired local runtime resource",
            )
        healthy = await projector.refresh(transport)
        health = plane.health_monitor.health(resource_id)
        return {
            "resourceId": resource_id,
            "healthy": healthy,
            "reliability": health.reliability,
            "latencyMs": health.latency_ms,
            "lastHeartbeat": (
                health.last_heartbeat.isoformat() if health.last_heartbeat is not None else None
            ),
        }

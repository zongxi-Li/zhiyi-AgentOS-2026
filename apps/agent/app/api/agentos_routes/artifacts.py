"""AgentOS artifacts endpoints."""

from __future__ import annotations

import hashlib
import logging
from sqlite3 import Error as SQLiteError
from tempfile import SpooledTemporaryFile
from typing import Any

from contracts.content import ContentKind
from fastapi import (
    APIRouter,
    HTTPException,
    Query,
)
from runtime import ExecutionRuntime

from app.api.agentos_routes.projections import (
    _context_pack_summary,
    _redact,
    _state,
)

logger = logging.getLogger(__name__)


def register_artifacts(
    router: APIRouter,
    runtime: ExecutionRuntime,
    *,
    identity_queries,
    identity_repositories,
    load_content_run,
    load_run,
    project_identity_artifact,
    require_manifest_access,
    require_mission_owner_access,
    require_run_access,
):
    @router.get("/runs/{run_id}/outputs/{output_ref}")
    def get_output(run_id: str, output_ref: str):
        # An output may contain the same artifact body. Recheck the Workflow
        # record through the read-only cache: a lagging Identity projection must
        # not hide deletion or downgrade a frozen Mission's read authority.
        run = load_content_run(run_id)
        identity_run = (
            identity_repositories.runs.get(run_id)
            if identity_repositories is not None
            else None
        )
        if identity_run is not None:
            require_run_access(run_id)
        else:
            allowed = set((_state(run).get("outputRefs") or {}).values())
            if output_ref not in allowed:
                raise HTTPException(status_code=404, detail="output not found")
        try:
            content = runtime.execution_value_store.get_output(run_id=run_id, output_ref=output_ref)
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=404, detail="output not found") from exc
        return {"runId": run_id, "outputRef": output_ref, "content": content}

    @router.get("/runs/{run_id}/context-packs")
    async def list_context_packs(run_id: str):
        # ContextPack bodies live in the run-scoped execution value store. Read
        # only the references belonging to this run, then return bounded
        # metadata so the Inspector can explain the context flow without
        # exposing the complete model input body.
        identity_run = (
            identity_repositories.runs.get(run_id)
            if identity_repositories is not None
            else None
        )
        if identity_run is not None:
            require_mission_owner_access(identity_run.mission_id)
            metadata = dict(identity_run.metadata or {})
            projection = dict(metadata.get("executionProjection") or {})
            raw_refs = projection.get("contextRefs") or {}
        else:
            run = load_run(run_id, readonly=True)
            raw_refs = _state(run).get("contextRefs") or {}

        refs = raw_refs if isinstance(raw_refs, dict) else {}
        items: list[dict[str, Any]] = []
        for step_id, context_ref in refs.items():
            if not isinstance(context_ref, str) or not context_ref:
                continue
            try:
                payload = runtime.execution_value_store.get_context_pack(
                    run_id=run_id,
                    context_ref=context_ref,
                )
            except (KeyError, ValueError):
                payload = None
            items.append(_context_pack_summary(str(step_id), context_ref, payload))

        # Failed attempts own an input snapshot before they can publish any
        # graph output. Read that explicit WAL address through its dedicated
        # validator; ordinary output access still requires a committed result.
        seen = {item["contextRef"] for item in items}
        store = runtime.execution_value_store
        executions = getattr(store, "list_node_executions", lambda **_: ())
        for execution in executions(run_id=run_id):
            if execution.phase.value == "committed":
                continue
            context_ref = execution.artifact_refs.get("context")
            if not context_ref or context_ref in seen:
                continue
            try:
                payload = store.get_node_input_context(run_id=run_id, operation_id=execution.operation_id)
            except (KeyError, ValueError):
                payload = None
            summary = _context_pack_summary(execution.step_id, context_ref, payload)
            summary.update(operationId=execution.operation_id, attemptId=execution.attempt_id,
                executionPhase=execution.phase.value, snapshotKind="execution_input")
            items.append(summary)
            seen.add(context_ref)

        return {"runId": run_id, "items": items, "total": len(items)}

    @router.get("/runs/{run_id}/artifacts")
    async def list_artifacts(run_id: str):
        content_run = load_content_run(run_id)
        if identity_repositories is not None:
            identity_run = identity_repositories.runs.get(run_id)
            if identity_run is not None:
                details = identity_queries.artifacts_for_run(run_id)
                if (details or identity_repositories.run_artifact_bindings.list_for_run(run_id)
                        or (content_run.review_mode == 'human_in_loop' and content_run.execution_state.get('planningCommitRequired'))):
                    items = [project_identity_artifact(item) for item in details]
                    return {"runId": run_id, "items": items, "total": len(items)}
        items = runtime.content_manifest_store.list_manifests(
            owner_type="run", owner_id=run_id, kind=ContentKind.ARTIFACT
        )
        return {
            "runId": run_id,
            "items": [item.model_dump(by_alias=True, mode="json") for item in items],
            "total": len(items),
        }

    @router.get("/runs/{run_id}/artifacts/{manifest_id}")
    async def get_artifact(run_id: str, manifest_id: str):
        load_content_run(run_id)
        if identity_repositories is not None:
            identity_run = identity_repositories.runs.get(run_id)
            if identity_run is not None:
                for detail in identity_queries.artifacts_for_run(run_id):
                    if manifest_id in {detail.artifact.artifact_id, detail.artifact.content_ref}:
                        return project_identity_artifact(detail)
        manifest = require_manifest_access(manifest_id)
        if manifest.owner_type != "run" or manifest.owner_id != run_id or manifest.kind is not ContentKind.ARTIFACT:
            raise HTTPException(status_code=404, detail="artifact not found")
        return manifest.model_dump(by_alias=True, mode="json")

    @router.get("/runs/{run_id}/artifacts/{manifest_id}/fragments")
    async def get_artifact_fragments(
        run_id: str,
        manifest_id: str,
        cursor: str | None = None,
        page_size: int = Query(default=20, alias="pageSize", ge=1, le=200),
    ):
        manifest = await get_artifact(run_id, manifest_id)
        try:
            page, next_cursor = runtime.content_manifest_store.read_page(
                manifest["manifestId"], cursor=cursor, page_size=page_size
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        # Page readers must reject corrupt bytes as well as complete downloads.
        if not manifest.get("sealed") or any(
            hashlib.sha256(payload).hexdigest() != ref.checksum or len(payload) != ref.byte_length
            for ref, payload in page
        ):
            raise HTTPException(status_code=503, detail="Artifact content integrity unavailable")
        return {
            "manifest": manifest,
            "items": [
                {
                    **ref.model_dump(by_alias=True, mode="json"),
                    "content": payload.decode("utf-8", errors="replace"),
                }
                for ref, payload in page
            ],
            "nextCursor": next_cursor,
        }

    return get_artifact


def register_artifact_downloads(router: APIRouter, runtime: ExecutionRuntime, *, get_artifact, load_run) -> None:
    @router.get("/runs/{run_id}/artifacts/{manifest_id}/download")
    async def download_artifact(run_id: str, manifest_id: str):
        from fastapi.responses import StreamingResponse
        from starlette.background import BackgroundTask

        manifest = await get_artifact(run_id, manifest_id)
        # The store validates the aggregate checksum at the END of assembly.
        # Verify a bounded-memory snapshot before sending HTTP 200/any bytes;
        # otherwise a late generator failure already exposed corrupt content.
        verified = SpooledTemporaryFile(max_size=1024 * 1024, mode="w+b")
        try:
            for chunk in runtime.content_manifest_store.stream_assembly(manifest["manifestId"]):
                verified.write(chunk)
            if verified.tell() != manifest["byteLength"]:
                raise ValueError("artifact length mismatch")
            verified.seek(0)
        except (KeyError, ValueError, TypeError, OSError, SQLiteError) as exc:
            verified.close()
            raise HTTPException(status_code=503, detail="Artifact content integrity unavailable") from exc

        def verified_chunks():
            try:
                while chunk := verified.read(64 * 1024):
                    yield chunk
            finally:
                verified.close()

        return StreamingResponse(
            verified_chunks(),
            media_type=manifest["mediaType"],
            headers={"Content-Disposition": f'attachment; filename="{manifest_id}.md"',
                     "Content-Length": str(manifest["byteLength"])},
            background=BackgroundTask(verified.close),
        )

    @router.get("/runs/{run_id}/legacy-outputs")
    async def get_legacy_outputs(run_id: str):
        run = load_run(run_id)
        if _state(run).get("outputRefs"):
            raise HTTPException(status_code=404, detail="legacy outputs not found")
        items = [
            {
                "stepId": step.step_id,
                "name": step.name,
                "status": step.status.value,
                "content": dict(step.output),
            }
            for step in run.steps
            if isinstance(step.output, dict) and step.output
        ]
        if not items:
            raise HTTPException(status_code=404, detail="legacy outputs not found")
        return {"runId": run_id, "items": items}

    @router.get("/runs/{run_id}/trace")
    def get_trace(run_id: str, view: str | None = Query(default=None, pattern="^workspace$")):
        run = load_run(run_id, readonly=True)
        exported = runtime.trace_store.export_json(run, workspace=True) if view == "workspace" else runtime.trace_store.export_json(run)
        exported["events"] = [_redact(item) for item in exported.get("events", [])]
        return exported

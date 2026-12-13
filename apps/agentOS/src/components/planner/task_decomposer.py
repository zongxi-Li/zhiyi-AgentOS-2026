"""Versioned semantic task decomposition without introducing another runtime."""

from __future__ import annotations

import json
import re
from time import monotonic
from copy import deepcopy
from collections.abc import Mapping
from typing import Any, Callable, get_args
from pydantic import ValidationError
from pydantic_core import ErrorType
from adapters.model.prompt_runtime import planner_prompt_metadata, schema_hash, serialize_planning_request
from adapters.model.protocols import StructuredGenerationError

from contracts.planning import (
    PlannedTask,
    SemanticTaskRelationType,
    TaskPlan,
    TaskPlanRelation,
    VerificationLoopPolicy,
    WorksetSpec,
)
from contracts.artifacts import (
    FINAL_SYNTHESIS_LOGICAL_ROLE,
    FINAL_SYNTHESIS_ROLES,
    canonicalize_final_synthesis_nodes,
)
from components.planner.topology import (
    REPAIR_PATCH_SCHEMA, EdgeMutationPolicy, EdgeOrigin, TaskPlanTopologyCompiler, TopologyCompileError,
    TopologyConflictCode, TopologyEdge,
    apply_repair_patch, conflict_context, is_model_repair_eligible,
    validate_task_plan_for_execution,
    failed_topology_audit, successful_topology_audit,
)
from components.planner.topology.validator import validate_relation_endpoints
from support.capabilities import CapabilityCatalog
from contracts.acg.semantic_profile import TaskSemanticProfile

from .complexity import (
    PLANNING_BUDGETS, PLANNING_MODEL_TIMEOUT_SECONDS, call_planning_model,
    PLANNING_TOTAL_TIMEOUT_SECONDS, PLANNING_WATCHDOG_SECONDS,
    transport_error_code,
)
from .intent_analyzer import IntentLLM


TASK_DECOMPOSITION_PROMPT_VERSION = "task-decomposition.v13"
TASK_PLAN_MAX_REPAIRS = None  # Legacy import; validation corrections have no count ceiling.
INITIAL_DAG_CONTRACT = (
    "INITIAL DAG CONTRACT: this Run's formal initial graph materializer accepts a DAG only. "
    "controlPolicies MUST be []. Do not create verification_loop, backward edges or control nodes. "
    "Preserve all requested checks, correction requirements and acceptance criteria. "
    "Represent the current check/correction/recheck work as forward-dependent tasks. "
    "A correction changes the candidate and must be independently checked again before final synthesis. "
    "The runtime can add supplemental work from real remaining evidence gaps after review. "
    "Stop only when acceptance passes, external input is needed, or the semantic state cannot progress. "
    "Never silently remove a user requirement or invent successful verification."
)
_DAG_ONLY_STRATEGIES = frozenset({"initial_commit_candidate", "workspace_evidence_planning"})
_WORKSPACE_CAPABILITIES = {
    "information_retrieval": "information_extraction",
    "evidence_analysis": "analysis",
    "comparative_analysis": "analysis",
}


def _dag_contract(strategy: str) -> str:
    if strategy == "workspace_evidence_planning":
        return ("FORMAL WORKSPACE DAG CONTRACT: graph revision and safe-cut accept a DAG only. "
            "controlPolicies MUST be []. Preserve checks, corrections and acceptance criteria as forward "
            "tasks. Runtime review adds local acquisition/correction/review nodes from actual gaps until "
            "acceptance; do not encode a backward edge or a control loop. "
            "Declare only the remaining tasks. Every relation endpoint and parentKey must use an exact key "
            "declared in this candidate's tasks. Completed discovery tasks are evidence context. "
            "Cite their committed evidence where relevant. Runtime connects the completed discovery prefix "
            "to the candidate's entry tasks. Use information_extraction with logicalRole workspace_acquisition "
            "for reading workspace files and directories. Cite the observed relative paths in the findings; "
            "the runtime attaches the corresponding tool records. For reasoning over those files use analysis. "
            "The evidence source defaults to workspace. Set evidenceSource to external only on separate knowledge-base "
            "or web research and analysis that the caller requests from those sources.")
    return INITIAL_DAG_CONTRACT

_SCHEMA = {
    "type": "object",
    "properties": {
        "tasks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "parentKey": {"type": ["string", "null"]},
                    "title": {"type": "string"},
                    "objective": {"type": "string"},
                    "capabilityId": {"type": "string"},
                    "constraints": {"type": "array", "items": {"type": "object"}},
                    "acceptanceCriteria": {"type": "array", "items": {"type": "string"}},
                    "sourceRefs": {"type": "array", "items": {"type": "string"}},
                    "decompositionRationale": {"type": "string"},
                    "logicalRole": {"type": "string"},
                    "evidenceSource": {"type": "string", "enum": ["workspace", "external"]},
                    "workset": {
                        "type": ["object", "null"],
                        "properties": {
                            "sourceManifestRefs": {"type": "array", "items": {"type": "string"}, "description": "Only existing material_manifest refs from planningRequest.sourceRegistry. Never constraint refs, expected_artifact refs, task keys or future outputs. Omit workset when no registered material exists."},
                            "unitKind": {"type": "string", "enum": ["chunk", "section", "item"]},
                            "cursorStrategy": {"type": "string"},
                            "packingPolicy": {"type": "string", "enum": ["api_capacity"]},
                            "parallelismPolicy": {"type": "string"},
                            "estimatedUnitCount": {"type": ["integer", "null"]},
                        },
                        "required": ["sourceManifestRefs"],
                    },
                },
                "required": [
                    "key", "title", "objective", "capabilityId",
                    "acceptanceCriteria", "sourceRefs", "decompositionRationale",
                ],
            },
        },
        "relations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "sourceKey": {
                        "type": "string",
                        "description": "For depends_on, the prerequisite task executed first.",
                    },
                    "targetKey": {
                        "type": "string",
                        "description": "For depends_on, the dependent task executed afterward.",
                    },
                    "relationType": {"type": "string", "enum": ["depends_on", "parent"]},
                },
                "required": ["sourceKey", "targetKey", "relationType"],
            },
        },
        "controlPolicies": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": ["verification_loop"]},
                    "bodyEntryKey": {"type": "string"},
                    "bodyExitKey": {"type": "string"},
                    "conditionSourceKey": {"type": "string"},
                    "statusPointer": {"type": "string"},
                    "repeatValues": {"type": "array", "items": {"type": "string"}},
                    "maxRevisions": {"type": ["integer", "null"], "minimum": 0},
                    "onExhausted": {"type": "string", "enum": ["human_review", "fail"]},
                },
                "required": [
                    "type", "bodyEntryKey", "bodyExitKey", "conditionSourceKey",
                    "statusPointer", "repeatValues", "maxRevisions", "onExhausted",
                ],
            },
        },
        "budgetRationale": {"type": "string"},
    },
    "required": ["tasks", "relations"],
}


_VALIDATION_CODES = frozenset(get_args(ErrorType)) | frozenset(code.value for code in TopologyConflictCode) | frozenset({
    "tasks_required", "task_object_required", "business_objective_required",
    "acceptance_criteria_required", "unknown_capability", "unique_task_key",
    "initial_dag_required", "registered_material_required", "source_coverage_required",
    "source_assignments_required", "source_assignment_object_required", "source_assignment_invalid", "source_assignment_coverage",
    "topology_patch_invalid", "relation_object_required",
    "task_key_required", "frozen_task_count", "constraint_array_required", "constraint_item_invalid",
    "MODEL_OUTPUT_INVALID_JSON", "MODEL_OUTPUT_SCHEMA_INVALID", "unclassified_validation_error",
    "input_source_missing", "input_source_not_step", "input_dependency_missing",
})
_VALIDATION_FIELDS = frozenset("tasks nodes relations controlPolicies key parentKey title objective capabilityId capabilityRequirements acceptanceCriteria sourceRefs decompositionRationale logicalRole workset sourceManifestRefs unitKind cursorStrategy packingPolicy parallelismPolicy estimatedUnitCount constraints type sourceKey targetKey relationType bodyEntryKey bodyExitKey conditionSourceKey statusPointer repeatValues maxRevisions onExhausted expectedArtifacts metadata missionId planVersion assignments sourceRef taskKey rationale operations relationIndex observationId action reason taskPlanPatch basePlanVersion addNodes retireKeys replaceKeys removeRelations waitFor question kind nodeId stepId requirementId notBefore expiresAt prompt choices".split())
_VALIDATION_FIELDS |= frozenset("primaryGoal requiredCapabilities estimatedComplexity evidenceScope webExtraction workspaceObservations workspaceScopeOrigin workspaceScope requirements path operation recursive excludePaths".split())
_VALIDATION_FIELDS |= frozenset(("inputSpec", "from"))
_VALIDATION_FIELDS |= frozenset(re.sub(r"(?<!^)(?=[A-Z])", "_", key).lower() for key in _VALIDATION_FIELDS)
_VALIDATION_STAGE = re.compile(r"(?:validation|sources|intent_profile|formal_intent|formal_decomposition|decompose|repair|repair_coverage|runtime_decision(?:\.repair)?|outline(?:\.repair)?|detail(?::[1-9][0-9]{0,5})?(?:\.repair)?|relations(?:\.(?:repair|cycle-repair|initial-dag-repair))?)(?::[1-9][0-9]{0,5})?\Z")


def safe_validation_failures(value: object) -> list[dict[str, Any]]:
    """Keep only bounded rule names and schema locations, never model values/messages."""
    if not isinstance(value, (list, tuple)):
        return []
    result = []
    for item in value[:32]:
        if not isinstance(item, Mapping):
            continue
        stage = item.get("stage")
        path = item.get("fieldPath")
        code = item.get("code")
        failure = {
            "stage": stage if isinstance(stage, str) and _VALIDATION_STAGE.fullmatch(stage) else "validation",
            "code": code if isinstance(code, str) and code in _VALIDATION_CODES else "unclassified_validation_error",
            "fieldPath": [
                part if (type(part) is int and 0 <= part <= 1_000_000)
                or (isinstance(part, str) and part in _VALIDATION_FIELDS) else "?"
                for part in path[:12]
            ] if isinstance(path, (list, tuple)) else [],
        }
        call_key = item.get("callKey")
        if isinstance(call_key, str) and _VALIDATION_STAGE.fullmatch(call_key):
            failure["callKey"] = call_key
        result.append(failure)
    return result


def planning_validation_failures(
    exc: BaseException, *, stage: str = "validation", call_key: str | None = None,
) -> list[dict[str, Any]]:
    current, seen, prefix = exc, set(), ()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        metadata = getattr(current, "metadata", None)
        if isinstance(metadata, Mapping) and metadata.get("validationFailures"):
            return safe_validation_failures(metadata["validationFailures"])
        if isinstance(current, ValidationError):
            issues = [{"code": item["type"], "fieldPath": (*prefix, *item["loc"])}
                      for item in current.errors(include_input=False, include_context=False, include_url=False)]
        elif getattr(current, "validation_code", None):
            issues = [{"code": current.validation_code, "fieldPath": (*prefix, *current.field_path)}]
        elif isinstance(current, TopologyCompileError):
            issues = [{"code": current.conflict.code.value, "fieldPath": path}
                      for path in (current.conflict.field_paths or (("relations",),))]
        elif isinstance(getattr(current, "code", None), str) and current.code in _VALIDATION_CODES:
            issues = [{"code": current.code, "fieldPath": []}]
        else:
            prefix = (*prefix, *getattr(current, "field_path", ()))
            current = current.__cause__
            continue
        return safe_validation_failures([{**issue, "stage": stage, "callKey": call_key} for issue in issues])
    if transport_error_code(exc):
        return []
    return safe_validation_failures([{"stage": stage, "callKey": call_key,
                                      "code": "unclassified_validation_error", "fieldPath": prefix}])


class TaskDecompositionError(ValueError):
    def __init__(self, message: str, *, cause_code: str | None = None, metadata: dict[str, Any] | None = None,
                 validation_code: str | None = None, field_path: tuple[str | int, ...] = ()) -> None:
        super().__init__(message)
        self.cause_code = cause_code
        self.metadata = dict(metadata or {})
        self.validation_code = validation_code
        self.field_path = field_path


class TaskDecomposer:
    def __init__(
        self,
        capability_catalog: CapabilityCatalog,
        llm: IntentLLM | None,
        model_timeout_seconds: float | None = None,
        progress_callback: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.capability_catalog = capability_catalog
        self.llm = llm
        self.model_timeout_seconds = float(
            model_timeout_seconds or PLANNING_MODEL_TIMEOUT_SECONDS
        )
        if self.model_timeout_seconds <= 0:
            raise ValueError("model_timeout_seconds must be positive")
        self.last_audit: dict[str, Any] = {}
        self.progress_callback = progress_callback

    def _publish_draft(
        self,
        *,
        stage: str,
        outline: list[dict[str, Any]],
        detailed_tasks: list[dict[str, Any]] | None = None,
        relations: list[dict[str, Any]] | None = None,
    ) -> None:
        """Publish a bounded, validated semantic graph preview, never hidden reasoning."""
        if not self.progress_callback:
            return
        detailed_by_key = {
            str(item.get("key") or ""): item
            for item in (detailed_tasks or [])
            if isinstance(item, dict)
        }
        nodes = []
        for item in outline[:100]:
            key = str(item.get("key") or "")
            detail = detailed_by_key.get(key)
            nodes.append({
                "key": key,
                "title": str(item.get("title") or key)[:200],
                "capabilityId": str(item.get("capabilityId") or "")[:120],
                "status": "detailed" if detail is not None else "outlined",
                # decompositionRationale is an explicit answer field, not the
                # provider's private chain-of-thought.
                "rationale": str((detail or {}).get("decompositionRationale") or "")[:500],
            })
        safe_edges = [
            {
                "sourceKey": str(item.get("sourceKey") or "")[:160],
                "targetKey": str(item.get("targetKey") or "")[:160],
                "relationType": str(item.get("relationType") or "depends_on")[:40],
            }
            for item in (relations or [])[:300]
            if isinstance(item, dict)
        ]
        self.progress_callback({
            "eventType": "planner.draft.updated",
            "stage": stage,
            "nodes": nodes,
            "edges": safe_edges,
            "persistTrace": False,
        })

    def _call_llm(
        self,
        *,
        stage: str,
        prompt: str,
        schema: dict,
        call_key: str | None = None,
        planning_deadline: float | None = None,
        run_id: str | None = None,
        **kwargs,
    ) -> Any:
        """Delegate timeout budgets and transport retries to the shared model caller."""
        self.last_audit["lastStage"] = stage
        self.last_audit["lastCallKey"] = call_key or stage
        if kwargs.get("prompt_version"):
            self.last_audit["promptVersion"] = kwargs["prompt_version"]

        def progress(event):
            if event.get("eventType") == "planner.stage.started" and self.last_audit.get("validationFailures"):
                event = {**event, "validationFailures": safe_validation_failures(self.last_audit["validationFailures"])}
            self.progress_callback(event)

        return call_planning_model(
            self.llm, stage=stage, prompt=prompt, schema=schema,
            audit=self.last_audit, model_timeout_seconds=self.model_timeout_seconds,
            progress_callback=progress if self.progress_callback else None, call_key=call_key,
            planning_deadline=planning_deadline, run_id=run_id, **kwargs,
        )

    def _record_validation_failure(self, exc: BaseException) -> None:
        if transport_error_code(exc):
            return
        failures = planning_validation_failures(
            exc, stage=self.last_audit.get("lastStage", "validation"),
            call_key=self.last_audit.get("lastCallKey"),
        )
        recorded = self.last_audit.setdefault("validationFailures", [])
        for failure in failures:
            if not recorded or recorded[-1] != failure:
                recorded.append(failure)
        self.last_audit["validationFailures"] = recorded[-32:]

    @staticmethod
    def _repair_call_key(base: str, attempt: int) -> str:
        return base if attempt == 1 else f"{base}:{attempt}"

    def _repair_feedback(self, error: Exception, previous: Any, attempt: int, *, label: str) -> str:
        issues = planning_validation_failures(
            error, stage=self.last_audit.get("lastStage", "validation"),
            call_key=self.last_audit.get("lastCallKey"),
        )
        return (
            f"\nValidation correction {attempt}. "
            "Correct the latest validation errors while preserving unaffected task identities and requirements. "
            "Return only the JSON required by the supplied schema.\n"
            f"Latest validation issues: {json.dumps(issues, ensure_ascii=False)}\n"
            f"Validation detail: {error}\n"
            f"Previous invalid {label} JSON: {json.dumps(previous, ensure_ascii=False, default=str)}"
        )

    def _generate_validated(
        self, *, stage: str, prompt: str, schema: dict, validate: Callable[[Any], Any],
        reasoning_effort: str | None, planning_deadline: float | None, run_id: str | None,
        call_key: str | None = None, repair: Callable | None = None,
    ) -> tuple[Any, Any]:
        """Generate one unit, correcting until valid or semantic state repeats.

        Network retries remain owned by call_planning_model. A failed patch leaves
        the current plan and its compiler conflict intact for the next correction.
        """
        current = None
        validation_error = latest_error = None
        key = call_key or stage
        repair_stage = "repair" if stage == "decompose" else f"{stage}.repair"
        version = TASK_DECOMPOSITION_PROMPT_VERSION + ("" if stage == "decompose" else f".{stage}")
        failed_states = set()
        attempt = 0
        while True:
            generated = False
            try:
                if attempt and repair is not None:
                    candidate = repair(current, validation_error, attempt, latest_error)
                else:
                    candidate = self._call_llm(
                        stage=repair_stage if attempt else stage,
                        prompt=prompt + self._repair_feedback(
                            latest_error, current, attempt,
                            label="TaskPlan" if stage == "decompose" else stage,
                        ) if attempt else prompt,
                        schema=schema, reasoning_effort=reasoning_effort,
                        prompt_version=f"{version}.repair{attempt}" if attempt else version,
                        call_key=self._repair_call_key(repair_stage if stage == "decompose" else f"{key}.repair", attempt) if attempt else key,
                        planning_deadline=planning_deadline, run_id=run_id,
                    )
                current, generated = candidate, True
                self._capture_model_audit(current)
                return current, validate(current)
            except Exception as exc:
                if transport_error_code(exc):
                    raise
                if isinstance(exc, StructuredGenerationError) and exc.code not in {
                    "MODEL_OUTPUT_INVALID_JSON", "MODEL_OUTPUT_SCHEMA_INVALID",
                }:
                    raise
                if not isinstance(exc, (ValueError, KeyError, TypeError, StructuredGenerationError)):
                    raise
                self._record_validation_failure(exc)
                state = schema_hash({"candidate": current, "errorType": type(exc).__name__, "error": str(exc)})
                if state in failed_states or (
                    isinstance(exc, TopologyCompileError) and not is_model_repair_eligible(exc.conflict)):
                    raise
                failed_states.add(state)
                if generated or validation_error is None:
                    validation_error = exc
                latest_error = exc
                attempt += 1

    def _repair_task_plan(
        self, raw, validation_error, attempt, latest_error, *, profile, strategy,
        prompt, schema, reasoning_effort, planning_deadline, run_id, frozen_tasks=None,
    ):
        payload = raw.get("data", raw) if isinstance(raw, dict) else {}
        feedback = self._repair_feedback(latest_error, payload, attempt, label="TaskPlan")
        common = dict(reasoning_effort=reasoning_effort, planning_deadline=planning_deadline, run_id=run_id)
        frozen_keys = tuple(
            str(item.get("key") or "").strip()
            for item in (frozen_tasks if frozen_tasks is not None else payload.get("tasks", []))
            if isinstance(item, dict) and str(item.get("key") or "").strip()
        )
        key_contract = (
            "\nFrozen task keys (the only legal relation endpoints): "
            + json.dumps(frozen_keys, ensure_ascii=False)
            + ". Never invent, restore or rename a task key. If no safe relation correction is possible, "
            "return an empty relation patch/list and preserve the frozen tasks.\n"
        ) if frozen_keys else ""
        if isinstance(validation_error, TopologyCompileError):
            conflict = conflict_context(validation_error.conflict)
            endpoint_error = validation_error.conflict.code == TopologyConflictCode.UNKNOWN_TASK_REFERENCE
            repair_instruction = (
                "The compiler found a relation endpoint that is not one of the frozen task keys. "
                "Use the listed originalRelationIndex to replace that relation with exact existing task keys, "
                "or remove it if no valid prerequisite relation is justified. Preserve every other valid edge; "
                "do not invent, rename, or rewrite tasks.\n"
                if endpoint_error
                else "Return patch operations only. Never change frozen tasks, capability requirements, "
                     "source identities, or catalog edges. Use originalRelationIndex.\n"
            )
            patch = self._call_llm(
                stage="relations.repair",
                prompt="Patch only the model relation/control proposal using this compiler conflict.\n"
                + f"Frozen Tasks: {json.dumps(payload.get('tasks', []), ensure_ascii=False)}\n"
                + f"Current model relations: {json.dumps(payload.get('relations', []), ensure_ascii=False)}\n"
                + f"Current control policies: {json.dumps(payload.get('controlPolicies', []), ensure_ascii=False)}\n"
                + key_contract
                + f"Structured conflict: {json.dumps(conflict, ensure_ascii=False)}\n"
                + repair_instruction
                + (_dag_contract(strategy) if strategy in _DAG_ONLY_STRATEGIES else
                   "Express feedback with add_verification_loop when an acceptance-driven loop is needed.")
                + feedback,
                schema=REPAIR_PATCH_SCHEMA,
                prompt_version=f"{TASK_DECOMPOSITION_PROMPT_VERSION}.relations.cycle-repair{attempt}",
                call_key=self._repair_call_key("relations.cycle-repair", attempt), **common,
            )
            patch_payload = patch.get("data", patch)
            if not isinstance(patch_payload, dict) or not isinstance(patch_payload.get("operations"), list) or any(
                not isinstance(operation, dict) for operation in patch_payload["operations"]
            ):
                raise TaskDecompositionError("repair patch operations must be an array of objects",
                    validation_code="topology_patch_invalid", field_path=("operations",))
            if endpoint_error:
                invalid_indices = {edge.original_relation_index for edge in validation_error.conflict.repairable_edges}
                corrected = set()
                for index, operation in enumerate(patch_payload["operations"]):
                    relation_index = operation.get("relationIndex")
                    if (operation.get("op") not in ("remove_relation", "replace_relation")
                            or type(relation_index) is not int or relation_index not in invalid_indices
                            or relation_index in corrected):
                        raise TaskDecompositionError(
                            "endpoint repair can only replace or remove each flagged relation once",
                            validation_code="topology_patch_invalid", field_path=("operations", index))
                    corrected.add(relation_index)
            try:
                relations, policies = apply_repair_patch(
                    relations=list(payload.get("relations", [])), control_policies=list(payload.get("controlPolicies", [])),
                    patch=patch_payload, task_keys={str(item.get("key")) for item in payload.get("tasks", [])},
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise TaskDecompositionError(str(exc), validation_code="topology_patch_invalid", field_path=("operations",)) from exc
            self.last_audit["topology"] = {
                "compile1Conflict": conflict, "repairPatch": patch_payload,
                "repairAttempts": attempt,
            }
            return {**payload, "relations": relations, "controlPolicies": policies}
        missing_refs = self._coverage_gap_refs(validation_error)
        if missing_refs and raw is not None:
            return self._repair_source_ref_coverage(
                raw=raw, profile=profile, missing_refs=missing_refs,
                repair_attempt=attempt, validation_error=latest_error, **common,
            )
        if frozen_tasks is not None:
            repaired = self._call_llm(
                stage="relations.repair", prompt=prompt + "\nKeep frozen tasks unchanged." + key_contract + feedback,
                schema=schema, prompt_version=f"{TASK_DECOMPOSITION_PROMPT_VERSION}.relations.repair{attempt}",
                call_key=self._repair_call_key("relations.repair", attempt), **common,
            )
            result = repaired.get("data", repaired)
            return {"tasks": frozen_tasks, "relations": result.get("relations", []),
                    "controlPolicies": result.get("controlPolicies", [])}
        return self._call_llm(
            stage="repair", prompt=prompt + key_contract + feedback, schema=schema,
            prompt_version=f"{TASK_DECOMPOSITION_PROMPT_VERSION}.repair{attempt}",
            call_key=self._repair_call_key("repair", attempt), **common,
        )

    def decompose(
        self, *, mission_id: str, profile: TaskSemanticProfile, strategy: str,
        task_input: Mapping[str, Any] | None, use_llm: bool, reasoning_effort: str | None = None,
        existing_semantic_tasks: tuple[Mapping[str, Any], ...] = (),
        planning_deadline: float | None = None, run_id: str | None = None,
    ) -> TaskPlan:
        planning_schema = deepcopy(_SCHEMA)
        if strategy in _DAG_ONLY_STRATEGIES:
            planning_schema["properties"]["controlPolicies"]["maxItems"] = 0
        self.last_audit = {
            "promptVersion": TASK_DECOMPOSITION_PROMPT_VERSION, **planner_prompt_metadata(),
            "schemaHash": schema_hash(planning_schema),
            "modelId": str(getattr(self.llm, "model", None) or "unreported"),
            "modelVersion": str(getattr(self.llm, "version", None) or "unreported"),
            "mode": "model" if use_llm and self.llm is not None else "deterministic",
        }
        if not use_llm or self.llm is None:
            return self._fallback(
                mission_id=mission_id, profile=profile, strategy=strategy,
                reason="model decomposition disabled or unavailable",
                existing_semantic_tasks=existing_semantic_tasks, task_input=task_input,
            )
        if planning_deadline is None:
            planning_deadline = monotonic() + (
                PLANNING_TOTAL_TIMEOUT_SECONDS if PLANNING_TOTAL_TIMEOUT_SECONDS > 0 else PLANNING_WATCHDOG_SECONDS
            )
        prompt = self.build_prompt(profile=profile, task_input=task_input,
                                   existing_semantic_tasks=existing_semantic_tasks, strategy=strategy)
        if strategy in _DAG_ONLY_STRATEGIES:
            prompt += "\n" + _dag_contract(strategy)
        if (task_input or {}).get("_effectiveCapabilityProfile") == "full":
            return self._decompose_staged(
                mission_id=mission_id, profile=profile, strategy=strategy, task_input=task_input,
                existing_semantic_tasks=existing_semantic_tasks, prompt=prompt,
                reasoning_effort=reasoning_effort, planning_deadline=planning_deadline, run_id=run_id,
            )
        try:
            _, plan = self._generate_validated(
                stage="decompose", prompt=prompt, schema=planning_schema,
                validate=lambda raw: self._to_plan(mission_id, profile, strategy, raw,
                    task_input=task_input, existing_semantic_tasks=existing_semantic_tasks),
                repair=lambda raw, error, attempt, latest: self._repair_task_plan(
                    raw, error, attempt, latest, profile=profile, strategy=strategy,
                    prompt=prompt, schema=planning_schema, reasoning_effort=reasoning_effort,
                    planning_deadline=planning_deadline, run_id=run_id,
                ),
                reasoning_effort=reasoning_effort, planning_deadline=planning_deadline, run_id=run_id,
            )
            return plan
        except Exception as exc:
            self.last_audit.update(mode="failed", error=type(exc).__name__)
            transport_code = transport_error_code(exc)
            raise TaskDecompositionError(
                f"TASK_PLAN_TRANSPORT_FAILED: {transport_code}" if transport_code else f"TASK_PLAN_VALIDATION_FAILED: {exc}",
                cause_code=transport_code,
                metadata={"validationFailures": self.last_audit.get("validationFailures", []),
                          **dict(self.last_audit.get("lastTransportError") or {}),
                          **({"topologyCompilation": self.last_audit["topologyCompilation"]}
                             if "topologyCompilation" in self.last_audit else {})},
            ) from exc

    def _decompose_staged(
        self, *, mission_id: str, profile: TaskSemanticProfile, strategy: str,
        task_input: Mapping[str, Any] | None, existing_semantic_tasks: tuple[Mapping[str, Any], ...],
        prompt: str, reasoning_effort: str | None, planning_deadline: float | None, run_id: str | None,
    ) -> TaskPlan:
        """Validate each outline/detail/relation unit before moving to the next."""
        task_item_schema = deepcopy(_SCHEMA["properties"]["tasks"]["items"])
        outline_schema = {"type": "object", "properties": {"tasks": {
            "type": "array", "items": {"type": "object", "properties": {
                name: deepcopy(task_item_schema["properties"][name])
                for name in ("key", "title", "capabilityId", "logicalRole", "sourceRefs", "evidenceSource")
            }, "required": ["key", "title", "capabilityId", "logicalRole", "sourceRefs"]},
        }}, "required": ["tasks"]}
        common = dict(reasoning_effort=reasoning_effort, planning_deadline=planning_deadline, run_id=run_id)
        self.last_audit.update(mode="model_staged", stages=[])
        try:
            _, (outline, keys) = self._generate_validated(
                stage="outline", prompt=prompt + "\nSTAGE OUTLINE: return only stable task identities, titles, "
                "primary capabilities, roles, evidenceSource and sourceRefs. Do not return relations or verbose objectives.",
                schema=outline_schema, validate=self._validated_outline_tasks, **common,
            )
            self.last_audit["stages"].append({"stage": "outline", "taskCount": len(keys)})
            self._publish_draft(stage="outline", outline=outline)
            detailed_tasks = []
            for offset in range(0, len(outline), 5):
                batch = outline[offset:offset + 5]
                detail_schema = {"type": "object", "properties": {"tasks": {
                    "type": "array", "minItems": len(batch), "maxItems": len(batch), "items": task_item_schema,
                }}, "required": ["tasks"]}

                def validate_detail(raw):
                    rows = self._validated_detail_tasks(raw, batch)
                    self._validate_workset_sources(rows, task_input)
                    if strategy == "workspace_evidence_planning":
                        self._validate_formal_parents(rows, set(keys))
                    return rows

                _, rows = self._generate_validated(
                    stage="detail", call_key=f"detail:{offset // 5 + 1}", schema=detail_schema,
                    prompt="STAGE DETAIL: expand exactly this outline batch into complete TaskPlan task objects. "
                    "Preserve every key and capabilityId exactly; return no other tasks and no relations. "
                    "Every task needs a business objective, acceptance criteria, source refs and rationale.\n"
                    f"Mission planning context: {prompt}\nFrozen outline batch: {json.dumps(batch, ensure_ascii=False)}"
                    + (f"\nAllowed parent keys from the entire outline: {json.dumps(keys, ensure_ascii=False)}"
                       if strategy == "workspace_evidence_planning" else ""),
                    validate=validate_detail, **common,
                )
                detailed_tasks.extend(rows)
                self.last_audit["stages"].append({"stage": "detail", "keys": [str(item["key"]) for item in batch]})
                self._publish_draft(stage="detail", outline=outline, detailed_tasks=detailed_tasks)
            relation_schema = {"type": "object", "properties": {
                "relations": deepcopy(_SCHEMA["properties"]["relations"]),
                "controlPolicies": deepcopy(_SCHEMA["properties"]["controlPolicies"]),
            }, "required": ["relations", "controlPolicies"]}
            if strategy in _DAG_ONLY_STRATEGIES:
                relation_schema["properties"]["controlPolicies"]["maxItems"] = 0
            compact = [{key: item.get(key, "task" if key == "logicalRole" else "")
                        for key in ("key", "capabilityId", "logicalRole", "objective")} for item in detailed_tasks]
            relation_prompt = (
                "STAGE RELATIONS: create the acyclic prerequisite-to-dependent topology for these frozen tasks. "
                + (_dag_contract(strategy) + "\n" if strategy in _DAG_ONLY_STRATEGIES else
                   "Add a verification_loop only when a refinement-to-verification region is present; use maxRevisions=null.\n")
                + f"Tasks: {json.dumps(compact, ensure_ascii=False)}"
            )

            def validate_relations(raw):
                payload = raw.get("data", raw) if isinstance(raw, dict) else None
                if not isinstance(payload, dict):
                    raise TaskDecompositionError("relation result must be an object",
                        validation_code="relation_object_required", field_path=("relations",))
                return self._to_plan(mission_id, profile, strategy,
                    {"tasks": detailed_tasks, "relations": payload.get("relations", []),
                     "controlPolicies": payload.get("controlPolicies", [])},
                    task_input=task_input, existing_semantic_tasks=existing_semantic_tasks)

            def repair_relations(raw, error, attempt, latest):
                nonlocal detailed_tasks
                payload = raw.get("data", raw) if isinstance(raw, dict) else {}
                if not isinstance(payload, dict):
                    payload = {}
                combined = {"tasks": detailed_tasks, "relations": payload.get("relations", []),
                            "controlPolicies": payload.get("controlPolicies", [])}
                result = self._repair_task_plan(
                    combined, error, attempt, latest, profile=profile, strategy=strategy,
                    prompt=relation_prompt, schema=relation_schema, frozen_tasks=detailed_tasks, **common,
                )
                detailed_tasks = result["tasks"]
                return result

            relations, plan = self._generate_validated(
                stage="relations", prompt=relation_prompt, schema=relation_schema,
                validate=validate_relations, repair=repair_relations, **common,
            )
            self.last_audit["stages"].append({"stage": "relations"})
            if "topology" in self.last_audit:
                self.last_audit["topology"]["compile2Result"] = "valid"
            payload = relations.get("data", relations)
            self._publish_draft(stage="relations", outline=outline, detailed_tasks=detailed_tasks,
                                relations=list(payload.get("relations", [])))
            return plan
        except Exception as exc:
            self.last_audit.update(mode="failed", error=type(exc).__name__)
            if isinstance(exc, TopologyCompileError):
                self.last_audit["topology"] = {
                    **dict(self.last_audit.get("topology") or {}), "finalConflict": conflict_context(exc.conflict),
                }
            raise TaskDecompositionError(
                f"TASK_PLAN_STAGED_FAILED: {exc}", cause_code=transport_error_code(exc),
                metadata={**dict(self.last_audit.get("lastTransportError") or {}),
                          "validationFailures": self.last_audit.get("validationFailures", []),
                          **({"topology": self.last_audit["topology"]} if "topology" in self.last_audit else {}),
                          **({"topologyCompilation": self.last_audit["topologyCompilation"]}
                             if "topologyCompilation" in self.last_audit else {})},
            ) from exc

    @staticmethod
    def _coverage_gap_refs(error: Exception) -> tuple[str, ...]:
        prefix = "TaskPlan coverage gap for source refs:"
        detail = str(error)
        if not isinstance(error, TaskDecompositionError) or not detail.startswith(prefix):
            return ()
        return tuple(
            ref.strip()
            for ref in detail[len(prefix):].split(",")
            if ref.strip()
        )

    def _repair_source_ref_coverage(
        self,
        *,
        raw: Any,
        profile: TaskSemanticProfile,
        missing_refs: tuple[str, ...],
        reasoning_effort: str | None = None,
        planning_deadline: float | None = None,
        run_id: str | None = None,
        repair_attempt: int = 1,
        validation_error: Exception | None = None,
    ) -> Any:
        """Repair provenance annotations without rewriting valid task semantics/topology."""
        payload = raw.get("data", raw) if isinstance(raw, dict) else {}
        tasks = payload.get("tasks") if isinstance(payload, dict) else None
        if not isinstance(tasks, list) or not tasks:
            raise TaskDecompositionError("coverage repair requires the original task list", validation_code="tasks_required", field_path=("tasks",))
        task_keys = tuple(
            str(item.get("key") or "").strip()
            for item in tasks
            if isinstance(item, dict) and str(item.get("key") or "").strip()
        )
        if not task_keys:
            raise TaskDecompositionError("coverage repair requires stable task keys", validation_code="task_key_required", field_path=("tasks", "key"))

        source_registry = {
            item["ref"]: item["text"]
            for item in self._source_registry(profile)
        }
        missing_registry = [
            {"ref": ref, "text": source_registry[ref]}
            for ref in missing_refs
            if ref in source_registry
        ]
        if len(missing_registry) != len(missing_refs):
            raise TaskDecompositionError("coverage repair contains unknown source refs", validation_code="source_coverage_required", field_path=("tasks", "sourceRefs"))

        schema = {
            "type": "object",
            "properties": {
                "assignments": {
                    "type": "array",
                    "minItems": len(missing_refs),
                    "maxItems": len(missing_refs),
                    "items": {
                        "type": "object",
                        "properties": {
                            "sourceRef": {"type": "string", "enum": list(missing_refs)},
                            "taskKey": {"type": "string", "enum": list(task_keys)},
                            "rationale": {"type": "string"},
                        },
                        "required": ["sourceRef", "taskKey", "rationale"],
                    },
                },
            },
            "required": ["assignments"],
        }
        task_catalog = [
            {
                "key": str(item.get("key") or ""),
                "title": str(item.get("title") or ""),
                "objective": str(item.get("objective") or ""),
                "acceptanceCriteria": item.get("acceptanceCriteria") or [],
                "sourceRefs": item.get("sourceRefs") or [],
            }
            for item in tasks
            if isinstance(item, dict)
        ]
        repair_version = f"{TASK_DECOMPOSITION_PROMPT_VERSION}.repair{repair_attempt}.coverage"
        self.last_audit["promptVersion"] = repair_version
        assignment_result = self._call_llm(
            stage="repair_coverage",
            prompt="Repair only the missing TaskPlan source-reference annotations. "
            "Do not create, delete, rename or rewrite tasks and do not change relations. "
            "Assign every missing sourceRef exactly once to the existing task whose objective "
            "and acceptance criteria will produce or verify that requirement. Return JSON only.\n"
            f"Missing source registry entries: {json.dumps(missing_registry, ensure_ascii=False)}\n"
            f"Existing tasks: {json.dumps(task_catalog, ensure_ascii=False)}"
            + (self._repair_feedback(validation_error, payload, repair_attempt, label="TaskPlan")
               if validation_error is not None else ""),
            schema=schema,
            reasoning_effort=reasoning_effort,
            prompt_version=repair_version,
            call_key=self._repair_call_key("repair_coverage", repair_attempt),
            planning_deadline=planning_deadline,
            run_id=run_id,
        )
        self._capture_model_audit(assignment_result)
        assignment_payload = (
            assignment_result.get("data", assignment_result)
            if isinstance(assignment_result, dict)
            else {}
        )
        assignments = (
            assignment_payload.get("assignments")
            if isinstance(assignment_payload, dict)
            else None
        )
        if not isinstance(assignments, list):
            raise TaskDecompositionError("coverage repair returned no assignments", validation_code="source_assignments_required", field_path=("assignments",))

        assigned_refs: list[str] = []
        assignments_by_task: dict[str, list[str]] = {}
        for index, item in enumerate(assignments):
            if not isinstance(item, dict):
                raise TaskDecompositionError("coverage repair assignment must be an object", validation_code="source_assignment_object_required", field_path=("assignments", index))
            source_ref = str(item.get("sourceRef") or "").strip()
            task_key = str(item.get("taskKey") or "").strip()
            if source_ref not in missing_refs or task_key not in task_keys:
                raise TaskDecompositionError("coverage repair returned an unknown ref or task key", validation_code="source_assignment_invalid", field_path=("assignments", index))
            assigned_refs.append(source_ref)
            assignments_by_task.setdefault(task_key, []).append(source_ref)
        if len(assigned_refs) != len(set(assigned_refs)) or set(assigned_refs) != set(missing_refs):
            raise TaskDecompositionError(
                "coverage repair must assign every missing source ref exactly once",
                validation_code="source_assignment_coverage", field_path=("assignments",),
            )

        repaired = deepcopy(raw)
        repaired_payload = repaired.get("data", repaired)
        for item in repaired_payload["tasks"]:
            task_key = str(item.get("key") or "").strip()
            additions = assignments_by_task.get(task_key, [])
            if additions:
                item["sourceRefs"] = list(dict.fromkeys([
                    *(str(ref) for ref in item.get("sourceRefs", []) if str(ref)),
                    *additions,
                ]))
        return repaired

    def _capture_model_audit(self, result: Any) -> None:
        if not isinstance(result, dict):
            return
        if result.get("model"):
            self.last_audit["modelId"] = str(result["model"])
        if result.get("modelVersion"):
            self.last_audit["modelVersion"] = str(result["modelVersion"])
        if result.get("provider"):
            self.last_audit["provider"] = str(result["provider"])

    def build_prompt(
        self,
        *,
        profile: TaskSemanticProfile,
        task_input: Mapping[str, Any] | None,
        existing_semantic_tasks: tuple[Mapping[str, Any], ...] = (),
        strategy: str | None = None,
    ) -> str:
        catalog = []
        visible_capabilities = self.capability_catalog.expand_dependencies(
            profile.required_capabilities
        )
        for capability_id in visible_capabilities:
            item = self.capability_catalog.get(capability_id)
            catalog.append({
                "capabilityId": item.capability_id,
                "purpose": item.prompt_profile.purpose,
                "whenToUse": item.prompt_profile.when_to_use,
                "whenNotToUse": item.prompt_profile.when_not_to_use,
                "decompositionHints": item.prompt_profile.decomposition_hints,
                "qualityCriteria": item.prompt_profile.quality_criteria,
                "dependsOn": list(item.depends_on),
                "optionalDependencies": list(item.optional_dependencies),
                "inputFields": list(item.input_contract.get("properties", {})),
                "outputFields": list(item.output_contract.get("properties", {})),
            })
        material_refs = tuple(
            str(item) for item in ((task_input or {}).get("materialRefs") or []) if str(item)
        )
        contract = {
            "objective": (task_input or {}).get("objective") or profile.primary_goal,
            "constraints": (task_input or {}).get("constraints") or profile.key_constraints,
            "expectedArtifacts": (task_input or {}).get("expectedArtifacts") or profile.expected_artifacts,
            **({"taskAcceptance": task_input["taskAcceptance"]} if (task_input or {}).get("taskAcceptance") else {}),
            "verificationRequirements": profile.verification_requirements,
            "sourceRegistry": [
                *self._source_registry(profile),
                *(
                    {"ref": item, "kind": "material_manifest", "text": "immutable content manifest"}
                    for item in material_refs
                ),
            ],
            "materials": {
                key: value
                for key in ("materials", "sourceMaterials", "attachmentContext", "materialText", "contractText")
                if (value := (task_input or {}).get(key)) not in (None, "", [], {})
            },
        }
        return serialize_planning_request({
            "promptVersion": TASK_DECOMPOSITION_PROMPT_VERSION,
            "operation": "task_decomposition",
            "planningRequest": contract,
            "semanticProfile": profile.model_dump(by_alias=True, mode="json"),
            "capabilitySelectionPolicy": {
                "profileCapabilities": "candidate execution capabilities, not a checklist of business tasks",
                "taskBasis": "mission objective, required inputs, committed evidence, declared outputs and acceptance criteria",
                "mandatoryDependencies": "supply the input contracts of the tasks actually selected",
                "existingTasks": (
                    "committed evidence context; reference outputs in sourceRefs and declare only remaining work"
                    if strategy == "workspace_evidence_planning"
                    else "reuse committed work and its outputs; add work only for a distinct remaining responsibility"
                ),
                "acceptance": "test evidence and impact without presupposing that a suspected defect exists",
            },
            "capabilityCatalog": catalog,
            "existingSemanticTasks": list(existing_semantic_tasks),
        })

    @staticmethod
    def _budget_metadata(profile: TaskSemanticProfile, node_count: int) -> dict[str, Any]:
        """记录档位预算三元组：只做审计观测，不在生成侧拦截。"""
        budget_lo, budget_hi = PLANNING_BUDGETS[profile.estimated_complexity]
        lo, hi = int(budget_lo), int(budget_hi)
        return {
            "budgetRange": [lo, hi],
            "actualTaskCount": int(node_count),
            "withinBudget": bool(lo <= node_count <= hi),
        }

    @staticmethod
    def _source_registry(profile: TaskSemanticProfile) -> list[dict[str, str]]:
        return [
            *(
                {"ref": f"constraint:{index}", "kind": "constraint", "text": str(value)}
                for index, value in enumerate(profile.key_constraints, start=1)
            ),
            *(
                {"ref": f"artifact:{index}", "kind": "expected_artifact", "text": str(value)}
                for index, value in enumerate(profile.expected_artifacts, start=1)
            ),
        ]

    def _to_plan(
        self,
        mission_id: str,
        profile: TaskSemanticProfile,
        strategy: str,
        raw: Any,
        task_input: Mapping[str, Any] | None = None,
        existing_semantic_tasks: tuple[Mapping[str, Any], ...] = (),
    ) -> TaskPlan:
        payload = raw.get("data", raw) if isinstance(raw, dict) else {}
        if strategy in _DAG_ONLY_STRATEGIES and isinstance(payload, dict) and payload.get("controlPolicies"):
            raise TaskDecompositionError(
                ("INITIAL_CONTROL_GRAPH_UNSUPPORTED: " if strategy == "initial_commit_candidate"
                 else "FORMAL_CONTROL_GRAPH_UNSUPPORTED: ")
                + "Formal graph materialization requires controlPolicies=[]. "
                "Preserve verification/correction obligations with a forward-only task sequence; "
                "runtime review may add work for verified remaining gaps until acceptance.",
                validation_code="initial_dag_required", field_path=("controlPolicies",))
        tasks = payload.get("tasks") if isinstance(payload, dict) else None
        if not isinstance(tasks, list) or not tasks:
            raise TaskDecompositionError("decomposer returned no tasks", validation_code="tasks_required", field_path=("tasks",))
        self._validate_workset_sources(tasks, task_input)
        nodes: list[PlannedTask] = []
        key_map: dict[str, str] = {}
        raw_parent_keys: list[str | None] = []
        used_keys: set[str] = set()
        for task_index, item in enumerate(tasks):
            if not isinstance(item, dict):
                raise TaskDecompositionError("task must be an object", validation_code="task_object_required", field_path=("tasks", task_index))
            capability = str(item.get("capabilityId") or "").strip().lower()
            role = str(item.get("logicalRole") or "task").strip() or "task"
            evidence_source = item.get("evidenceSource")
            if strategy == "workspace_evidence_planning":
                capability, role = self._workspace_execution(capability, role, evidence_source)
            try:
                self.capability_catalog.get(capability)
            except (KeyError, ValueError) as exc:
                raise TaskDecompositionError(str(exc), validation_code="unknown_capability", field_path=("tasks", task_index, "capabilityId")) from exc
            objective = str(item.get("objective") or "").strip()
            if not objective or re.match(r"^(complete|完成)\s*\S*$", objective, re.IGNORECASE):
                raise TaskDecompositionError(f"task {item.get('key')} has no business objective", validation_code="business_objective_required", field_path=("tasks", task_index, "objective"))
            criteria = tuple(str(value).strip() for value in item.get("acceptanceCriteria", []) if str(value).strip())
            if not criteria:
                raise TaskDecompositionError(f"task {item.get('key')} has empty acceptance criteria", validation_code="acceptance_criteria_required", field_path=("tasks", task_index, "acceptanceCriteria"))
            raw_key = str(item.get("key") or "").strip()
            try:
                key = self._resolve_semantic_task_key(
                    raw_key=raw_key,
                    capability=capability,
                    logical_role=role,
                    existing_semantic_tasks=existing_semantic_tasks,
                    used_keys=used_keys,
                )
            except TaskDecompositionError as exc:
                exc.field_path = ("tasks", task_index, *exc.field_path)
                raise
            if raw_key in key_map:
                raise TaskDecompositionError(f"duplicate semantic task key: {raw_key}", validation_code="unique_task_key", field_path=("tasks", task_index, "key"))
            key_map[raw_key] = key
            used_keys.add(key)
            raw_parent_keys.append(item.get("parentKey"))
            try:
                nodes.append(PlannedTask(
                    key=key,
                    parentKey=None,
                    title=str(item.get("title") or objective[:60]).strip(),
                    objective=objective,
                    constraints=self._normalize_constraints(item.get("constraints")),
                    capabilityRequirements=(capability,),
                    acceptanceCriteria=criteria,
                    sourceRefs=tuple(str(value) for value in item.get("sourceRefs", []) if str(value)),
                    decompositionRationale=str(item.get("decompositionRationale") or ""),
                    logicalRole=role,
                    producedArtifacts=tuple(
                        str(value).strip()
                        for value in item.get("producedArtifacts", [])
                        if str(value).strip()
                    ),
                    workset=self._normalize_workset_spec(item.get("workset")),
                    metadata={"plannerStrategy": strategy, "promptVersion": TASK_DECOMPOSITION_PROMPT_VERSION,
                              **({"evidenceSource": "external"} if evidence_source == "external"
                                 and strategy == "workspace_evidence_planning" else {})},
                ))
            except TaskDecompositionError as exc:
                exc.field_path = ("tasks", task_index, *exc.field_path)
                raise
            except ValidationError as exc:
                raise TaskDecompositionError("task schema validation failed", field_path=("tasks", task_index)) from exc
        if strategy == "workspace_evidence_planning":
            self._validate_formal_parents(tasks, set(key_map))
        nodes = [
            node.model_copy(update={
                "parent_key": key_map.get(raw_parent, raw_parent) if raw_parent else None,
            })
            for node, raw_parent in zip(nodes, raw_parent_keys)
        ]
        material_refs = tuple(
            str(item) for item in ((task_input or {}).get("materialRefs") or []) if str(item)
        )
        if material_refs and not any(node.workset is not None for node in nodes):
            preferred = next(
                (
                    index for index, node in enumerate(nodes)
                    if node.capability_requirements[0] in {
                        "information_extraction", "task_understanding", "analysis", "evidence_analysis"
                    }
                ),
                0,
            )
            nodes[preferred] = nodes[preferred].model_copy(
                update={
                    "workset": WorksetSpec(sourceManifestRefs=material_refs),
                    "source_refs": tuple(dict.fromkeys((*nodes[preferred].source_refs, *material_refs))),
                }
            )
        proposal_relations = [
            (str(item.get("sourceKey") or "").strip(), str(item.get("targetKey") or "").strip(), item.get("relationType"))
            for item in payload.get("relations", [])
        ]
        if strategy == "workspace_evidence_planning":
            validate_relation_endpoints(set(key_map), (
                TopologyEdge(source, target, relation_type,
                    EdgeOrigin.MODEL, EdgeMutationPolicy.REPAIRABLE, original_relation_index=index)
                for index, (source, target, relation_type) in enumerate(proposal_relations)
            ))
        raw_relations = [
            TaskPlanRelation(sourceKey=key_map.get(source, source), targetKey=key_map.get(target, target),
                             relationType=relation_type)
            for source, target, relation_type in proposal_relations
        ]
        nodes = canonicalize_final_synthesis_nodes(nodes, raw_relations)
        nodes = self._ensure_expected_artifact_producer(
            nodes=nodes,
            relations=raw_relations,
            profile=profile,
            strategy=strategy,
        )
        control_policies = tuple(
            VerificationLoopPolicy.model_validate({
                **item,
                "bodyEntryKey": key_map.get(
                    str(item.get("bodyEntryKey") or "").strip(),
                    str(item.get("bodyEntryKey") or "").strip(),
                ),
                "bodyExitKey": key_map.get(
                    str(item.get("bodyExitKey") or "").strip(),
                    str(item.get("bodyExitKey") or "").strip(),
                ),
                "conditionSourceKey": key_map.get(
                    str(item.get("conditionSourceKey") or "").strip(),
                    str(item.get("conditionSourceKey") or "").strip(),
                ),
            })
            for item in payload.get("controlPolicies", [])
            if isinstance(item, dict)
        )
        self._complete_artifact_rechecks(nodes, raw_relations, control_policies, strategy)
        self._complete_missing_capability_tasks(nodes, strategy)
        try:
            compile_result = TaskPlanTopologyCompiler(self.capability_catalog).compile(
                nodes=nodes, raw_relations=raw_relations, control_policies=control_policies
            )
        except TopologyCompileError as exc:
            audit = failed_topology_audit(
                error=exc, nodes=nodes, relations=raw_relations,
                control_policies=control_policies, catalog=self.capability_catalog,
                producer_kind="dynamic", catalog_source="injected",
                capability_coverage_mode="complete",
                repair_attempts=int((self.last_audit.get("topology") or {}).get("repairAttempts", 0)),
            )
            exc.audit = audit
            self.last_audit["topologyCompilation"] = audit
            raise
        self.last_audit["topologyCompilation"] = successful_topology_audit(
            result=compile_result, nodes=nodes, catalog=self.capability_catalog,
            producer_kind="dynamic", catalog_source="injected",
            capability_coverage_mode="complete",
            repair_attempts=int((self.last_audit.get("topology") or {}).get("repairAttempts", 0)),
            repair_operation_types=[
                str(item.get("op"))
                for item in ((self.last_audit.get("topology") or {}).get("repairPatch", {}).get("operations", []))
                if isinstance(item, Mapping) and item.get("op")
            ],
        )
        plan = TaskPlan(
            missionId=mission_id,
            nodes=tuple(nodes),
            relations=compile_result.task_plan_relations,
            controlPolicies=compile_result.control_policies,
            expectedArtifacts=tuple(profile.expected_artifacts),
            metadata={
                "strategy": strategy,
                "promptVersion": TASK_DECOMPOSITION_PROMPT_VERSION,
                "complexityBand": profile.estimated_complexity.value,
                "planningBudget": self._budget_metadata(profile, len(nodes)),
                "degraded": False,
            },
        )
        self._validate_coverage(plan, profile)
        return plan

    @staticmethod
    def _workspace_execution(capability, role, evidence_source=None):
        """Choose the native contract before expanding capability dependencies."""
        if evidence_source == "external":
            return capability, role
        capability = _WORKSPACE_CAPABILITIES.get(capability, capability)
        if capability == "information_extraction" and role in {"task", "acquisition", "decompose"}:
            role = "workspace_acquisition"
        return capability, role

    @staticmethod
    def _validate_formal_parents(tasks: list[dict[str, Any]], keys: set[str]) -> None:
        for index, task in enumerate(tasks):
            parent = task.get("parentKey")
            if parent is not None and (not isinstance(parent, str) or parent not in keys):
                raise TaskDecompositionError(
                    "parentKey must match a task declared in the formal candidate",
                    validation_code="unknown_task_reference", field_path=("tasks", index, "parentKey"))

    @staticmethod
    def _validate_workset_sources(tasks, task_input) -> None:
        allowed = set((task_input or {}).get("materialRefs") or ())
        for index, task in enumerate(tasks):
            if not isinstance(task, dict):
                raise TaskDecompositionError("task must be an object", validation_code="task_object_required", field_path=("tasks", index))
            try:
                spec = TaskDecomposer._normalize_workset_spec(task.get("workset"))
                if spec is not None:
                    spec.validate_sources(allowed)
            except ValueError as exc:
                raise TaskDecompositionError(
                    f"task {task.get('key')}: {exc}",
                    validation_code=None if isinstance(exc, ValidationError) else "registered_material_required",
                    field_path=("tasks", index, "workset"),
                ) from exc

    @staticmethod
    def _normalize_workset_spec(raw: Any) -> WorksetSpec | None:
        if not isinstance(raw, Mapping):
            return None
        source_refs = raw.get("sourceManifestRefs")
        if not isinstance(source_refs, (list, tuple)):
            legacy_manifest_id = str(raw.get("manifestId") or "").strip()
            source_refs = [legacy_manifest_id] if legacy_manifest_id else []
        normalized_source_refs = [str(value).strip() for value in source_refs if str(value).strip()]
        # A workset is meaningful only when it names at least one registered
        # source manifest.  Models sometimes emit an empty workset for tasks
        # whose inputs are the workspace or upstream outputs; treating that
        # shape as omitted keeps the optional contract optional while still
        # allowing non-empty references to be validated below.
        if not normalized_source_refs:
            return None
        canonical: dict[str, Any] = {
            "sourceManifestRefs": normalized_source_refs,
        }
        for key in (
            "unitKind", "cursorStrategy", "packingPolicy",
            "parallelismPolicy", "estimatedUnitCount",
        ):
            if key in raw:
                canonical[key] = raw[key]
        if "cursorStrategy" not in canonical and str(raw.get("consumeMode") or "").strip() == "cursor":
            canonical["cursorStrategy"] = "sequence"
        return WorksetSpec.model_validate(canonical)

    @staticmethod
    def _validated_outline_tasks(raw: Any) -> tuple[list[dict[str, Any]], list[str]]:
        payload = raw.get("data", raw) if isinstance(raw, dict) else None
        outline = payload.get("tasks") if isinstance(payload, dict) else None
        if not isinstance(outline, list) or not outline:
            raise TaskDecompositionError("staged outline returned no tasks", validation_code="tasks_required", field_path=("tasks",))
        keys = [str(item.get("key") or "").strip() for item in outline if isinstance(item, dict)]
        if len(keys) != len(outline) or not all(keys) or len(keys) != len(set(keys)):
            raise TaskDecompositionError("staged outline contains empty or duplicate task keys", validation_code="unique_task_key", field_path=("tasks", "key"))
        return outline, keys

    @staticmethod
    def _validated_detail_tasks(raw: Any, frozen_batch: list[dict[str, Any]]) -> list[dict[str, Any]]:
        payload = raw.get("data", raw) if isinstance(raw, dict) else None
        rows = payload.get("tasks") if isinstance(payload, dict) else None
        if not isinstance(rows, list) or len(rows) != len(frozen_batch):
            raise TaskDecompositionError("staged detail batch changed frozen task count", validation_code="frozen_task_count", field_path=("tasks",))
        rows_by_key = {
            str(item.get("key") or ""): item
            for item in rows
            if isinstance(item, dict) and str(item.get("key") or "")
        }
        normalized_rows: list[dict[str, Any]] = []
        for index, frozen in enumerate(frozen_batch):
            frozen_key = str(frozen.get("key") or "")
            row = rows_by_key.get(frozen_key, rows[index])
            if not isinstance(row, dict):
                raise TaskDecompositionError("staged detail batch contains a non-object task", validation_code="task_object_required", field_path=("tasks", index))
            normalized = dict(row)
            # Identity fields belong exclusively to the frozen outline. Detail
            # units contribute content and may not rename or rebind tasks.
            normalized["key"] = frozen_key
            normalized["capabilityId"] = frozen.get("capabilityId")
            normalized["logicalRole"] = frozen.get("logicalRole") or "task"
            if "evidenceSource" in frozen:
                normalized["evidenceSource"] = frozen["evidenceSource"]
            else:
                normalized.pop("evidenceSource", None)
            if not isinstance(normalized.get("sourceRefs"), list):
                normalized["sourceRefs"] = list(frozen.get("sourceRefs") or [])
            if not str(normalized.get("capabilityId") or "").strip():
                raise TaskDecompositionError(f"staged detail task {frozen_key!r} has no capabilityId", validation_code="unknown_capability", field_path=("tasks", index, "capabilityId"))
            objective = str(normalized.get("objective") or "").strip()
            if not objective or re.match(r"^(complete|瀹屾垚)\s*\S*$", objective, re.IGNORECASE):
                raise TaskDecompositionError(f"staged detail task {frozen_key!r} has no business objective", validation_code="business_objective_required", field_path=("tasks", index, "objective"))
            criteria = [str(value).strip() for value in normalized.get("acceptanceCriteria", []) if str(value).strip()]
            if not criteria:
                raise TaskDecompositionError(f"staged detail task {frozen_key!r} has empty acceptance criteria", validation_code="acceptance_criteria_required", field_path=("tasks", index, "acceptanceCriteria"))
            normalized_rows.append(normalized)
        return normalized_rows

    @staticmethod
    def _resolve_semantic_task_key(
        *,
        raw_key: str,
        capability: str,
        logical_role: str,
        existing_semantic_tasks: tuple[Mapping[str, Any], ...],
        used_keys: set[str],
    ) -> str:
        """Resolve unstable ordinal model keys without hashing semantic content.

        A descriptive model key remains authoritative when it is already in the catalog.
        Otherwise an existing key is reused only when its role/capability match is
        unambiguous; ordinal placeholders fall back to a deterministic logical-role/
        capability key without hashing semantic content.
        """
        if not raw_key:
            raise TaskDecompositionError("task has no semantic logical key", validation_code="task_key_required", field_path=("key",))
        if raw_key in {str(item.get("key") or "").strip() for item in existing_semantic_tasks}:
            return raw_key
        matches = [
            str(item.get("key") or "").strip()
            for item in existing_semantic_tasks
            if str(item.get("capabilityId") or item.get("capability") or "").strip().lower() == capability
            and str(item.get("logicalRole") or item.get("logical_role") or "task").strip().lower() == (logical_role or "task").lower()
        ]
        matches = [item for item in matches if item and item not in used_keys]
        if len(matches) == 1:
            return matches[0]
        ordinal = re.fullmatch(r"(?:task|step|node)[\s_:/-]*\d+(?:[\s_:/-].*)?", raw_key.lower())
        if ordinal:
            role = re.sub(r"[^a-z0-9]+", "_", (logical_role or "task").lower()).strip("_") or "task"
            capability_slug = re.sub(r"[^a-z0-9]+", "_", capability.lower()).strip("_") or "capability"
            base = f"{role}:{capability_slug}"
            candidate = base
            suffix = 2
            while candidate in used_keys:
                candidate = f"{base}:{suffix}"
                suffix += 1
            return candidate
        return raw_key

    @staticmethod
    def _normalize_constraints(value: Any) -> list[dict[str, Any]]:
        """Normalize model shorthand at the L1 contract boundary."""
        if value in (None, "", []):
            return []
        if not isinstance(value, list):
            raise TaskDecompositionError("task constraints must be an array", validation_code="constraint_array_required", field_path=("constraints",))
        normalized: list[dict[str, Any]] = []
        for item in value:
            if isinstance(item, dict):
                normalized.append(dict(item))
            elif isinstance(item, str) and item.strip():
                normalized.append({"type": "task_constraint", "value": item.strip()})
            else:
                raise TaskDecompositionError("task constraint must be an object or non-empty string", validation_code="constraint_item_invalid", field_path=("constraints",))
        return normalized

    def _ensure_expected_artifact_producer(
        self,
        *,
        nodes: list[PlannedTask],
        relations: list[TaskPlanRelation],
        profile: TaskSemanticProfile,
        strategy: str,
    ) -> list[PlannedTask]:
        """Keep the Mission deliverable contract explicit in the semantic plan.

        ``artifact_generation`` is the existing terminal completion capability.
        This helper only makes that existing mechanism cover a declared
        deliverable when the model omitted the producer; it does not inspect or
        rewrite domain answers.
        """
        expected = tuple(
            str(item).strip() for item in profile.expected_artifacts if str(item).strip()
        )
        if not expected:
            return nodes

        artifact_nodes = [
            node for node in nodes
            if node.capability_requirements
            and node.capability_requirements[0] == "artifact_generation"
        ]
        outgoing = {
            relation.source_key
            for relation in relations
            if relation.relation_type == SemanticTaskRelationType.DEPENDS_ON
        }
        terminal_artifact_nodes = [
            node for node in artifact_nodes if node.key not in outgoing
        ]
        if not terminal_artifact_nodes:
            descriptor = self.capability_catalog.get("artifact_generation")
            used_keys = {node.key for node in nodes}
            key = "required:artifact_generation:final"
            suffix = 2
            while key in used_keys:
                key = f"required:artifact_generation:final:{suffix}"
                suffix += 1
            nodes.append(PlannedTask(
                key=key,
                title=descriptor.display_name,
                objective=(
                    "Synthesize every declared Mission deliverable into the final output."
                ),
                capabilityRequirements=("artifact_generation",),
                acceptanceCriteria=(
                    "Every declared Mission deliverable is present in the final output.",
                ),
                producedArtifacts=expected,
                decompositionRationale=(
                    "Existing terminal completion mechanism materialized the missing "
                    "declared deliverable producer."
                ),
                logicalRole=FINAL_SYNTHESIS_LOGICAL_ROLE,
                metadata={
                    "plannerStrategy": strategy,
                    "promptVersion": TASK_DECOMPOSITION_PROMPT_VERSION,
                },
            ))
            terminal_artifact_nodes = [nodes[-1]]

        final_key = terminal_artifact_nodes[-1].key
        return [
            node.model_copy(update={
                "logical_role": FINAL_SYNTHESIS_LOGICAL_ROLE,
                "produced_artifacts": expected,
            })
            if node.key == final_key
            else node.model_copy(update={"logical_role": "supporting_artifact"})
            if node.capability_requirements
            and node.capability_requirements[0] == "artifact_generation"
            and node.logical_role in {FINAL_SYNTHESIS_LOGICAL_ROLE, *FINAL_SYNTHESIS_ROLES}
            else node
            for node in nodes
        ]

    def _complete_missing_capability_tasks(
        self,
        nodes: list[PlannedTask],
        strategy: str,
    ) -> None:
        """Supply mandatory inputs of selected work, never expand intent hints.

        The intent profile predicts useful execution capabilities. It is not a
        business-work specification: turning every prediction into a task adds
        unrelated work and repeats already committed discovery. Only a task's
        selected capability can require a missing producer through its declared
        input contract. Optional dependencies remain optional.
        """
        present = {node.capability_requirements[0] for node in nodes}
        used_keys = {node.key for node in nodes}
        required_capabilities = self.capability_catalog.expand_dependencies(
            tuple(node.capability_requirements[0] for node in nodes)
        )
        for capability in required_capabilities:
            if capability in present:
                continue
            descriptor = self.capability_catalog.get(capability)
            base_key = f"required:{capability}"
            key = base_key
            suffix = 2
            while key in used_keys:
                key = f"{base_key}:{suffix}"
                suffix += 1
            nodes.append(PlannedTask(
                key=key,
                title=descriptor.display_name,
                objective=(
                    f"Produce the {', '.join(descriptor.output_contract.get('properties', {})) or capability} "
                    "required by the declared downstream tasks, using the Mission inputs and committed evidence. "
                    "Preserve known facts, unknowns and caller requirements without repeating source acquisition."
                ),
                capabilityRequirements=(capability,),
                acceptanceCriteria=(
                    descriptor.prompt_profile.quality_criteria[0]
                    if descriptor.prompt_profile.quality_criteria
                    else "The capability output satisfies its declared contract.",
                ),
                decompositionRationale="Capability catalog required this missing prerequisite.",
                logicalRole="prerequisite",
                metadata={
                    "plannerStrategy": strategy,
                    "promptVersion": TASK_DECOMPOSITION_PROMPT_VERSION,
                },
            ))
            present.add(capability)
            used_keys.add(key)

    @staticmethod
    def _complete_artifact_rechecks(
        nodes: list[PlannedTask],
        relations: list[TaskPlanRelation],
        control_policies: tuple[VerificationLoopPolicy, ...],
        strategy: str,
    ) -> None:
        """Close a declared review/refinement path over its current candidate.

        A review of the draft says nothing about a later revision. Preserve the
        existing independent-review obligation by giving an unreviewed revised
        artifact its own verifier and data channel to final synthesis. Ordinary
        single-producer plans retain their contract; explicit loop controls
        already own their review cycle. No retry count or domain conclusion is
        inferred here.
        """
        if control_policies:
            return
        final = next((node for node in nodes if node.logical_role == FINAL_SYNTHESIS_LOGICAL_ROLE), None)
        verifiers = [node for node in nodes if node.capability_requirements == ("verification",)]
        if final is None or not verifiers:
            return
        producers = [node for node in nodes if node.key != final.key
            and node.capability_requirements == ("artifact_generation",)]

        def reaches(source, target):
            return TaskPlanTopologyCompiler._has_path(relations, source, target)

        used_keys = {node.key for node in nodes}
        for producer in producers:
            if any(other.key != producer.key and reaches(producer.key, other.key) for other in producers):
                continue
            ancestors = [node for node in verifiers if reaches(node.key, producer.key)]
            prior = [node for node in ancestors if not any(
                other.key != node.key and reaches(node.key, other.key) for other in ancestors)]
            if not prior or any(reaches(producer.key, node.key) for node in verifiers):
                continue
            base = f"review:{producer.key}"
            if len(base) > 190:
                base = "review:revised_artifact"
            key, suffix = base, 2
            while key in used_keys:
                key = f"{base}:{suffix}"
                suffix += 1
            used_keys.add(key)
            nodes.append(PlannedTask(
                key=key, title="复验更新后的交付内容",
                objective="Independently verify the current artifact from " + producer.key
                    + " against the Mission and the existing review criteria. Inspect the revised content and "
                    "its evidence; an earlier draft's review cannot approve this candidate. Report supported, "
                    "failed and unresolved criteria without rewriting the artifact or presupposing a defect.",
                capabilityRequirements=("verification",),
                acceptanceCriteria=tuple(dict.fromkeys(
                    criterion for node in prior for criterion in node.acceptance_criteria)),
                sourceRefs=(producer.key, *(node.key for node in prior)),
                decompositionRationale="The declared review precedes a new artifact candidate; its result requires independent re-verification.",
                logicalRole="verification",
                metadata={"plannerStrategy": strategy, "promptVersion": TASK_DECOMPOSITION_PROMPT_VERSION},
            ))
            relations.extend(TaskPlanRelation(sourceKey=source, targetKey=target, relationType="depends_on")
                for source, target in ((producer.key, key),
                    *((node.key, key) for node in prior), (key, final.key)))

    @staticmethod
    def _validate_coverage(plan: TaskPlan, profile: TaskSemanticProfile) -> None:
        searchable_plan = plan.model_dump(by_alias=True)
        # The contract itself and the explicit producer declaration are not
        # evidence that a planner task covered the requested source registry
        # item.  Keep coverage-repair behavior independent from the new
        # terminal-deliverable invariant.
        searchable_plan.pop("expectedArtifacts", None)
        for node in searchable_plan.get("nodes", []):
            if isinstance(node, dict):
                node.pop("producedArtifacts", None)
        searchable = json.dumps(searchable_plan, ensure_ascii=False).lower()
        cited_refs = {
            str(ref).strip().lower()
            for node in plan.nodes
            for ref in node.source_refs
            if str(ref).strip()
        }
        required = [
            *(
                (f"constraint:{index}", str(value))
                for index, value in enumerate(profile.key_constraints, start=1)
            ),
            *(
                (f"artifact:{index}", str(value))
                for index, value in enumerate(profile.expected_artifacts, start=1)
            ),
        ]
        missing_refs = [
            ref
            for ref, text in required
            if ref not in cited_refs and text.lower() not in searchable
        ]
        if missing_refs:
            raise TaskDecompositionError(
                "TaskPlan coverage gap for source refs: " + ", ".join(missing_refs),
                validation_code="source_coverage_required", field_path=("tasks", "sourceRefs"),
            )

    def _fallback(
        self,
        *,
        mission_id: str,
        profile: TaskSemanticProfile,
        strategy: str,
        reason: str,
        existing_semantic_tasks: tuple[Mapping[str, Any], ...] = (),
        task_input: Mapping[str, Any] | None = None,
    ) -> TaskPlan:
        capabilities = list(dict.fromkeys(profile.required_capabilities))
        if strategy == "workspace_evidence_planning":
            capabilities = list(dict.fromkeys(_WORKSPACE_CAPABILITIES.get(cap, cap) for cap in capabilities))
        if profile.expected_artifacts and "artifact_generation" not in capabilities:
            capabilities.append("artifact_generation")
        nodes: list[PlannedTask] = []
        selected = set(capabilities)
        used_keys: set[str] = set()
        for index, capability in enumerate(capabilities, start=1):
            descriptor = self.capability_catalog.get(capability)
            role = descriptor.planning_stage
            if strategy == "workspace_evidence_planning":
                _, role = self._workspace_execution(capability, role)
            key = self._resolve_semantic_task_key(
                raw_key=f"task-{index}",
                capability=capability,
                logical_role=role,
                existing_semantic_tasks=existing_semantic_tasks,
                used_keys=used_keys,
            )
            used_keys.add(key)
            nodes.append(PlannedTask(
                key=key,
                title=descriptor.display_name,
                objective=f"Use {descriptor.display_name} to advance the mission goal: {profile.primary_goal}",
                constraints=[{"type": "mission_constraint", "value": item} for item in profile.key_constraints],
                capabilityRequirements=(capability,),
                acceptanceCriteria=(
                    descriptor.prompt_profile.quality_criteria[0]
                    if descriptor.prompt_profile.quality_criteria
                    else "Output satisfies the declared capability contract.",
                ),
                sourceRefs=tuple(profile.expected_artifacts),
                producedArtifacts=(
                    tuple(profile.expected_artifacts)
                    if capability == "artifact_generation"
                    else ()
                ),
                decompositionRationale="Explicit degraded deterministic plan after task decomposition failure.",
                logicalRole=(
                    FINAL_SYNTHESIS_LOGICAL_ROLE
                    if capability == "artifact_generation"
                    else role
                ),
                metadata={"plannerStrategy": strategy, "degraded": True, "promptVersion": TASK_DECOMPOSITION_PROMPT_VERSION},
            ))
        keys = {node.capability_requirements[0]: node.key for node in nodes}
        material_refs = tuple(
            str(item) for item in ((task_input or {}).get("materialRefs") or []) if str(item)
        )
        if material_refs and nodes:
            preferred = next(
                (
                    index for index, node in enumerate(nodes)
                    if node.capability_requirements[0] in {
                        "information_extraction", "task_understanding", "analysis", "evidence_analysis"
                    }
                ),
                0,
            )
            nodes[preferred] = nodes[preferred].model_copy(update={
                "workset": WorksetSpec(sourceManifestRefs=material_refs),
                "source_refs": tuple(dict.fromkeys((*nodes[preferred].source_refs, *material_refs))),
            })
        relations = tuple(
            TaskPlanRelation(sourceKey=keys[dependency], targetKey=keys[capability], relationType=SemanticTaskRelationType.DEPENDS_ON)
            for capability in capabilities
            for dependency in (
                *self.capability_catalog.get(capability).depends_on,
                *self.capability_catalog.get(capability).optional_dependencies,
            )
            if dependency in selected
        )
        return validate_task_plan_for_execution(
            capability_catalog=self.capability_catalog,
            mission_id=mission_id,
            nodes=nodes,
            relations=relations,
            expected_artifacts=tuple(profile.expected_artifacts),
            relation_origin=EdgeOrigin.FALLBACK_GENERATED,
            producer_kind="fallback",
            audit_sink=lambda audit: self.last_audit.__setitem__("topologyCompilation", audit),
            metadata={
                "strategy": strategy,
                "promptVersion": TASK_DECOMPOSITION_PROMPT_VERSION,
                "complexityBand": profile.estimated_complexity.value,
                "planningBudget": self._budget_metadata(profile, len(nodes)),
                "degraded": True,
                "degradationReason": reason[:1000],
            },
        )


__all__ = [
    "PLANNING_MODEL_TIMEOUT_SECONDS",
    "TASK_DECOMPOSITION_PROMPT_VERSION",
    "TASK_PLAN_MAX_REPAIRS",
    "TaskDecomposer",
    "TaskDecompositionError",
]

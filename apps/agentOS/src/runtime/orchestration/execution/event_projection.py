"""Project committed ACG events onto Run steps, trace and phase memory."""

from __future__ import annotations

import json
from collections.abc import Callable

from components.executor import ACGExecutionState
from components.memory import MemoryService, StructuredMemoryEvent
from components.mission.state_machine import StateMachine
from contracts.acg.schema import RuntimeBlueprintSpec
from contracts.execution import WorkflowProgressPhase
from contracts.runtime_events import TRANSIENT_RUNTIME_EVENT_TYPES
from contracts.workflow import (
    RuntimeMissionRecord,
    RuntimeRunRecord,
    StepStatus,
    TraceEvent,
    TraceEventType,
    utc_now,
)

from runtime.composition.ports import CollaboratorAccess, RuntimeCollaborators
from runtime.orchestration.execution.state_persistence import ACGStatePersistenceService


class ExecutionEventProjector(CollaboratorAccess):
    """Apply events using the same live stores as the execution service."""

    def __init__(
        self,
        *,
        collaborators: RuntimeCollaborators,
        state_persistence: ACGStatePersistenceService,
        state_machine: StateMachine,
        load_mission: Callable[[str], RuntimeMissionRecord],
        inject_fault: Callable[[str], None],
    ) -> None:
        self.ports = collaborators
        self.state_persistence = state_persistence
        self.state_machine = state_machine
        self._load_mission = load_mission
        self._inject_fault = inject_fault

    def project(
        self,
        run: RuntimeRunRecord,
        state: ACGExecutionState,
        event: dict,
        *,
        stage_steps: dict[str, list[str]] | None = None,
    ) -> None:
        """投影单个图事件与步骤状态；事件正文只含步骤标识、摘要或引用。"""
        projection_before = self._acg_projection_snapshot(run, state)
        event_type = event.get("type")
        commit_id = event.get("commitId")
        node_trace_batch: list[TraceEvent] = []
        if event_type == "node_completed" and isinstance(commit_id, str) and self._is_projected_commit(run, commit_id):
            # Trace 已经确认过该提交，说明上次在状态保存前中断。重放时不能再次追加
            # 步骤成功、记忆访问或通信血缘事件；但可变 WorkflowStep 投影仍必须与
            # 提交事实对齐，否则 Run 会在完成时残留 RUNNING 步骤。
            step_id = str(event.get("stepId"))
            step = run.get_step(step_id)
            step.status = StepStatus.COMPLETED
            step.completed_at = step.completed_at or utc_now()
            run.current_step_id = step_id
            run.completed_step_ids = list(state.completed_step_ids)
            run.active_step_ids = list(state.active_step_ids)
            self.state_persistence.persist(
                run,
                state,
                projection_changed=(self._acg_projection_snapshot(run, state) != projection_before),
            )
            return
        if event_type == "nodes_scheduled":
            run.execution_state.pop("superstepSettlement", None)
            for step_id in event.get("stepIds", []):
                # A graph-ready node has not acquired its Agent yet. Only the
                # allocated execution path may publish RUNNING/startedAt.
                step = run.get_step(str(step_id))
                step.status = StepStatus.PENDING
                step.started_at = None
                step.completed_at = None
                run.execution_state.setdefault("schedulingStates", {}).pop(str(step_id), None)
            run.active_step_ids = list(event.get("stepIds", []))
            run.current_step_id = state.current_step_id
        elif event_type == "node_completed":
            step_id = str(event.get("stepId"))
            step = run.get_step(step_id)
            step.status = StepStatus.COMPLETED
            step.completed_at = utc_now()
            run.current_step_id = step_id
            run.completed_step_ids = list(state.completed_step_ids)
            # Graph 的并行 superstep 会逐个 yield 完成事件，State.activeStepIds
            # 在整批提交前仍包含兄弟节点；已完成节点不能继续显示为活动。
            run.active_step_ids = [
                item for item in state.active_step_ids
                if item not in state.completed_step_ids
            ]
            for runtime_event in event.get("runtimeEvents") or []:
                if not isinstance(runtime_event, dict):
                    continue
                if runtime_event.get("eventType") in TRANSIENT_RUNTIME_EVENT_TYPES:
                    continue
                target = runtime_event.get("nodeId") or step_id
                payload = {key: value for key, value in runtime_event.items() if key not in {"eventId", "eventType", "runId", "nodeId"}}
                node_trace_batch.append(self.trace_store.build_event(
                    run, event_type=TraceEventType.RUNTIME_EVENT_CLASSIFIED,
                    step_id=str(target), observation=str(runtime_event.get("eventType") or "runtime event"),
                    payload={"runtimeEvent": str(runtime_event.get("eventType") or ""), **payload},
                ))
        elif event_type == "superstep_completed":
            self._project_completed_phase_capsules(run=run, state=state, stage_steps=stage_steps)
            checkpoint_id = self.state_persistence.save_checkpoint(run, state)
            state.checkpoint_id = checkpoint_id
            run.execution_state["checkpointId"] = checkpoint_id
            self.trace_store.append_execution_event(
                run,
                {"type": "checkpoint_created", "checkpointId": checkpoint_id},
            )
        elif event_type in {"superstep_stopping", "superstep_failed"}:
            for step_id in event.get("failedStepIds", []):
                run.execution_state.get("schedulingStates", {}).pop(str(step_id), None)
                step = run.get_step(str(step_id))
                if step.status in {StepStatus.PENDING, StepStatus.RUNNING, StepStatus.RETRYING}:
                    self.state_machine.transition_step(step, StepStatus.FAILED)
                    step.error = str(event.get("errorCode") or "ACG superstep node failed")
            if event_type == "superstep_stopping":
                run.lifecycle_phase = WorkflowProgressPhase.RECOVERY
                run.lifecycle_message = "节点执行失败，正在停止并行执行并等待清理"
                run.execution_state["superstepSettlement"] = {
                    "state": "stopping", "failedStepIds": list(event.get("failedStepIds") or []),
                    "cancellingStepIds": list(event.get("cancelledStepIds") or []),
                    "errorCode": event.get("errorCode"),
                }
            else:
                for step_id in event.get("cancelledStepIds", []):
                    run.execution_state.get("schedulingStates", {}).pop(str(step_id), None)
                    step = run.get_step(str(step_id))
                    if step.status in {StepStatus.PENDING, StepStatus.RUNNING, StepStatus.RETRYING}:
                        self.state_machine.transition_step(step, StepStatus.CANCELLED)
                        step.error = "ACG superstep cancelled after sibling failure"
                run.active_step_ids = []
                run.execution_state["superstepSettlement"] = {
                    "state": "ended", "failedStepIds": list(event.get("failedStepIds") or []),
                    "cancelledStepIds": list(event.get("cancelledStepIds") or []),
                }
        # 条件控制节点由图在超步边界内部推进，不会产生独立的节点事件。这里根据
        # 已持久化的 skippedStepIds 补齐 RuntimeRunRecord 的可见步骤状态，供查询、
        # 审计和取消逻辑一致地区分“未执行”与“条件明确跳过”。
        for step_id in state.skipped_step_ids:
            step = run.get_step(step_id)
            if step.status == StepStatus.PENDING:
                step.status = StepStatus.SKIPPED_BY_CONDITION
                step.completed_at = utc_now()
        if event_type not in {"superstep_completed", "superstep_failed", "superstep_stopping"}:
            if event_type == "node_completed":
                node_trace_batch.append(self.trace_store.build_execution_event(run, event))
            else:
                self.trace_store.append_execution_event(run, event)
        if event_type == "superstep_failed":
            self.trace_store.append(
                run,
                TraceEventType.STEP_FAILED,
                step_id=(event.get("failedStepIds") or [None])[0],
                observation="ACG parallel superstep failed",
                payload={
                    "failedStepIds": list(event.get("failedStepIds") or []),
                    "cancelledStepIds": list(event.get("cancelledStepIds") or []),
                },
            )
        for model_call in event.get("modelInvocations", []):
            if event_type == "node_completed":
                node_trace_batch.append(self.trace_store.build_event(
                    run,
                    event_type=TraceEventType.MODEL_CALLED,
                    step_id=event.get("stepId"),
                    observation="Model invocation metadata projected",
                    payload=dict(model_call),
                ))
            else:
                self.trace_store.append(
                    run,
                    TraceEventType.MODEL_CALLED,
                    step_id=event.get("stepId"),
                    observation="Model invocation metadata projected",
                    payload=dict(model_call),
                )
        for tool_call in event.get("toolCalls", []):
            if event_type == "node_completed":
                node_trace_batch.append(self.trace_store.build_event(
                    run,
                    event_type=TraceEventType.TOOL_CALLED,
                    step_id=event.get("stepId"),
                    observation="Tool invocation metadata projected",
                    payload=dict(tool_call),
                ))
            else:
                self.trace_store.append(
                    run,
                    TraceEventType.TOOL_CALLED,
                    step_id=event.get("stepId"),
                    observation="Tool invocation metadata projected",
                    payload=dict(tool_call),
                )
        memory_access = event.get("memoryAccess")
        if isinstance(memory_access, dict):
            if event_type == "node_completed":
                node_trace_batch.append(self.trace_store.build_event(
                    run,
                    event_type=TraceEventType.DATA_CONSUMED,
                    step_id=event.get("stepId"),
                    observation="Step memory policy applied",
                    payload=dict(memory_access),
                ))
            else:
                self.trace_store.append(
                    run,
                    TraceEventType.DATA_CONSUMED,
                    step_id=event.get("stepId"),
                    observation="Step memory policy applied",
                    payload=dict(memory_access),
                )
        memory_event = event.get("memoryEvent")
        if isinstance(memory_event, dict) and memory_event:
            projected = StructuredMemoryEvent.model_validate(memory_event).model_dump(
                by_alias=True, mode="json"
            )
            if event_type == "node_completed":
                node_trace_batch.append(self.trace_store.build_event(
                    run,
                    event_type=TraceEventType.DATA_PRODUCED,
                    step_id=event.get("stepId"),
                    observation="Structured memory event projected",
                    payload=projected,
                ))
            else:
                self.trace_store.append(
                    run,
                    TraceEventType.DATA_PRODUCED,
                    step_id=event.get("stepId"),
                    observation="Structured memory event projected",
                    payload=projected,
                )
        # 通信读取事件来自 Broker，仅允许引用、字段名、计数与逻辑通道进入审计。
        # 即便节点事件被外部调用方伪造，也不能借此把 reason 或任何正文塞进 Trace。
        for communication_read in event.get("communicationReads", []):
            if not isinstance(communication_read, dict):
                continue
            allowed = {
                "runId",
                "consumerStepId",
                "producerStepId",
                "outputRef",
                "fields",
                "tokens",
                "channel",
                "cursor",
                "nextCursor",
                "operationId",
                "readPhase",
                "readKind",
                "sourceTokensAvailable",
            }
            payload = {
                key: value
                for key, value in communication_read.items()
                if key in allowed
            }
            if event_type == "node_completed":
                node_trace_batch.append(self.trace_store.build_event(
                    run,
                    event_type=TraceEventType.DATA_CONSUMED,
                    step_id=event.get("stepId"),
                    observation="Broker communication read projected",
                    payload=payload,
                ))
            else:
                self.trace_store.append(
                    run,
                    TraceEventType.DATA_CONSUMED,
                    step_id=event.get("stepId"),
                    observation="Broker communication read projected",
                    payload=payload,
                )
        for provenance_event in event.get("provenanceEvents", []):
            if not isinstance(provenance_event, dict):
                continue
            event_name = provenance_event.get("eventType")
            trace_type = {
                "data_produced": TraceEventType.DATA_PRODUCED,
                "data_consumed": TraceEventType.DATA_CONSUMED,
            }.get(event_name)
            payload = provenance_event.get("payload")
            if trace_type is None or not isinstance(payload, dict):
                continue
            if event_type == "node_completed":
                node_trace_batch.append(self.trace_store.build_event(
                    run,
                    event_type=trace_type,
                    step_id=event.get("stepId"),
                    observation="Communication provenance projected",
                    payload=dict(payload),
                ))
            else:
                self.trace_store.append(
                    run,
                    trace_type,
                    step_id=event.get("stepId"),
                    observation="Communication provenance projected",
                    payload=dict(payload),
                )
        if node_trace_batch:
            self.trace_store.append_batch(run, node_trace_batch)
            self._inject_fault("after_trace")
        # 状态持久化属于图事件投影，不依赖模型或工具调用是否存在。若放在工具循环中，
        # 没有工具调用的普通节点会一直停留在存储层的旧快照，直到后续事件偶然覆盖。
        self.state_persistence.persist(
            run,
            state,
            projection_changed=(self._acg_projection_snapshot(run, state) != projection_before),
        )

    @staticmethod
    def steps_by_planning_stage(blueprint: RuntimeBlueprintSpec) -> dict[str, list[str]]:
        stages: dict[str, list[str]] = {}
        for node in blueprint.step_nodes():
            stage = str(node.metadata.get("planningStage") or "execution")
            stages.setdefault(stage, []).append(node.node_id)
        return stages

    def _project_completed_phase_capsules(
        self,
        *,
        run: RuntimeRunRecord,
        state: ACGExecutionState,
        stage_steps: dict[str, list[str]] | None,
    ) -> None:
        """Persist one deterministic capsule when every step in a planning stage completed."""
        if stage_steps is None:
            if not isinstance(run.acg_blueprint, dict):
                return
            stage_steps = self.steps_by_planning_stage(RuntimeBlueprintSpec.model_validate(run.acg_blueprint))
        completed = set(state.completed_step_ids)
        capsule_refs = run.execution_state.setdefault("phaseCapsuleRefs", {})
        if not isinstance(capsule_refs, dict):
            raise ValueError("phaseCapsuleRefs must be an object")
        task = self._load_mission(run.mission_id)
        raw_constraints = task.input.get("constraints")
        constraints = raw_constraints if isinstance(raw_constraints, list) else []
        from contracts.mission_semantic import run_intent_basis
        basis = run_intent_basis(run)
        if basis is not None:
            constraints = [c.text for c in basis.constraints]
        raw_questions = task.input.get("openQuestions")
        open_questions = raw_questions if isinstance(raw_questions, list) else []
        service = MemoryService(store=self.memory_store)
        for stage, step_ids in stage_steps.items():
            if not completed.issuperset(step_ids):
                continue
            source_refs = [
                state.memory_refs[step_id]
                for step_id in step_ids
                if state.memory_refs.get(step_id) not in {None, "memory:none"}
            ]
            if not source_refs:
                continue
            capsule = service.create_phase_capsule(
                run_id=run.run_id,
                phase_id=stage,
                source_memory_refs=source_refs,
                goal=basis.objective if basis is not None else task.title,
                constraints=constraints,
                open_questions=open_questions,
            )
            previous = capsule_refs.get(stage)
            if previous is not None and previous != capsule.capsule_id:
                raise ValueError(f"phase {stage} already points to a different capsule")
            if previous == capsule.capsule_id:
                continue
            capsule_refs[stage] = capsule.capsule_id
            self.trace_store.append(
                run,
                TraceEventType.DATA_PRODUCED,
                observation="Phase capsule persisted",
                payload={
                    "kind": "phase_capsule",
                    "phaseId": stage,
                    "capsuleRef": capsule.capsule_id,
                    "sourceMemoryRefs": list(capsule.source_memory_refs),
                    "evidenceRefs": list(capsule.evidence_refs),
                    "tokenCount": capsule.token_count,
                },
            )

    @staticmethod
    def _is_projected_commit(run: RuntimeRunRecord, commit_id: str) -> bool:
        """通过既有步骤完成 Trace 判断提交是否已被投影，不额外保存正文状态。"""
        return any(
            event.event_type == TraceEventType.STEP_SUCCEEDED
            and event.payload.get("commitId") == commit_id
            for event in run.trace
        )

    @staticmethod
    def _acg_projection_snapshot(run: RuntimeRunRecord, state: ACGExecutionState) -> str:
        """返回用于判断 Run 是否真的发生可观察变化的稳定快照。

        该快照只存在于当前投影调用，不写入执行状态或 checkpoint。Trace 事件 ID、
        步骤状态和引用型 State 的变化都会触发版本推进；同一 commit 的重放如果没有
        修复任何缺失投影，则不会无意义地改变 ``updatedAt``。
        """
        steps = [
            {
                "stepId": step.step_id,
                "status": step.status.value,
                "startedAt": step.started_at.isoformat() if step.started_at else None,
                "completedAt": step.completed_at.isoformat() if step.completed_at else None,
                "error": step.error,
            }
            for step in run.steps
        ]
        return json.dumps(
            {
                "state": state.model_dump(by_alias=True, mode="json"),
                "completedStepIds": list(run.completed_step_ids),
                "activeStepIds": list(run.active_step_ids),
                "currentStepId": run.current_step_id,
                "steps": steps,
                "traceEventIds": [event.event_id for event in run.trace],
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )

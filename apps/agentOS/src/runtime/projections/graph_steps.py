"""Synchronize live Run steps and reconstruct frozen graph projections."""

from components.executor import ACGNodeRunner
from contracts.acg.schema import RuntimeBlueprintSpec
from contracts.workflow import RuntimeRunRecord, WorkflowStep


def sync_run_steps_to_acg(
    run: RuntimeRunRecord,
    blueprint: RuntimeBlueprintSpec,
) -> None:
    """让 RuntimeRunRecord 的步骤列表与最终 ACG 蓝图保持一致。"""
    existing = {step.step_id: step for step in run.steps}
    agents_by_step: dict[str, list] = {}
    for binding in blueprint.resource_plan.bindings:
        agents_by_step.setdefault(binding.step_id, []).append(binding)
    synced: list[WorkflowStep] = []
    for node in blueprint.step_nodes():
        agents = agents_by_step.get(node.node_id, [])
        if len(agents) != 1:
            raise ValueError(
                f"ACG step {node.node_id} requires exactly one AgentBindingSpec"
            )
        agent_name = agents[0].planned_agent_id
        # Blueprint 是规划期唯一真源。这里把记忆策略复制到本次运行步骤，后续
        # 即使蓝图对象被修改，也不能反向改变已创建 run 的读取、写入和预算边界。
        node_input = dict(node.input_spec)
        if run.input.get("reasoningEffort"):
            node_input["reasoningEffort"] = run.input["reasoningEffort"]
            node_input["reasoningPolicyReason"] = "run_explicit"
        elif node.metadata.get("reasoningEffort"):
            node_input["reasoningEffort"] = node.metadata["reasoningEffort"]
            node_input["reasoningPolicyReason"] = node.metadata.get(
                "reasoningPolicyReason", "planner_policy"
            )
        memory_policy = node.metadata.get("memoryPolicy")
        if memory_policy is not None:
            if not isinstance(memory_policy, dict):
                raise ValueError(f"ACG step {node.node_id} memoryPolicy must be an object")
            memory_policy = dict(memory_policy)
            evolved_budget = (run.execution_state.get("evolutionPolicy") or {}).get(
                "budget_adjustment:memory_token_budget"
            )
            if evolved_budget is not None:
                if (
                    not isinstance(evolved_budget, (int, float))
                    or isinstance(evolved_budget, bool)
                    or evolved_budget <= 0
                ):
                    raise ValueError("active evolution memory token budget must be positive")
                memory_policy["tokenBudget"] = int(evolved_budget)
                run.execution_state.setdefault("appliedEvolutionPolicy", {})[
                    "memoryTokenBudget"
                ] = int(evolved_budget)
            # 在 prepare_run 冻结前立即校验并标准化策略。这样错误配置不会等到
            # 节点已经调用 Agent 后才暴露；保存到运行的快照始终采用读写分离格式。
            normalized = ACGNodeRunner._memory_policy({"memoryPolicy": memory_policy})
            node_input["memoryPolicy"] = {
                "policyId": normalized["policyId"],
                "read": normalized["read"],
                "readTypes": [item.value for item in normalized["readTypes"]],
                "write": normalized["write"],
                "writeType": (
                    normalized["writeType"].value
                    if normalized["writeType"] is not None
                    else None
                ),
                "limit": normalized["limit"],
                "tokenBudget": normalized["tokenBudget"],
                "requireAudit": normalized["requireAudit"],
            }
        step = existing.get(node.node_id)
        if step is None:
            step = WorkflowStep(
                stepId=node.node_id,
                name=node.name or node.node_id,
                agentName=agent_name,
                capability=node.capability,
                goal=node.goal,
                acceptanceCriteria=list(node.acceptance_criteria),
                sourceRefs=list(node.source_refs),
                logicalRole=node.logical_role,
                input=node_input,
                outputSpec=dict(node.output_spec),
                reviewRequired=node.review_required,
                maxRetries=node.retry_limit,
                timeout=node.timeout,
                priority=node.priority,
            )
        else:
            step.name = node.name or step.name
            step.agent_name = agent_name
            step.capability = node.capability
            step.goal = node.goal
            step.acceptance_criteria = list(node.acceptance_criteria)
            step.source_refs = list(node.source_refs)
            step.logical_role = node.logical_role
            step.input = node_input
            step.output_spec = dict(node.output_spec)
            step.requires_review = node.review_required
            step.max_retries = node.retry_limit
            step.timeout = node.timeout
            step.priority = node.priority
        synced.append(step)

    run.steps = synced
    step_ids = {step.step_id for step in synced}
    if run.current_step_id not in step_ids:
        run.current_step_id = synced[0].step_id if synced else None


def project_frozen_graph_steps(run, blueprint):
    # The initial compilation recipe uses only the sealed blueprint. Reuse its
    # existing projector while retaining the source steps' execution history.
    view = run.model_copy(deep=True, update={"input": {}, "execution_state": {}})
    sync_run_steps_to_acg(view, blueprint)
    return view


def restore_revision_source_steps(source_run, source_blueprint, candidate_blueprint, *, protected_step_ids):
    """Rebuild retired/rewired pending source steps from their frozen graph.

    Activation replaces only the candidate projection. The source view is used
    solely for the accepted provenance and safe-cut verification; completed or
    otherwise evidenced work must retain every byte of its execution history.
    """
    source_nodes = {node.node_id: node for node in source_blueprint.step_nodes()}
    candidate_nodes = {node.node_id: node for node in candidate_blueprint.step_nodes()}
    source_bindings = {binding.step_id: binding for binding in source_blueprint.resource_plan.bindings}
    candidate_bindings = {binding.step_id: binding for binding in candidate_blueprint.resource_plan.bindings}
    rewritten = {node_id for node_id, node in source_nodes.items()
        if node != candidate_nodes.get(node_id) or source_bindings.get(node_id) != candidate_bindings.get(node_id)}
    if rewritten & set(protected_step_ids):
        raise ValueError("historical source reconstruction cannot change protected work")
    if not rewritten:
        return
    current = {step.step_id: step for step in source_run.steps}
    candidate = {step.step_id: step for step in project_frozen_graph_steps(source_run, candidate_blueprint).steps}
    for node_id in rewritten & current.keys():
        if current[node_id] != candidate.get(node_id):
            raise ValueError("rewritten candidate step differs from its frozen projection")
    frozen = {step.step_id: step for step in project_frozen_graph_steps(source_run, source_blueprint).steps}
    source_run.steps = [frozen[node_id] if node_id in rewritten else current[node_id] for node_id in source_nodes]


def restore_initial_source_steps(source_run, blueprint):
    """Reconstruct the formal v1 recipe for validation of historical sources.

    Earlier revision activations reapplied Run reasoning/evolution preferences
    to existing steps. This view is never persisted or executed; the accepted
    source fingerprint must still prove every reconstructed byte.
    """
    if blueprint.version == 1 and blueprint.metadata.get("initialCommitId"):
        view = project_frozen_graph_steps(source_run, blueprint)
        legacy = source_run.model_copy(deep=True)
        sync_run_steps_to_acg(legacy, blueprint)
        frozen_inputs = {step.step_id: step.input for step in view.steps}
        legacy_inputs = {step.step_id: step.input for step in legacy.steps}
        for step in source_run.steps:
            if step.step_id in frozen_inputs and step.input == legacy_inputs[step.step_id]:
                # Undo only a recognized legacy preference overlay. Preserve
                # unrelated input/semantic changes for the frozen hash to reject.
                step.input = frozen_inputs[step.step_id]

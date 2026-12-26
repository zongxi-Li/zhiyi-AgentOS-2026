"""Planning parsimony and backward-compatible budget audit metadata.

1. 任务数预算用于审计，不向模型指定任务数区间；
2. 计划 metadata 必须记录预算三元组（budgetRange/actualTaskCount/withinBudget），
   只观测不拦截；
3. 确定性降级路径不得为凑预算而注水任务数。
"""

from __future__ import annotations

import re

from components.planner.complexity import PLANNING_BUDGETS
from components.planner.task_decomposer import TASK_DECOMPOSITION_PROMPT_VERSION, TaskDecomposer
from adapters.model.prompt_runtime import planner_system_prompt
from contracts.acg.schema import ComplexityLevel
from contracts.acg.semantic_profile import TaskSemanticProfile
from support.packs.native_capabilities import build_default_capability_catalog


class _PlanLLM:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.calls: list[dict] = []

    def generate_json(self, prompt: str, schema: dict, **kwargs) -> dict:
        self.calls.append({"prompt": prompt, "schema": schema, **kwargs})
        return self.payload


def _profile(level: ComplexityLevel = ComplexityLevel.EXTREME) -> TaskSemanticProfile:
    return TaskSemanticProfile(
        primaryGoal="Produce and compare three independently testable solution candidates",
        requiredCapabilities=["task_understanding"],
        estimatedComplexity=level,
        rawIntent="three alternatives and comparison",
    )


_PAYLOAD = {
    "tasks": [
        {
            "key": "understand",
            "title": "Understand",
            "objective": "Define the mission comparison boundary",
            "capabilityId": "task_understanding",
            "acceptanceCriteria": ["Mission boundary is explicit"],
        }
    ],
    "relations": [],
}


def _budget(level: ComplexityLevel) -> tuple[int, int]:
    lo, hi = PLANNING_BUDGETS[level]
    return int(lo), int(hi)


def test_prompt_does_not_target_task_count() -> None:
    system = planner_system_prompt()
    assert "Do not optimize solely for task count." in system
    target = re.compile(r"\b\d+\s*(?:(?:[-–]|to)\s*\d+\s*)?(?:semantic\s+)?tasks?\b", re.I)
    assert not target.search(system)
    for level in (ComplexityLevel.COMPLEX, ComplexityLevel.EXTREME):
        prompt = TaskDecomposer(build_default_capability_catalog(), None).build_prompt(
            profile=_profile(level),
            task_input={},
        )
        assert not target.search(prompt)
        assert TASK_DECOMPOSITION_PROMPT_VERSION in prompt


def test_model_plan_records_budget_audit_triple() -> None:
    llm = _PlanLLM(_PAYLOAD)
    plan = TaskDecomposer(build_default_capability_catalog(), llm).decompose(
        mission_id="mission_0123456789ab",
        profile=_profile(ComplexityLevel.EXTREME),
        strategy="dynamic_generation",
        task_input={},
        use_llm=True,
    )
    budget = plan.metadata["planningBudget"]
    lo, hi = _budget(ComplexityLevel.EXTREME)
    assert budget["budgetRange"] == [lo, hi]
    assert budget["actualTaskCount"] == len(plan.nodes)
    assert budget["withinBudget"] is (lo <= len(plan.nodes) <= hi)


def test_deterministic_fallback_is_audited_but_not_inflated() -> None:
    plan = TaskDecomposer(build_default_capability_catalog(), None).decompose(
        mission_id="mission_0123456789ab",
        profile=_profile(ComplexityLevel.EXTREME),
        strategy="dynamic_generation",
        task_input={},
        use_llm=False,
    )
    capabilities = set(_profile().required_capabilities)
    # 每个必需能力恰好一个任务：降级路径按能力枚举，不为凑 EXTREME 预算注水。
    assert len(plan.nodes) == len(capabilities)
    assert plan.metadata["degraded"] is True
    budget = plan.metadata["planningBudget"]
    lo, hi = _budget(ComplexityLevel.EXTREME)
    assert budget["budgetRange"] == [lo, hi]
    assert budget["actualTaskCount"] == len(plan.nodes)
    assert budget["withinBudget"] is False

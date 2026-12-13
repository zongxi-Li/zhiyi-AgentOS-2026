# 规划器 · planner

[部件索引](../README.md) · [内核分层](../../README.md) · [运行时](../../runtime/README.md)

把任务目标、材料与可用能力组织为可验证的计划和 ACG 蓝图。读代码时先区分初始规划、运行中的修订、执行包编译这三个时点。

## 源码阅读顺序

1. 从 [PlanningEngine.plan](service.py) 看输入选择与 `PlanResult`，再读 [SemanticPlanner](semantic_planner.py) 的能力和模板路径。任务分解见 [TaskDecomposer](task_decomposer.py)。
2. [lowering_input](lowering_input.py) 整理计划输入，[ACGLowerer.lower](acg_lowerer.py) 构造蓝图。[结构校验](acg_validation.py) 和 [语义校验](acg_semantic_validator.py) 分别检查结构与计划语义。
3. [ACGPackageCompiler.compile_package](package_compiler.py) 编译绑定规格、通信、记忆和证据要求。[执行器编译入口](../executor/compiler.py) 负责构建执行图。运行时资源租约归 [ResourceBinder](../resource/allocation/binder.py)。
4. 修订沿 [语义补丁](semantic_patch.py)、[规划提交](planning_commit.py) 和 [运行时图版本协调](../../runtime/orchestration/graph/graph_revision.py) 排查。提案、版本提交与实际切换运行图是不同操作。

## 排查与扩展

若任务计划里有一步而执行图缺失，先保留 TaskPlan 与蓝图，检查语义可达性及依赖，再确认运行采用的版本。增加策略时为模板、能力规划和修订分别保留回归样例。HTN、滚动规划与 ReAct 的启用条件分别见 [htn](htn.py)、[horizon](horizon.py)、[react_loop](react_loop.py)。

## 验证

从仓库根目录按[测试说明](../../../../../TEST/README.md)运行 [acg_lowerer_contract](../../../../../TEST/tests/components/planner/test_acg_lowerer_contract.py)、[acg_semantic_preservation](../../../../../TEST/tests/components/planner/test_acg_semantic_preservation.py)、[graph_revision_commit](../../../../../TEST/tests/components/planner/test_graph_revision_commit.py)。

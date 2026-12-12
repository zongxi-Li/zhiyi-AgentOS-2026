# 工程管理器 · mission

[部件索引](../README.md) · [内核分层](../../README.md) · [运行时](../../runtime/README.md)

一个 Mission 可以经历多次 Run。先确定工程和目标，再查某次运行的绑定、状态和产物。重跑时保留旧 Run 的历史，查询文件或步骤时同时确认两个标识。

## 源码阅读顺序

1. [MissionManager](service.py) 创建工程，通过 [WorkflowRegistry](store.py) 查找并绑定工作流定义。运行记录的持久化接口另见 [WorkflowStore](../../support/stores/workflow_store.py)。
2. [MissionSemanticService](semantic_service.py) 管理语义提交、权限和修订决定。[解析器](semantic_resolver.py) 解析并冻结输入，[planner_input](planner_input.py) 生成规划输入。
3. [StateMachine](state_machine.py) 判断状态转移。[进度计算](scheduler.py) 根据步骤汇总进度。图上的就绪选择归[调度器](../scheduler/README.md)。
4. [身份生命周期](identity_lifecycle.py) 关联 Mission、Task、Blueprint、Run 和 Attempt。跨版本修订的决定与回执见 [mission_revision](mission_revision.py)。

## 排查与扩展

历史标签页显示了新目录时，从 [HTTP 文件入口](../../../../agent/app/api/mission_workspace_files.py) 沿 `runId` 查到 Run 的 `workspaceBinding`。动态授权模式下，多个 Run 并存且未指定目标会返回 409。不要用界面当前目录回填历史记录。

增加状态时同时检查合法转移、进度投影和旧记录读取。只改页面标签会让列表与执行结果出现分歧。

## 验证

从仓库根目录按[测试说明](../../../../../TEST/README.md)运行 [mission_semantic_convergence](../../../../../TEST/tests/runtime/test_mission_semantic_convergence.py)、[mission_revision_store](../../../../../TEST/tests/support/test_mission_revision_store.py)、[workflow_store_contract](../../../../../TEST/tests/support/test_workflow_store_contract.py)。

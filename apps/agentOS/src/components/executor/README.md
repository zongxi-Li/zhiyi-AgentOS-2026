# 执行器 · executor

[部件索引](../README.md) · [内核分层](../../README.md) · [运行时](../../runtime/README.md)

将通过编译的图转为具体的状态推进和节点调用。排查一次执行时同时保留 Run、步骤、尝试和提交标识，避免把两次重试的产物混在一起。

## 源码阅读顺序

1. [ACGGraphCompiler](compiler.py) 继承[包编译器](../planner/package_compiler.py)，由 `build_execution_graph` 构建运行图。[ACGStateGraph](state_graph.py) 提供声明式构图入口。
2. [ACGExecutionGraph](graph.py) 的 `run` 和 `resume` 分别用于执行和恢复。`ready_steps` 委派[调度器](../scheduler/README.md)选择步骤。运行时在 [acg_execution](../../runtime/orchestration/execution/acg_execution.py) 装配执行回调、资源绑定和租约。
3. [ACGNodeRunner](node_runner.py) 组织节点输入、通信、记忆和证据处理。检查并行步骤输入时从 `prepare_superstep` 进入，再读 [记忆输入](memory_input.py) 和 [执行指导](execution_guidance.py)。
4. [值存储接口](value_store.py) 按引用读写 output、ContextPack 和图补丁。[正文存储](value_storage.py) 处理正文位置及回收，[孤立数据清理](orphan_cleaner.py) 是独立维护操作。

## 排查与扩展

输出引用存在却无法读取时，先查所属 Run、引用种类和正文记录。节点恢复后输入变化时对照输入快照与记忆检索记录。增加节点能力时分别覆盖编译、并行推进、失败结算和恢复重放。

## 验证

从仓库根目录按[测试说明](../../../../../TEST/README.md)运行 [acg_execution_graph](../../../../../TEST/tests/test_acg_execution_graph.py)、[compiler_determinism](../../../../../TEST/tests/components/executor/test_compiler_determinism.py)、[node_input_snapshot](../../../../../TEST/tests/components/executor/test_node_input_snapshot.py)、[acg_failure_settlement](../../../../../TEST/tests/runtime/test_acg_failure_settlement.py)。

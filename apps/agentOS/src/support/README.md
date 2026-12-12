# 工作流存储与公共支撑

[内核分层](../README.md) · [测试导航](../../../../TEST/README.md)

[WorkflowStore](stores/workflow_store.py) 定义运行记录接口。[内存实现](stores/memory_workflow_store.py) 用于轻量组合，[SQLite 实现](stores/sqlite_workflow_store.py) 负责持久化。重启扫描 `iter_restart_runs` 先记录候选 ID，再读取运行记录。批大小控制每次读取量。

| 场景 | 源码 |
| --- | --- |
| 语义与计划 | [工程语义](stores/mission_semantic_store.py) · [规划提交](stores/planning_commit_store.py) |
| 激活、交接和派发 | [激活](stores/graph_activation_store.py) · [交接](stores/graph_handoff_store.py) · [许可](stores/execution_permit_store.py) · [派发](stores/execution_dispatch_store.py) |
| 并发与超时 | [运行锁](run_locks.py) · [执行围栏](run_execution_fence.py) · [超时](work_timeouts.py) |
| 发现与注册 | [Pack](packs/registry.py) · [Skill](skills/registry.py) · [能力](capability_registry.py) |

新增查询先约定过滤条件、排序、所有者与返回值复制语义，再对两种实现运行 [存储合同测试](../../../../TEST/tests/support/test_workflow_store_contract.py)。V2 实体仓储见 [storage](../storage/README.md)。

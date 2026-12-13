# 运行编排

[运行时](../README.md) · [部件](../../components/README.md) · [Python 协调器](../../../../agent/app/execution/coordinator.py)

[workflow.py](workflow.py) 是查找用例的起点。先按函数名定位，再跟随委派进入子目录。下表按操作组织，查询不会触发整条执行路径。

| 关注点 | 用例与源码 |
| --- | --- |
| 创建与准备 | `create_mission`、`prepare_run` 管理任务起点。初始来源见 [initial_planning_sources](planning/initial_planning_sources.py) |
| 规划与等待 | [planning_loop](planning/planning_loop.py)、[planning_wait](planning/planning_wait.py) 管理多轮决策和等待条件。提交协调见 [planning_commit](planning/planning_commit.py) |
| 图版本 | 从 [revision](graph/graph_revision.py)、[materialization](graph/graph_materialization.py)、[activation](graph/graph_activation.py) 到 [handoff](graph/graph_handoff.py)，分别查修订、物化、激活与交接记录 |
| 执行 | `execute_prepared_run` 协调执行。[ACGExecutionService.execute](execution/acg_execution.py) 组装节点回调，[事件投影](execution/event_projection.py) 更新步骤、轨迹和阶段记忆，[状态持久化](execution/state_persistence.py) 协调保存 |
| 步骤状态 | [图步骤投影](../projections/graph_steps.py) 按蓝图同步步骤，[状态机](../../components/mission/state_machine.py) 校验迁移并记录首次开始和完成时间 |
| 身份一致性 | [identity_projection](identity/identity_projection.py) 和 [reconciliation](identity/reconciliation.py) 处理身份投影及对账 |
| 人工审核 | [审核服务](review/service.py) 处理决定与冲突，工作区审核另见 [workspace_review](review/workspace_review.py) |
| 恢复 | `resume_from_checkpoint` 处理显式恢复。[runtime_recovery](execution/runtime_recovery.py) 处理运行中断，[permit_recovery](execution/permit_recovery.py) 检查受许可步骤的恢复条件 |

## 一次正常执行如何推进

图中跟踪已获得执行准入的 Run，以首次执行且成功完成的步骤为例。运行时把资源绑定封装在节点回调中，执行图每轮只选择当前就绪的步骤。并行步骤可分别申请资源。

```mermaid
sequenceDiagram
    participant R as 运行时
    participant G as 执行图
    participant S as 图调度器
    participant B as 资源器
    participant N as 节点执行器
    R->>G: astream 传入执行状态与回调
    loop 仍有步骤可推进
        G->>S: select_ready_steps
        S-->>G: 本轮就绪步骤
        G-->>R: nodes_scheduled
        G->>R: 调用就绪步骤的执行回调
        R->>B: wait_ready 申请资源
        B-->>R: 返回绑定与租约
        R->>N: 使用绑定执行节点
        N-->>R: 返回执行结果与引用
        R->>B: 释放绑定
        R-->>G: 返回步骤结果
        G-->>R: superstep_completed
    end
```

入口见 [ACGExecutionService](execution/acg_execution.py) 的 `execute` 和 `_ready_node_runner`。资源不足或拒绝时的分支见[调度图](../../components/scheduler/README.md)。

## 为什么有图却没有启动

在使用显式授权和派发的路径上，图已激活、允许执行和派发已被接受是三个不同的事实。按 Run 对照 [执行许可](execution/execution_permit.py)、[派发记录](../../support/stores/execution_dispatch_store.py) 与协调器。检查启动恢复时要保留原有交接边界。只凭一个可见图或一条许可记录重新启动可能造成重复执行。

修改这条链时，先跑 [派发准入](../../../../../TEST/tests/runtime/test_dispatch_admission.py)、[激活](../../../../../TEST/tests/components/planner/test_graph_activation.py) 和 [失败结算](../../../../../TEST/tests/runtime/test_acg_failure_settlement.py)。

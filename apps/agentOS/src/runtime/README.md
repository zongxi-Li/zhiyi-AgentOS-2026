# 运行时

[内核源码](../README.md) · [部件索引](../components/README.md) · [运行编排](orchestration/README.md)

[ExecutionRuntime](workflow_runtime.py) 是唯一公开的执行入口。它继承 [RuntimeApplication](orchestration/workflow.py) 的任务编排实现。内核默认装配与 Python 服务装配使用同一个运行时类型，区别在于注入的依赖。

| 入口 | 用途 |
| --- | --- |
| [composition](composition/default_runtime.py) | 内核默认装配，依赖集合见 [dependencies](composition/dependencies.py)。服务端选择具体模型和存储时还要查 [wiring](../../../agent/app/execution/wiring.py) |
| [orchestration](orchestration/README.md) | 从工程创建、计划、图版本、执行到审核和恢复的跨部件用例 |
| [events](events/live_events.py) | 跟踪在线运行事件的发布与消费 |
| [projections](projections/queries.py) | 查询与显示模型。工作台聚合另见 [workspace](projections/workspace.py) |
| [compatibility](compatibility/execution_migration.py) | 识别与处理历史执行记录的兼容问题 |

## 三种常见排查路线

- **应用启动失败**。从 [服务生命周期](../../../agent/app/lifespan.py) 进入装配，核查 [ApplicationSetup](composition/app_setup.py) 与资源释放顺序。
- **任务停住**。按 Run 查持久化状态，再看[协调器](../../../agent/app/execution/coordinator.py)是否有活动任务。等待审核、等待资源和等待接管的恢复条件不同。
- **界面与实际状态不一致**。依次核对 Run、[工作台投影](projections/workspace.py)和[网关字段投影](../../../backend/src/gateway-projections.ts)。字段在网关丢失时，无需修改执行图。

验证见 [运行时命名](../../../../TEST/tests/runtime/test_architecture_naming.py)、[应用装配](../../../../TEST/tests/runtime/test_app_setup.py) 与 [工作台投影](../../../../TEST/tests/runtime/test_workspace_projection.py)。

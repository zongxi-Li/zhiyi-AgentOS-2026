# 跨部件合同

[内核分层](../README.md) · [测试导航](../../../../TEST/README.md)

先定位数据穿过的边界，再找到两端使用的同一个类型。

| 数据 | 定义 | 下一步 |
| --- | --- | --- |
| 工程、工作流与运行记录 | [workflow](workflow.py)、[mission_semantic](mission_semantic.py) | [工程管理器](../components/mission/README.md) |
| 计划、蓝图与编译包 | [任务](task.py)、[ACG](acg/schema.py)、[编译包](compiled_acg.py) | [规划器](../components/planner/README.md) |
| 许可、上下文与证据 | [执行许可](execution_permit.py)、[执行上下文](execution_context.py)、[执行证据](execution_evidence.py) | [执行器](../components/executor/README.md) |
| 通信、记忆与治理 | [通信](communication.py)、[记忆](memory.py)、[治理](governance.py) | [节点执行](../components/executor/node_runner.py) |
| 外部能力与文件执行 | [能力](capability.py)、[本地运行时](local_runtime.py) | [适配器](../adapters/README.md) |

跨边界字段变化时，核对别名、历史 JSON 反序列化和 [stable_digest](stable_digest.py) 的使用点。影响蓝图时验证 [编译确定性](../../../../TEST/tests/components/executor/test_compiler_determinism.py)，HTTP 字段还要核对 [网关投影](../../../backend/src/gateway-projections.ts)。

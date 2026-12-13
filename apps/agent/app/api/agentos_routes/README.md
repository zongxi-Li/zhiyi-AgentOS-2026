# AgentOS 分组路由

[应用层](../../README.md) · [路由入口](../agentos.py) · [执行协调器](../../execution/coordinator.py)

`create_router` 统一设置 `/agentos/v2` 前缀，按顺序注册各组处理函数。需要校验任务归属、查询身份记录或检查运行权限的路由，从入口接收对应的检查函数。注册顺序影响固定路径与参数路径的匹配。

| 要查的行为 | 从这里读 |
| --- | --- |
| 请求字段和响应整理 | [请求模型](requests.py) · [投影](projections.py) |
| 资源与 Agent 管理 | [资源](resources.py) · [Agent](agents.py) |
| 任务上下文和工作区 | [材料](materials.py) · [工作区](workspace.py) · [语义操作](semantics.py) |
| 运行查询和状态变更 | [Run 与图历史](runs.py) · [运行命令](run_commands.py) · [审核](review.py) |
| 执行结果和诊断 | [产物与下载](artifacts.py) · [观测](observations.py) · [演进](evolution.py) |
| 工作台对话 | [Copilot](copilot.py) |

新增接口时检查现有访问条件和响应结构。回归用例见 [AgentOS API](../../../tests/test_agentos_api.py) 和 [图历史](../../../tests/test_agentos_graph_history.py)。

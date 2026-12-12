# 外部系统适配

[内核分层](../README.md) · [测试导航](../../../../TEST/README.md)

从外部交互类型选择入口。实际使用的实现由 [Python 应用装配](../../../agent/app/execution/wiring.py) 和运行时依赖决定。

| 分组 | 入口 | 关注点 |
| --- | --- | --- |
| model | [协议](model/protocols.py) · [注册模型](model/registered_runtime.py) | 模型调用和结构化响应 |
| agent | [调用](agent/invocation.py) · [资源执行](agent/resource_execution.py) | 已选 Agent 如何执行 |
| tool | [Hands HTTP](tool/hands_http.py) | 工具输入与结果转换 |
| retrieval | [外部检索](retrieval/external.py) | 检索服务接入 |
| transport | [本地运行时客户端](transport/local_runtime.py) | 调用、授权与传输 |
| kernel | [rCore 后端](kernel/rcore_backend.py) · [RPC](kernel/rpc_v1.py) · [工具提供方](kernel/tool_provider.py) | Guest 能力与宿主协议 |

Guest 联调时先确认连接和握手，再对照工具层返回。区分 [模拟 Guest](kernel/mock_guest.py)、[适配器测试](../../../../TEST/tests/test_rcore_kernel_adapter.py) 和 [QEMU 用例](../../../agent/tests/test_chat_rcore_qemu.py)。真实内核源码和启动环境独立维护。

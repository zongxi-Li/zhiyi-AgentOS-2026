# 环境器 · environment

[部件索引](../README.md) · [内核分层](../../README.md) · [运行时](../../runtime/README.md)

按数据流选择子模块。正文按内容清单管理，受限操作交给 Hands，聊天历史压缩由 compact 处理。三个模块各自维护接口与测试。

## 源码阅读顺序

| 模块 | 入口 | 维护范围 |
| --- | --- | --- |
| [content](content/README.md) | [store.py](content/store.py) | 清单、分片、读取与装配 |
| [hands](hands/README.md) | [Hands HTTP 适配](../../adapters/tool/hands_http.py) | 通过工具能力访问文件和子进程 |
| [compact](compact/README.md) | [engine.ts](compact/src/engine.ts) | 分段、预算检查和上下文压缩 |

## 排查与扩展

文件访问异常时，先区分 [Mission 的工作区授权](../../../../agent/app/execution/workspace_authority.py)、[Electron 宿主](../../../../desktop/electron/README.md) 与 [rCore Guest 适配](../../adapters/README.md)。三者的目录与可用能力由各自的入口决定。

Hands 和 compact 各有独立的 Node 依赖。跨进程改动还需在 [Python 应用测试](../../../../agent/tests/) 中覆盖正常返回、取消和超时。

## 验证

从仓库根目录按[测试说明](../../../../../TEST/README.md)运行 [manifest_store](../../../../../TEST/tests/components/content/test_manifest_store.py)、[local_runtime](../../../../../TEST/tests/components/resource/test_local_runtime.py)。

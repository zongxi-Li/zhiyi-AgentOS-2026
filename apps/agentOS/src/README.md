# AgentOS 内核源码

[应用入口](../../README.md) · [内核设计与环境](../README.md) · [五平面对照](../../../docs/架构设计/README.md) · [测试导航](../../../TEST/README.md)

系统使用单一执行内核。[身份图](../docs/AgentOS身份图规范.md)记录任务、运行和执行结果之间的关系。

从一次任务开始读，先打开 [ExecutionRuntime](runtime/workflow_runtime.py)，再进 [RuntimeApplication](runtime/orchestration/workflow.py) 找 `prepare_run` 或 `execute_prepared_run`。只想改一种行为时，直接在下表找归属。

| 模块 | 主要问题 | 首个阅读入口 |
| --- | --- | --- |
| [contracts](contracts/README.md) | 跨部件传递什么数据 | [工作流记录](contracts/workflow.py) |
| [domain](domain/README.md) | 哪些实体和生命周期规则必须一致 | [实体模型](domain/models.py) |
| [components](components/README.md) | 具体规则由哪个部件实现 | [13 个部件按问题索引](components/README.md) |
| [runtime](runtime/README.md) | 哪个用例调用这些部件，如何推进或恢复 | [运行编排](runtime/orchestration/README.md) |
| [adapters](adapters/README.md) | 如何调用模型、工具和 Guest | [内核适配协议](adapters/kernel/protocols.py) |
| [storage](storage/README.md) | 如何保存 身份实体与附件元数据 | [SQLiteIdentityStorage](storage/sqlite.py) |
| [support](support/README.md) | 工作流记录、操作回执与并发如何管理 | [工作流存储](support/stores/workflow_store.py) |
| [tools](tools/README.md) | 如何序列化与导出计算图 | [ACGToolsService](tools/service.py) |

## 依赖方向

下图标注关键依赖，省略部件内部接口和辅助函数。Python 应用在[装配入口](../../agent/app/execution/wiring.py)选择具体实现。

```mermaid
flowchart TD
    App[Python 应用] --> Run[runtime 编排]
    App --> Ad[adapters 外部接入]
    Run --> Parts[components 业务部件]
    Run --> Sup[support 工作流存储与并发]
    Parts --> Contracts[contracts 数据合同]
    Parts --> Domain[domain 实体与接口]
    Store[storage 仓储实现] --> Domain
    Ad --> Contracts
```

[架构测试](../../../TEST/tests/architecture/test_directory_convergence.py)限制 `contracts` 和 `domain` 对 components、runtime、adapters 和 storage 的反向导入，并固定部件与运行时分组。涉及隐私与拆分推理的代码统一从 [components/safe](components/safe/README.md) 进入。以 Git 跟踪的源码为准，本地缓存可能保留旧目录名。

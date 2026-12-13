# 身份存储

[内核分层](../README.md) · [测试导航](../../../../TEST/README.md)

[SQLiteIdentityStorage](sqlite.py) 管理独立连接、版本检查和事务。[schema](schema.py) 定义表，[repositories](repositories.py) 实现实体与附件元数据的存取。[工作区投影修订](workspace_projection.py) 为实体库和工作流库提供共用的 SQLite 修订机制。工作流记录的[接口](../support/stores/workflow_store.py)、[内存实现](../support/stores/memory_workflow_store.py)和 [SQLite 实现](../support/stores/sqlite_workflow_store.py) 位于公共支撑层。

现有服务沿用 `identity_v2.sqlite3` 和 `workflow_runs_v2` 等物理名称，独立使用身份仓储时沿用 `data/agentos_v2.sqlite3`。这些名称用于打开已有数据。身份关系见[身份图规范](../../docs/AgentOS身份图规范.md)。

## 按对象选择查询入口

同一个 Run 可能同时有身份记录、工作流状态、输出引用和检查点。图中箭头表示查询入口，框内的存储名称表示职责划分。

```mermaid
flowchart LR
    Chat["OScode 对话"]
    Chat -->|会话与消息| PG[("PostgreSQL")]
    Chat -->|模型协议记录| Session[("协议会话 SQLite")]
    Task["Mission 与 Run"]
    Task -->|身份与附件元数据| Entity[("身份仓储")]
    Task -->|状态与派发| Workflow[("工作流与派发存储")]
    Task -->|输出引用| Value[("执行值存储")]
    Task -->|检查点版本| Snapshot[("检查点存储")]

    classDef chat fill:#eaf2ff,stroke:#547db6,color:#183b71
    classDef run fill:#e6f6f1,stroke:#398476,color:#115346
    class Chat,PG,Session chat
    class Task,Entity,Workflow,Value,Snapshot run
```

| 要找的数据 | 入口 |
| --- | --- |
| 身份、工程实体和附件元数据 | [仓储实现](repositories.py) · [身份生命周期](../components/mission/identity_lifecycle.py) |
| 工作流 Run、规划提交与派发 | [support/stores](../support/README.md) |
| 大正文与引用 | [执行值存储](../components/executor/value_store.py) · [正文管理](../components/executor/value_storage.py) |
| 恢复快照 | [检查点](../components/recovery/checkpoint.py) |
| 产品会话和消息 | [后端数据库访问](../../../backend/src/db.ts) |

排查同一 Run 的不同显示结果时先核对 [投影修订](workspace_projection.py) 与 [身份对账](../runtime/orchestration/identity/reconciliation.py)。修改表结构要验证已有数据库的打开路径和新库初始化，参见 [身份图测试](../../../../TEST/tests/runtime/test_identity_graph_runtime.py)。

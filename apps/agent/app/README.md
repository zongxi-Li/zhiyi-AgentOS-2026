# Python 应用模块

[应用导航](../../README.md) · [安装与启动](../README.md) · [内核](../../agentOS/src/README.md)

先读 [main](main.py) 的路由注册和 [lifespan](lifespan.py) 的启动、失败清理与关闭过程。判断某条能力能否被调用时需要同时确认路由、服务装配和运行配置。

| 场景 | 入口 | 关键分界 |
| --- | --- | --- |
| Mission 与 Run | [路由入口](api/agentos.py) · [分组路由](api/agentos_routes/README.md) · [控制接口](api/agentos_c2.py) | 请求校验和访问检查在应用层，执行规则见[运行编排](../../agentOS/src/runtime/orchestration/README.md) |
| 工作区 | [文件路由](api/mission_workspace_files.py) · [授权](execution/workspace_authority.py) | 列表、预览与保存须指向同一 Run。动态授权按调用重新解析 |
| 装配 | [execution/runtime](execution/runtime.py) · [wiring](execution/wiring.py) | 前者提供稳定导入，后者配置模型、存储、Pack 与外部依赖 |
| 进程内执行 | [coordinator](execution/coordinator.py) | 启动恢复、任务持有和关闭；图状态交给内核 |
| OScode | [chat](api/chat.py) · [协议会话](llm/chat_session.py) · [收件箱](api/chat_inbox.py) | 流式请求、协议历史与后续指令各有独立状态 |
| 模型与工具 | [模型配置](ai_engine/model_runtime.py) · [工具运行时](tools/runtime.py) · [权限](tools/permissions.py) | 先核对当前模型、目标工作区与工具目录，再追具体适配器 |

## 联调边界

已有协议会话的普通聊天可以跳过整段历史。若 Python 在执行前发出 `428` 和 `X-Chat-Bootstrap: required`，[网关执行管理器](../../backend/src/chatExecutions.ts) 会加载本轮以前的消息并带上下文重发。这个条件只用于初始化，不能作为任意失败后的重试策略。

```mermaid
sequenceDiagram
    participant G as Fastify 网关
    participant A as Python 聊天接口
    participant S as 协议会话
    participant DB as PostgreSQL
    G->>A: 本轮输入，延迟加载历史
    A->>S: 查询协议记录
    S-->>A: 是否已有历史
    opt 缺少协议历史
        A-->>G: 428，明确要求初始化
        G->>DB: 查询本轮之前的消息
        DB-->>G: 返回历史
        G->>A: 带上下文重新提交
    end
    A-->>G: SSE 回复流
```

验证见 [Mission HTTP](../tests/test_agentos_api.py)、[协调器](../tests/test_execution_coordinator.py)、[聊天历史](../tests/test_chat_compaction.py) 和 [Guest 工具](../tests/test_chat_rcore_kernel_tools.py)。

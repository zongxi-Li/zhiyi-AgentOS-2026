# 从应用入口读知弈

[仓库首页](../README.md) · [总体架构](../docs/架构设计/README.md) · [测试导航](../TEST/README.md)

## 六个应用目录

| 目录 | 职责 | 入口 |
| --- | --- | --- |
| [frontend](frontend/README.md) | Vue 页面、聊天与 Mission 工作台 | [main.ts](frontend/src/main.ts) · [路由](frontend/src/router/index.ts) |
| [desktop](desktop/README.md) | Electron 宿主、窗口、工作区与系统集成 | [主进程](desktop/electron/src/main.ts) · [IPC 合同](desktop/electron/src/lib/ipc-contract.ts) |
| [terminal](terminal/README.md) | 用户的交互式 PTY 会话 | [服务](terminal/src/server.mjs) · [会话](terminal/src/sessions.mjs) |
| [backend](backend/README.md) | Fastify 平台、身份、会话持久化及 Python 网关 | [createApp](backend/src/app.ts) · [网关](backend/src/gateway.ts) |
| [agent](agent/README.md) | FastAPI、模型与工具接入、服务装配和后台任务 | [应用](agent/app/main.py) · [应用模块](agent/app/README.md) |
| [agentOS](agentOS/README.md) | Python 内核、运行时及独立工具引擎 | [源码地图](agentOS/src/README.md) · [13 个部件](agentOS/src/components/README.md) |

## 追踪一次请求

```mermaid
flowchart TB
    UI["Vue 工作台"]
    UI -->|HTTP / SSE| Web["Fastify 网关"]
    UI -->|桌面 IPC| Shell["Electron 主进程"]
    Web -->|会话与消息| DB[("PostgreSQL")]
    Web -->|转发请求| API["FastAPI 应用"]
    API -->|OScode| Chat["聊天与工具运行时"]
    API -->|Mission| Coord["RunExecutionCoordinator"]
    Coord --> Core["ExecutionRuntime"]
    Shell --> Host["终端 Host"]
    Host --> PTY["用户 Shell 会话"]

    classDef app fill:#eaf2ff,stroke:#547db6,color:#183b71
    classDef desktop fill:#f3edff,stroke:#8966bd,color:#4c3178
    classDef execution fill:#e6f6f1,stroke:#398476,color:#115346
    class UI,Web,API,DB app
    class Shell,Host,PTY desktop
    class Coord,Chat,Core execution
```

**聊天回复卡住**。从 [chat store](frontend/src/stores/chat.ts) 查执行 ID，经 [聊天路由](backend/src/chat.ts)、[流与终态](backend/src/chatExecutions.ts) 到 [Python 流式入口](agent/app/api/chat.py)。对话历史与模型协议会话分别保存在平台和 [Python 会话层](agent/app/llm/chat_session.py)。

**工程任务没有推进**。从 [工作台](frontend/src/views/MissionWorkspaceView.vue) 核对 Mission 与 Run，再查 [API](agent/app/api/agentos_v2.py)、[协调器](agent/app/execution/coordinator.py) 和 [运行编排](agentOS/src/runtime/orchestration/README.md)。聊天执行 ID 和 Run ID 分别在两条链中使用。

**工作区文件不一致**。先看[文档来源](frontend/src/workbench/core/documents.ts)选择了 Electron 还是 HTTP。HTTP 经[工作区客户端](frontend/src/services/api/agentos/api/workspace.ts)到[文件路由](agent/app/api/mission_workspace_files.py)。rCore Guest 有独立的[宿主适配器](agentOS/src/adapters/README.md)。

**终端与模型工具**。用户打开的终端由 Electron 连接 PTY 服务。模型文件与命令能力走[工具运行时](agent/app/tools/runtime.py)和对应适配器。两条路径的超时、权限与进程生命周期分别排查。

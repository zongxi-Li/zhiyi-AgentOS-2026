# 知弈 AgentOS Frontend

[应用导航](../README.md) · [工作台](src/workbench/README.md) · [网关](../backend/src/README.md)

从 [main.ts](src/main.ts) 和 [路由](src/router/index.ts) 进入 Vue 应用。根据页面选择下列路径。

| 场景 | 入口 | 继续追踪 |
| --- | --- | --- |
| OScode 聊天 | [ChatView](src/views/ChatView.vue) | [状态与发送](src/stores/chat.ts) · [流式订阅](src/features/chat/executionStream.ts) · [消息展示](src/components/MessageBubble.vue) |
| Mission 工作台 | [MissionWorkspaceView](src/views/MissionWorkspaceView.vue) | [命令与文档](src/workbench/README.md) · [面板](src/components/workbench/) |
| 工作区文件 | [文件树](src/components/workbench/WorkspaceFileExplorer.vue) | [文档来源](src/workbench/core/documents.ts) · [HTTP 客户端](src/services/api/agentos/api/workspace.ts) |

变更接口时核对 [TypeScript 类型](src/services/api/agentos/types/) 与 [网关投影](../backend/src/gateway-projections.ts)。桌面专属功能需同时核对 [IPC 合同](../desktop/electron/src/lib/ipc-contract.ts)。

## 技术栈

- Vue 3
- TypeScript
- Vite
- Element Plus
- Pinia
- Three.js (数字人渲染)

## 安装依赖

```bash
npm ci
```

## 开发

```bash
npm run dev
```

## 构建与测试

```bash
npm run build:web
npm run build:electron
npm test
```

## 项目结构

```
frontend/
├── src/
│   ├── components/  # 组件
│   ├── views/       # 页面
│   ├── stores/      # 状态管理
│   ├── services/    # API服务
│   ├── features/    # 按业务场景组织的逻辑
│   ├── workbench/   # 工作台命令、文档和扩展
│   └── router/      # 路由
```

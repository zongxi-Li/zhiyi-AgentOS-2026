# Mission 工作台

[前端入口](../../README.md) · [应用链路](../../../README.md)

页面是 [MissionWorkspaceView](../views/MissionWorkspaceView.vue)，布局由 [DockingWorkbenchLayout](../components/workbench/DockingWorkbenchLayout.vue) 承载。新增面板先查 [项目贡献注册](contributions/project/index.ts)，再检查 [命令](core/commands.ts) 与组件实际收到的工程上下文。

## 打开和保存同名文件

1. [文件树](../components/workbench/WorkspaceFileExplorer.vue) 发起打开请求，保留 Mission、Run 或桌面工作区标识。
2. [文档服务](core/documents.ts) 根据来源选择原生桥或 [HTTP API](../services/api/agentos/api/workspace.ts)。同一 Mission 下不同 Run 的相同路径可能指向不同文件。
3. [编辑器](../components/workbench/WorkspaceFileEditor.vue) 使用文档版本保存。等待写入期间新增的编辑仍应保留。版本冲突时重新核对磁盘内容和未保存草稿。

变更后验证 [文档缓存与并发保存](core/documents.spec.ts)、[文件树](../components/workbench/WorkspaceFileExplorer.spec.ts) 和 [工作台页面](../views/MissionWorkspaceView.spec.ts)。

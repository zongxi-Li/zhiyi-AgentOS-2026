# ACG 执行工具目录

支持 Function Calling 的 ACG 节点通过 `AgentToolSession` 获取工具。工具定义来自执行适配器，实际目录再由 Run 授权和节点职责收窄，不能只修改提示词或 Agent 的能力标签。

## 已接通的工具

| 来源 | 工具 |
| --- | --- |
| Hands | `fs.read`、`fs.list`、`fs.write`、`fs.patch`、`shell.exec` |
| 只读目录 | `knowledge_search`、`web_search`、`web_extract`、`codebase_search`、`current_datetime`、`industrial_calculator` |
| 节点通信 | `context.list_sources`、`context.read`、`context.read_page`，按已授权上游数据与分页需要提供 |

两个内置 Agent 均声明现有只读工具权限。普通节点在工具服务启用且供应商配置可用时获得相应定义；网络工具仍需配置服务凭据。配置不足不会伪造工具可用。

工作区发现、采集和审查节点保留 `fs.read`、`fs.list` 限制；通信工具按需附加。`task_input_only` 的证据范围不允许通过新目录调用外部搜索。Hands 的工作区绑定、审批、容量租约和收据检查保持生效。

`codebase_search` 搜索服务配置的 `TOOL_CODEBASE_ROOT` 项目索引，不会自动切换到每个 Run 的工作区。它是配置的代码知识来源，不能当作任意工作区的文件搜索接口。

Chat 的 `run_command`、命令任务查询/取消、历史结果归档读取依赖 Chat 会话身份，不注册到 ACG。ACG 命令通过 `shell.exec` 执行；文件工具旧别名用于兼容，不重复作为模型工具注册。旧 JSON 动作回退保留其原有动作协议，完整目录需要支持 Function Calling 的模型。

## 新工具接入顺序

1. 实现目录执行器和可用性检查，明确所需凭据、数据范围及失败状态。
2. 在 SDK 工具注册表提供名称、说明和参数 Schema。只读目录由 `AgentsToolRuntime.list_tools()` 复用这些 Schema，不维护第二份参数定义。
3. 将工具加入相应 Agent 的授权声明。授权声明只允许调用，不自动创建工具执行器。
4. 经 `FormalWorkspaceTools` 合并目录，`AuditedToolRuntime` 收窄权限，`GuardedToolRuntime` 处理超时；只读调用记录请求和结果，恢复时校验原请求并复用已完成结果。
5. 验证模型实际调用、结果可消费、恢复不重复请求、参数变更冲突，以及只读节点和证据范围无法越权。

新增有副作用的 API、MCP 或浏览器工具需要独立执行适配器，以及审批、授权、未知结果和恢复协议，不能冒充只读工具绕过 Hands 边界。大量工具应按任务领域分组授权，不必在每个模型请求中暴露完整项目目录。

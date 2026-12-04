# PR-AOB-00：知弈宿主侧 Agent-OS Bridge 适配合同

> 状态：设计基线，待实现。
> 目标：在现有知弈 AgentOS / OScode 中接入 rCore Kernel Tools，不新建第二套 Agent Runtime、模型层或 CLI。

## 1. 结论

宿主侧采用现有 Tool Runtime 扩展，不把 rCore 控制能力实现为新的外部 Harness 或 `ResourceExecutionAdapter`。

代码审计依据：

- `apps/agentOS/src/adapters/tool/protocols.py` 已定义 `ToolRuntime`：`list_tools/describe/scoped/run/execute/astream_execute`。
- `apps/agentOS/src/adapters/tool/audited_runtime.py` 已提供 `AuditedToolRuntime`，在命名工具执行前检查允许集合，并记录不含参数正文的审计事件。
- `apps/agentOS/src/contracts/local_runtime.py` 已定义 `fs.read/fs.list/fs.write/fs.patch/shell.exec` 及 Workspace/Grant 授权合同。
- `apps/agentOS/src/adapters/agent/resource_execution.py` 的 `ResourceExecutionAdapter.run(context)->AgentOutput` 面向一个已绑定执行步骤，不适合作为内核控制面 API。

因此新增的是 **RCore Kernel Tool Provider + QEMU Serial RPC Client**，并将它组合进现有 Tool Runtime。现有 Local Runtime 继续服务宿主机源码工作区；RCore Provider 只管理 QEMU Guest 内的内核对象。

## 2. 宿主侧模块边界

建议在 AgentOS 现有适配器目录新增：

```text
apps/agentOS/src/adapters/kernel/
├── __init__.py
├── protocols.py          # KernelBackend / Transport Protocol
├── rcore_serial.py       # QEMU serial TCP stream client
├── rpc_v1.py             # AOB RPC v1 编解码、帧解析、错误映射
├── rcore_backend.py      # hello、session、重连、状态对账
├── tool_provider.py      # ToolRuntime named tools adapter
└── contracts.py          # Host-side request/response models
```

如果现有仓库的真实 adapter 布局与该建议不一致，应遵循当前目录规范，不为了此设计重排既有目录。

职责：

| 模块 | 职责 |
| --- | --- |
| SerialTransport | TCP connect/read/write/close；不解释 RPC 语义 |
| RpcV1Codec | `@@AOB/1 ` 帧、JSON 校验、最大帧长度 |
| RCoreBackend | hello、boot_id、session、请求关联、超时、重连和对账 |
| RCoreKernelToolProvider | 将 OScode 命名工具映射到 RPC method |
| CompositeToolRuntime | 聚合已有 Local/Native 工具与 Kernel Provider；不得覆盖或移除现有工具 |
| AuditedToolRuntime | 继续作为最终授权包装器 |

## 3. 不得破坏的宿主侧既有能力

1. 保留 Local Runtime 的 Workspace Grant、授权根解析、HMAC、Job Object 和隔离策略。
2. `fs.read/fs.list/fs.write/fs.patch/shell.exec` 仍然操作宿主机已授权 Workspace。
3. Kernel Provider 不接受宿主机路径作为 Guest 文件路径。
4. 不把 QEMU Guest 的 PID/Domain 与宿主机 PID/进程混用。
5. 不把 Kernel Provider 注册成 `EXECUTION_BACKEND` 后就让它执行任意 Agent Step；它是控制面工具提供者。
6. 所有工具仍走现有 `AuditedToolRuntime`、运行时 scope 和既有审批流程。
7. 模型参数不能携带 `syscall_id`、用户指针、物理地址、任意 Guest 内存地址或权限提升字段。

## 4. 传输合同

v1 对接 rCore 仓库 `docs/bridge/AGENT_OS_BRIDGE_V1.md`。

- QEMU UART0 Serial TCP：默认 `127.0.0.1:4321`。
- QEMU 作为 TCP server；Host Adapter 是唯一客户端。
- 帧前缀：`@@AOB/1 `；UTF-8 JSON Lines。
- 最大帧：4096 字节。
- 每个 request 使用唯一 `id`；每次连接建立 host session_id。
- Host 端只接受匹配前缀、完整换行、长度合规且 JSON 合法的帧。
- 连接建立后必须先调用 `system.hello`，验证 protocol、ABI、boot_id 和 feature manifest。
- 重连后必须重新 hello；若 boot_id 改变，旧 PID/Domain/请求结果全部失效并触发状态重新发现。
- 对超时的副作用请求标记 outcome unknown，先对账，不自动重发。
- 不支持并发多客户端共享同一串口；并发请求由 Host Adapter 内部单连接队列串行化。

## 5. v1 工具清单

只暴露 rCore 当前真实存在的能力：

| Tool | RPC | 参数 | 说明 |
| --- | --- | --- | --- |
| `kernel.system.ping` | `system.ping` | 无 | Bridge 健康检查 |
| `kernel.system.capabilities` | `system.capabilities` | 无 | 返回本次 Guest 构建支持的方法 |
| `kernel.agent.create` | `agent.create` | path, agent_type, context_pages | 调用 ABI 4000；path 必须是 Guest FS 内已存在 ELF |
| `kernel.agent.info` | `agent.info` | pid | 调用 ABI 4001；服从调用者/子进程边界 |
| `kernel.domain.info` | `domain.info` | domain_id | 调用 ABI 4004；只查询调用者拥有的 Domain |
| `kernel.domain.release` | `domain.release` | domain_id | 调用 ABI 4003 |
| `kernel.capability.*` | `capability.call` | 按 operation 定义的白名单字段 | 调用 ABI 4100；不暴露指针和原始内存地址 |

Capability 操作映射：Create=0、Info=1、Delegate=2、Restrict=3、Revoke=4、QueryDomain=5、Subject=6、Next=7、Rotate=8。参数字段应按 operation 使用独立 Pydantic schema 校验；`output` 等用户指针由 Guest Bridge 在自身地址空间中分配，Host 端绝不提供。

以下功能在对应内核 ABI 合并前不得暴露为可执行工具：Worker spawn（计划 ABI 4005）、Context Memory、IPC、Scheduler、Recovery、全系统进程枚举和完整内核事件 Trace。

## 6. ToolRuntime 集成要求

`RCoreKernelToolProvider` 应提供：

- `list_tools()`：返回命名空间为 `kernel.*` 的 ToolDefinition。
- `describe(name)`：返回相同的参数 schema。
- `execute(name, arguments, ...)`：校验工具参数，发送 RPC 并映射真实 Guest 结果。
- `astream_execute(...)`：若后续支持事件流，按事件顺序转发；v1 可明确报告不支持，不得伪造流。
- `scoped(allowed_tools)`：只允许收缩工具集合。
- `run(text, ...)`：拒绝无结构的任意文本控制请求；Kernel Provider 只接受命名工具调用。

Composite Tool Runtime 必须保留现有 Local Runtime 和其他工具。Kernel Provider 不可在启动时连接失败就导致整个知弈 OScode 无法启动；连接状态应作为 provider health 显示，调用时返回明确的 `KERNEL_UNAVAILABLE`。

## 7. 安全与执行语义

- Host Policy/Approval 是宿主侧发起调用的门禁；rCore Capability 是 Guest 内核实际授权的最终权威。
- 每个请求的审计只记录 tool 名、request_id、session_id、boot_id、method、耗时、结果码；默认不记录敏感参数正文。
- read-only 工具可按策略自动允许；创建、释放、委托、撤销、代次轮换等写操作必须走既有审批规则。
- syscall 返回负值时保留原始 errno，并映射成结构化错误。
- Host 超时不等于 Guest 未执行；对 agent.create 等副作用操作，结果未知必须查询 Bridge 登记状态/Domain 状态。
- Local Runtime 的工作区授权不能用于扩大 Guest 内核权限，Guest Capability 也不能用于扩大宿主机 Workspace 权限。

## 8. 验收

### 单元测试

- Frame parser：半帧、粘包、多帧、无效 UTF-8、无前缀启动日志、超长帧。
- RPC：request_id 关联、错误响应、超时、重复请求、boot_id 变化。
- Tool Provider：工具发现、schema 校验、scope 收缩、未知工具拒绝。
- Composite Tool Runtime：原有 Local Runtime 工具集合与行为不变。

### 集成测试

- Mock Guest：所有 v1 方法可离线测试。
- QEMU Guest：hello、ping、capabilities、agent.create、agent.info、domain.info、capability call。
- 故障：Guest 未启动、连接断开、Guest 重启、请求执行后响应丢失、错误 ABI 版本。
- 安全：宿主机 Workspace Grant 与 Guest Capability 分别验证，互不继承。
- OScode：自然语言调用 kernel tool 时，最终状态必须来自 Guest 响应，不允许模型文本冒充成功。

## 9. 开发顺序

1. 实现协议模型和 Host Serial Client，先以 Mock Guest 测试。
2. 实现 RCoreBackend 的 hello、session、request correlation 和错误处理。
3. 实现 Tool Provider 并组合到现有 Tool Runtime。
4. 对接 Guest Bridge 和真实 rCore ABI。
5. 接入现有 Policy/Approval 与审计。
6. 运行完整 OScode → Host Adapter → QEMU → Guest Bridge → syscall 的端到端验收。

本文件是宿主适配设计合同，不代表 Host Adapter 已实现。

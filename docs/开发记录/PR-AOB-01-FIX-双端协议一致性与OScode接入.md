# PR-AOB-01-FIX：双端协议一致性与 OScode 接入

> 分支：`fix/aob-01-protocol-conformance`
> 基线：`feat/rcore-kernel-adapter`
> 状态：代码已提交，等待 CI 与真实 QEMU 联合验收。
> 对应 Guest 分支：`zhiyi-rCore:fix/aob-01-protocol-conformance`

## 1. 本轮结论

协议和 ABI 的权威顺序冻结为：

1. rCore syscall ABI：内核操作的真实参数、类型、权限和结果。
2. AOB RPC v1：Host 与 Guest 之间的消息 envelope、会话、错误和重放语义。
3. 知弈 ToolRuntime / OScode ChatToolCatalog：模型可见工具、审批、审计和交互语义。

不修改 rCore 已有 syscall 编号来迁就 Host 工具参数。Host Adapter 必须把模型可见的参数映射成 Guest Bridge 当前接受的 ABI 形状。

## 2. 真实 OScode 接入位置

仓库中 OScode 的对话工具入口是：

- `apps/agent/app/tools/runtime.py`：OpenAI Agents SDK 工具注册和 Agent Loop。
- `apps/agent/app/tools/chat_catalog.py`：ChatToolCatalog 工具发现、执行和 Local Runtime 路由。
- `apps/agent/app/tools/permissions.py`：Chat 权限策略、审批和 Activity。
- `apps/agentOS/src/adapters/kernel/`：可复用的 AOB Host Adapter、RPC Client 和 Kernel Tool Provider。

因此本轮同时完成两层接入：

- AgentOS 层保留通用 `RCoreKernelToolProvider`，供现有 ToolRuntime 体系复用。
- OScode 层由 `ChatToolCatalog` 注入同一个 Provider，并通过 SDK function tools 暴露给模型。

模型侧函数名采用 API 安全的下划线形式（例如 `kernel_agent_create`），内部工具标识仍为 `kernel.agent.create`。这避免把点号命名空间直接传给模型 Provider，同时保留知弈内部命名空间和权限映射。

## 3. RPC v1 修复

Host request 统一为：

```json
{
  "v": 1,
  "kind": "request",
  "id": "session-id:request-id",
  "session_id": "session-id",
  "method": "agent.create",
  "params": {
    "path": "initproc",
    "agent_type": 2,
    "context_pages": 2
  },
  "idempotency_key": "stable-operation-key"
}
```

关键规则：

- `session_id`、`id` 和 `idempotency_key` 都属于 envelope，不得塞进 `params`。
- Guest hello 返回 `protocol=aob.rpc.v1`、ABI 版本、`boot_id`、`bridge_pid` 和 feature manifest。
- Host 必须校验协议、ABI、Guest boot 和 Bridge 进程身份。
- response 只按 `kind=response`、`id`、`ok` 和 result/error 解析。
- event 按 session 和递增 seq 接收；event 不代替 response。
- JSON 重复 key、错误字段、未知版本、非法 UTF-8 和超长帧拒绝。

Host 侧严格 Codec 已实现 request/response/event envelope 校验、重复 key 拒绝和 4096 字节帧限制。

## 4. 真实 rCore ABI 映射

| OScode 内部工具 | Guest RPC | ABI 映射 |
| --- | --- | --- |
| `kernel.agent.create` | `agent.create` | syscall 4000 |
| `kernel.agent.info` | `agent.info` | syscall 4001 |
| `kernel.domain.info` | `domain.info` | syscall 4004 / 按 PID 查询 |
| `kernel.domain.release` | `domain.release` | syscall 4003 |
| `kernel.capability.*` | `capability.call` | syscall 4100，operation 0–8 |
| `kernel.system.ping` | `system.ping` | Guest Bridge 本地 |
| `kernel.system.capabilities` | `system.capabilities` | Guest Bridge 本地 |

Agent 类型严格映射为 rCore 枚举：

- general = 0
- monitor = 1
- worker = 2
- coordinator = 3
- auditor = 4

Context quota 严格限制为 0–16 页。Guest ELF path 只接受 ASCII 字母、数字、`-` 和 `_`，不允许宿主机路径穿透到 Guest。

Capability 请求必须使用 Guest ABI 的 `operation + request` 嵌套结构，句柄字段为 `handle`，不再使用旧版 `capability_id` / `subject` 平铺参数。

Host Tool Provider 只发布 Guest hello 中真实声明的 RPC features；不把尚未实现的 Worker、Context、IPC、Scheduler、Recovery 能力伪装成可调用工具。

## 5. 对账与重试语义

Guest 当前实现了有限大小幂等缓存和历史筛查，没有 `system.reconcile` RPC。

因此 Host 对账采用以下唯一语义：

- side-effect request 必须携带稳定 `idempotency_key`。
- Host 保留原始完整 envelope。
- 连接中断后，只有当 `boot_id` 与 `bridge_pid` 均未变化时，才允许用完全相同的 session_id、request id、method、params、idempotency_key 重放原 envelope。
- Guest 缓存命中时返回原 response；历史筛查命中但缓存已淘汰时返回 `OUTCOME_UNKNOWN`。
- 若 `boot_id` 或 `bridge_pid` 变化，旧未知请求标记 invalidated，绝不重放到新 Guest / 新 Bridge。
- `kernel_request_reconcile` 是 Host 本地工具，不是 Guest RPC 方法。

这不是“自动重试”。它是对同一个请求身份的结果对账。

## 6. OScode 工具和权限

启用配置：

```env
RCORE_KERNEL_BRIDGE_ENABLED=true
RCORE_KERNEL_BRIDGE_HOST=127.0.0.1
RCORE_KERNEL_BRIDGE_PORT=4321
RCORE_KERNEL_BRIDGE_TIMEOUT_SECONDS=5
```

默认关闭，不影响现有 OScode 行为。Provider 构造时不连接 QEMU，第一次工具调用才连接。

工具权限：

- `rcore.read`：Guest ping、能力发现、Agent/Domain/Capability 查询、请求对账，默认允许。
- `rcore.mutate`：创建 Agent、释放 Domain、Capability create/delegate/restrict/revoke/rotate，默认要求一次性审批。
- `rcore.mutate` 不允许 allow-session，避免一次审批扩大为整个 Guest 会话的持续写权限。
- Host 审批只是发起请求的门禁；rCore Capability 仍是 Guest 内核的最终授权权威。
- Host Local Runtime 的 Workspace Grant 与 Guest Capability 完全隔离。

Guest 不可用时，工具返回明确的 `KERNEL_UNAVAILABLE`，不会阻止 OScode 启动。

## 7. 本轮新增与修改的核心文件

### Host / AgentOS

- `apps/agentOS/src/adapters/kernel/protocols.py`
- `apps/agentOS/src/adapters/kernel/rpc_v1.py`
- `apps/agentOS/src/adapters/kernel/rcore_serial.py`
- `apps/agentOS/src/adapters/kernel/rcore_backend.py`
- `apps/agentOS/src/adapters/kernel/tool_provider.py`
- `apps/agentOS/src/adapters/kernel/mock_guest.py`

### Host / OScode

- `apps/agent/app/config.py`
- `apps/agent/app/tools/rcore_bridge.py`
- `apps/agent/app/tools/chat_catalog.py`
- `apps/agent/app/tools/runtime.py`
- `apps/agent/app/tools/permissions.py`

### 测试

- `TEST/tests/test_rcore_kernel_adapter.py`
- `apps/agent/tests/test_chat_rcore_kernel_tools.py`

## 8. 验收项目

### Host 单元测试

- AOB envelope、半帧、粘包、多帧、启动日志、非法 UTF-8、重复 JSON key、超长帧。
- hello 协议与 ABI 校验。
- Agent 类型、Context 页数和 Capability operation 参数映射。
- side-effect 超时后精确 envelope 重放。
- Guest reboot / Bridge process restart 后旧请求失效。
- GuardedToolRuntime 不自动重试 `OUTCOME_UNKNOWN`。
- OScode ChatToolCatalog 工具发现、SDK 名称、权限、审计、Activity 和 request_id 对账。

### QEMU 联合验收

- Host Adapter 连接真实 QEMU UART Serial TCP。
- hello 返回真实 boot_id、bridge_pid、ABI 和 features。
- OScode 调用 `kernel.agent.create` 后返回真实 Guest PID。
- `kernel.agent.info` / `kernel.domain.info` 返回内核查询结果。
- Capability 操作由真实 syscall 4100 执行。
- 越权请求返回真实内核错误。
- QEMU reboot 后 Host 识别 boot_id 变化；Bridge process restart 后识别 bridge_pid 变化。
- 断线时不重复执行副作用操作。

## 9. 当前限制与未宣称完成项

1. Host pending request journal 当前保存在进程内存中；Host 进程自身重启后不能恢复此前未决 request envelope。后续可接入 OScode 的持久化执行回执，但本轮不伪称具备 Host crash recovery。
2. Guest 幂等结果缓存容量为 8 条；超出缓存后只能保守返回 `OUTCOME_UNKNOWN`，不能保证找回完整结果。
3. 尚未完成真实 QEMU + OScode 双端联调；Mock 测试不能替代 Guest 实测。
4. 本轮不实现新的 rCore 内核功能，也不把未实现的 Context/IPC/Recovery 暴露成真实工具。
5. 需要 CI 和实际本地测试结果后，才能给出 ACCEPT。

## 10. 本轮完成定义

PR-AOB-01-FIX 的目标是消除协议漂移，并让 OScode 真正能发现、审批和调用 rCore Kernel Tools。只有 Host CI、Guest CI 和真实 QEMU 联合验收全部通过，才能合并回两条开发分支。

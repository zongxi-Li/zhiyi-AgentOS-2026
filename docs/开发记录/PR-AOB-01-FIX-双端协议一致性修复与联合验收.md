# PR-AOB-01-FIX：双端协议一致性修复与联合验收

> 状态：执行基线
> Host 分支：`feat/rcore-kernel-adapter`
> Guest 分支：`feat/agent-os-bridge`
> 规范权威：`zhiyi-rCore/docs/bridge/AGENT_OS_BRIDGE_V1.md` 与 `aob-rpc-v1.schema.json`

## 1. 标准裁决

本项目采用分层标准，不以任一仓库的内部实现统治全部接口：

1. **内核执行语义：rCore ABI 是唯一事实来源。** PID、Domain、Capability、generation、errno 和权限结果均以 Guest 内核返回为准。
2. **跨端通信：AOB RPC v1 是唯一线协议。** Envelope、帧前缀、版本、请求 ID、Session、幂等键、响应和错误结构以 rCore 仓库协议合同为准。
3. **宿主工具抽象：知弈 ToolRuntime 是唯一宿主集成标准。** Host Adapter 必须实现知弈现有 ToolRuntime/ToolDefinition/ToolResult，并经过 AuditedToolRuntime、Policy/Approval。
4. **安全边界：双端授权不能互相替代。** Host Policy 控制是否允许发起；Guest Capability 决定内核操作是否授权。

禁止把 Host 内部参数格式直接透传到 Guest；必须由 Tool Provider 显式映射为 Guest RPC 参数。

## 2. 当前已确认的协议漂移

### 2.1 Envelope

Host 当前发送旧式 `{id, method, params}`，Guest 要求：

```json
{
  "v": 1,
  "kind": "request",
  "id": "session-id:000001",
  "session_id": "session-id",
  "method": "agent.create",
  "params": {},
  "idempotency_key": "stable-mutation-key"
}
```

Host 必须发送完整 Envelope。session_id 和 idempotency_key 均为顶层字段，不得塞入 params。

### 2.2 Response

Host 必须验证 `v=1`、`kind=response`、`id` 匹配和 `ok`：

- 成功：`{v:1, kind:"response", id, ok:true, result:{...}}`
- 失败：`{v:1, kind:"response", id, ok:false, error:{code,message,retryable,errno}}`

Event 是独立的 `kind=event` 消息，不得被当作 response。

### 2.3 Hello

Guest hello 的 `protocol` 为 `"aob.rpc.v1"`，`abi` 为对象：
`{"agent":1,"domain":1,"capability":1}`。
Host 当前把 protocol 当作 `"1"` 且把 abi 当字符串，必须修正。

Host 应验证：
- protocol == `aob.rpc.v1`
- abi 是对象且所需子版本均为整数
- boot_id 是非空字符串
- features 是字符串数组

### 2.4 参数映射

所有公开工具 schema 必须与 Guest `Method::parse` 一致：

- `agent.create`: `path`、`agent_type` 整数枚举 0..4、`context_pages` 0..16。
- `agent.info`: `pid` 正整数。
- `domain.info`: `pid` 或 `domain_id` 二选一；Guest 当前两者均支持。
- `domain.release`: `domain_id`。
- `capability.call`: 顶层 `operation` + 嵌套 `request`，字段按 operation 白名单校验。句柄字段使用 Guest ABI 的 `handle`，不是 Host 自定义的 `capability_id`。

Capability operation：
0 Create、1 Info、2 Delegate、3 Restrict、4 Revoke、5 QueryDomain、6 Subject、7 Next、8 Rotate。
每个 operation 的 request 字段以 Guest `parse_capability` 为准。

## 3. 请求标识、幂等和重连

Guest 当前实现了有限容量的请求/幂等结果缓存，未实现 `system.reconcile` RPC。

因此：

1. 删除 Host 对不存在的 `system.reconcile` 方法的依赖。
2. 每个有副作用请求必须生成并发送顶层 `idempotency_key`。
3. Host 超时后记录 `OUTCOME_UNKNOWN`，不自动重放为新操作。
4. 对账采用**同 Session、同 method、同 params、同 idempotency_key** 的原请求安全重放：Guest 缓存命中时返回原结果；Guest 无法确认时返回 `OUTCOME_UNKNOWN`，绝不再次执行。
5. 串口断线重连时保留原 session_id；重新 hello 不能随意换 session。只有 Guest boot_id 改变才创建新 session，并将旧 boot 下的 pending/completed 记录标记为 invalidated。
6. 请求 ID 对每次传输尝试唯一；幂等键对同一个逻辑副作用保持稳定。
7. Host 不得声称 Guest 可提供持久化历史。Guest 当前缓存是有限且易失的，Guest 重启后只通过 boot_id 识别旧记录失效。

## 4. Host 修改清单

- [ ] `rpc_v1.py`：实现 request/response/event Envelope 构造和严格校验；保留帧前缀、4096 字节限制、半帧/粘包处理。
- [ ] `rcore_backend.py`：顶层 v/kind/session/idempotency_key；正确 hello ABI 对象；事件与响应区分；重连保留 Session；移除 `system.reconcile`。
- [ ] `tool_provider.py`：按 Guest operation schema 修正所有工具参数，禁止不匹配字段。
- [ ] `mock_guest.py`：严格模拟 Guest Request parser、response envelope、hello 结构、幂等缓存及 boot_id 行为；不得额外支持 Guest 不存在的方法。
- [ ] 单元测试：正常/错误 Envelope、Hello、Capability 参数、超时同键重放、boot_id 变化、event 插入响应流。
- [ ] OScode 注册：确认 Provider 在真实 ToolRuntime 聚合链路中可发现，并由 AuditedToolRuntime/Policy 包装。

## 5. Guest 修改清单

- [ ] 保持 AOB RPC v1 Envelope 不变。
- [ ] 如需修复协议 bug，先更新 rCore 的协议合同/schema，再同步 Host。
- [ ] 不为迁就 Host 而把 ABI 内部结构或用户指针暴露到线协议。
- [ ] 对账行为按 Guest 现有有限缓存语义实现；不虚构持久化 reconcile API。
- [ ] 将 Guest Bridge Smoke 纳入 CI，并验证异常请求不会 panic。

## 6. 联合验收门槛

### 协议
- Request、Response、Event 均严格符合 schema。
- Host 和 Guest 使用相同的 golden test vectors。
- 未知版本、错误 kind、缺字段、错误类型、超长帧均被拒绝。

### ABI
- Agent type 0..4 和 context_pages 0..16 映射准确。
- Capability operation 0..8 的字段、结果和 errno 与 Guest 代码一致。
- Host 不暴露 syscall number、指针、物理地址或任意 Guest 内存地址。

### 可靠性
- 超时副作用不被自动重放。
- 同 Session、同幂等键的安全重放只返回缓存结果。
- 缓存无法确认时返回 OUTCOME_UNKNOWN。
- Guest 重启后 boot_id 改变，旧状态失效。

### 安全
- Kernel Tool 经过知弈现有审计和授权链。
- Host Policy 不代替 Guest Capability。
- Guest errno 原样保留并结构化返回。

### 真实集成
- Mock 测试通过不算 QEMU 验收。
- 必须完成 Host Adapter → QEMU UART TCP → Guest Bridge → syscall → response 的端到端测试。
- 记录实际命令、环境、测试结果和 Git SHA。

## 7. 实施顺序

1. 先按本文件修改 Host Codec/Backend/Provider/Mock。
2. 用 Guest 现有代码的行为建立 golden vectors。
3. 跑 Host 单元测试和知弈既有 ToolRuntime 回归。
4. 仅修复 Guest 端发现的协议缺陷，不做无必要重构。
5. 启动 QEMU 完成双端真实联调。
6. 所有门槛通过后才允许合并两个开发分支。

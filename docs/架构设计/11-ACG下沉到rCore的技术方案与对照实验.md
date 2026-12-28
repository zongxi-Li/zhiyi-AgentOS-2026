# 知弈 ACG 分层下沉到 rCore 的技术方案与对照实验

**状态**　设计评审稿，附宿主侧可运行探针。下文的 `acg.*`、内核提示、实验组和阈值均为提案。没有改动运行时或 rCore，也没有测得下沉后的性能。

**决策建议**　先让 rCore 用户态执行一小类可验证的 ACG 工作负载，保留 AgentOS 的审批、超步和提交机制。测过优化后的 Guest 用户态方案以后，再决定是否合入内核调度改动。第一版不在内核保存整张图。若内核只能节省串口往返，保留批量协议就够了。

| 要做的决定 | 需要的证据 | 证据不足时的交付 |
|---|---|---|
| 知弈是否值得接入 Guest | 真实任务可覆盖、结果一致、部署或隔离有需求，端到端成本可接受 | 仅保留现有工具调用 |
| Guest 是否需要持有 ACG | 在相同批量传输和相同 worker 下，持图带来可测收益或能独立拦截错误派发 | 仅做批量执行器 |
| 内核是否需要感知 ACG | 相同图信息给用户态，现有优先级继承和交接全开，加入内核提示仍有增量 | 保留 Guest 用户态调度 |
| 是否需要进一步下沉授权与版本控制 | 旧实例能绕过用户态结果检查在 Guest 内产生可观察副作用，内核能以可接受成本阻止 | 只做宿主提交校验与 Guest 代理 |

## 1. 基线与代码约束

本方案基于知弈 `master@6ecd91c13f661ae82b681d341626984ff104cce5` 和 WSL `/home/lzx/rCore-Tutorial-v3` 的 `main@4a61b78ad2264e1e71eb63cda2282238702d3e3c`。以下 rCore 路径相对此主线，独立的 `rcore-aob-fix` 工作树不作为实现依据。rCore 已有 P12 团队及推理工作，本方案用 S0–S5 编号。

### 1.1 知弈的执行权在哪里

| 现有代码 | 已有行为 | 设计约束 |
|---|---|---|
| [合同](../../apps/agentOS/src/contracts/compiled_acg.py) · [编译器](../../apps/agentOS/src/components/executor/compiler.py) | `CompiledACGPackage` 版本 5，含蓝图身份、节点、依赖、控制、绑定、技能、记忆、证据、通信清单。编译器检查蓝图和包的摘要 | 从已验证对象投影。包里没有可直接运行的 Guest 程序，必须另建可信操作映射 |
| [就绪选择](../../apps/agentOS/src/components/scheduler/service.py) · [执行图](../../apps/agentOS/src/components/executor/graph.py) | `select_ready_steps` 按图序选节点，考虑 active、skipped、join groups。`astream` 固定本轮 active，发 `nodes_scheduled`，并发执行，按完成情况逐个提交，整批收尾后推进控制流 | Guest 不能因一条边满足就提前启动下一轮。保留已成功提交的兄弟结果，失败时取消未完成者 |
| [运行编排](../../apps/agentOS/src/runtime/orchestration/execution/acg_execution.py) · [节点执行](../../apps/agentOS/src/components/executor/node_runner.py) | `_ready_node_runner` 处理尝试、资源绑定、租约与清理。`ACGNodeRunner.__call__` 调用前复核授权，适配器返回后还有审计、产物、证据和提交 | 仅把已绑定节点的执行委托给 Guest。禁止从 `nodes_scheduled` 直接启动进程 |
| [资源适配器](../../apps/agentOS/src/adapters/agent/resource_execution.py) · [语义修订](../../apps/agentOS/src/runtime/orchestration/graph/semantic_revision.py) | `ResourceExecutionAdapter.run(context) → AgentOutput` 是单步入口。修订有 prepare/commit 边界 | 以适配器接入，增加每次运行独立的协调器。修订沿用宿主权威版本 |
| [串口后端](../../apps/agentOS/src/adapters/kernel/rcore_backend.py) · [编码器](../../apps/agentOS/src/adapters/kernel/rpc_v1.py) | AOB RPC v1，hello、features、agent.bind、单连接锁、reconcile 和 OUTCOME_UNKNOWN | 复用传输。串口请求串行，长时间阻塞一次调用会阻塞取消和查询 |

**一个容易误判的例子**　图包含 A→B、A→C、B→D、C→E、D→E。强制 C 晚于 B 完成。在 B 已提交时，单独调用 `ready_steps` 可以得到 D，但实际派发序列是 `A / B,C / D / E`。所以此图不能靠先执行 B 来让 D 提前开始。单 hart 上一批纯 CPU 工作量固定时，调整顺序甚至只增加开销。首要优化对象应是批内影响等待或能尽早发起异步操作的节点。允许跨批流水线属于另一个执行模型，必须单独比较。

从知弈仓库根运行 [离线探针](../../scripts/verify_acg_rcore_design.py)：

~~~powershell
python -B scripts/verify_acg_rcore_design.py
~~~

探针用真实 v5 编译器、`astream` 和 `RpcV1Codec`，节点回调为可控桩。当前观察到上述四个超步。用 96 字符请求 ID、64 字符会话、96 字符幂等键、32 字符模拟 boot_id，两个 `acg.open` 请求分别为 **660 B**（5 节点 5 边）和 **946 B**（16 节点 32 边）。含前缀，不含换行。仅验证 Python 编码及回读，未验证 Guest 解析、绑定、业务准入或调度性能。

### 1.2 rCore 能直接复用什么

| rCore 位置 | 约束与利用方式 |
|---|---|
| `user/src/bridge/{team,team_plan,patrol}.rs`，`user/src/bin/team_agent.rs` | 现有 search、audit、summary、writer 按目标递归解析先决条件，已有握手、回收、版本核对。保留现有 team.* 路径作为回归样例，提取纯计算函数供新 worker 复用。角色依赖不等于任意 v5 图 |
| `user/src/bin/oscode_bridge.rs`，`user/src/bridge/{methods,json}.rs` | `@@AOB/1 `，单帧 4096 B，响应 Body 1536 B，JSON 512 个节点、深度 16，RPC 缓存 8 项。当前读帧后驱动 tick 和回收。不能把进度完全绑在 poll 频率上 |
| `os/src/task/{process,cpu}.rs`，`os/src/agent_wait.rs` | `sys_agent_create` 建新域，嵌套域可共享创建者 CPU 账户。`fork` 的 worker 留在原域，能力空间重新建立。阻塞的 `WAIT_REPLY` 检查实例、同域同代，依赖链最多 8 跳。共用 CPU 账户不代表可跨域继承 |
| `os/src/task/{manager,task}.rs`，`os/Cargo.toml` | 默认启用 domain-fair、dep-boost、slice-handoff。`fetch_group` 先按归一化 service 选 CPU 组，组内两个 FIFO 交替，高队列会校验 handoff。调度扩展只在原有组和队列内选择 |
| `os/src/{context_path,agent_snapshot,capability,p11_stats}.rs`，`abi/agent_collab.rs` | 已有路径、快照、授权和统计。Context Path 是有界记录，不能当成完整文件事务、模型上下文或 GPU KV 缓存 |

## 2. 分层架构与首版范围

~~~mermaid
flowchart TB
  subgraph H["知弈 AgentOS"]
    Plan["蓝图与 v5 编译包"] --> Graph["超步、审批、资源租约"]
    Graph --> Runner["NodeRunner 与调用授权"]
    Runner --> Ad["RCoreExecutionAdapter"]
    Ad --> Host["每个 run 一个协调器"]
    Out["AgentOutput"] --> Audit["审计、持久提交、恢复"]
    Audit --> Graph
  end
  subgraph G["Guest 用户态"]
    Bridge["Bridge 短 RPC"] --> Coord["图校验、批次、回收"]
    Coord --> Workers["同域受信 worker 或跨域隔离 worker"]
  end
  Host -->|open / dispatch / ack / cancel| Bridge
  Bridge -->|poll| Out
  subgraph K["rCore 内核"]
    Wait["实际等待、继承、交接"] --> Queue["原有 CPU 组与双队列"]
    Hint["可选有期限的节点提示"] --> Queue
  end
  Workers --> Wait
  Coord -.-> Hint
~~~

**第一版提供两种运行方式。** 集成模式中，Host 安排超步和逐节点授权，Guest 存储拓扑、验证前驱、在当轮授权集合内调度、执行、回收。独立实验模式只使用封闭、无副作用、已经预授权的合成 DAG，由 Guest 自主推进超步，用于测量完全移走 Host 往返的上界。两种结果分表，后者不能宣称为真实知弈加速。

**准入规则**

1. 首版整图选择。只收普通 STEP、无环 dependency、无跳过、无 review、无额外控制，通信仅允许能完整执行字段白名单和输入校验的 STRICT_CONTRACT。IF、LOOP、PARALLEL 控制节点、CONSENSUS、DEBATE、EVENT、BLACKBOARD 和动态增删节点走原执行器。普通 STEP 的扇出与汇合仍可用。
2. 配置受信资源 `rcore-guest` 及版本化操作表。按已核准的资源绑定、技能版本和输入输出模式解析 opcode。不可根据自然语言猜动作。只开放固定计数计算、已授权快照上的关键词匹配、字段检查与确定性归并。缺少映射、依赖真实模型、跨域读取未获授权、外部写入、无法满足证据或记忆策略时留在 Host。首版写报告由 Host 另行完成，不假设直接复用 P12 写入能力。
3. 先离线筛选候选图，再按真实资源绑定验证每次调用。技能、记忆和证据规则留在宿主逐项执行。禁止把 `allowed_resource_ids` 直接解释为 Guest 权柄。输入限小型标量及已授权对象句柄，输出按原节点 schema 校验。仅支持 1 个活跃执行、1–16 个节点、最多 32 条边、4 个并发 worker，均为试验上限。超限在执行前拒绝或走原路径，记录原因。
4. S0 只统计按图和按耗时的准入比例，含被拒绝任务。保留原始任务分母。若生产图很少符合条件，优先建立显式的受信算子库，不以合成实验代替真实覆盖率。

**进程布局**　Bridge 启动独立的 `acg_coord` Agent，以有界 IPC 传达命令。协调器预建同域 `fork` 池，每个 worker 重新握手，关闭无关继承描述符，最小化授权。只在同一信任边界内使用。独立角色继续使用不同域和 Capability IPC，禁止为获得优先级继承放宽 `WAIT_REPLY` 校验。跨域组单独报告。计时、超时、停止与子进程回收由协调器自行驱动。Bridge 在下一帧回收已退出协调器并报告状态，失联时不得承诺父进程已回收。

## 3. 接口、状态机与失败处理

### 3.1 从 v5 到受限投影

新增 `apps/agentOS/src/adapters/kernel/acg_projection.py`，输入是已验证的 package、执行图、受信操作表及运行身份。按 graph.nodes 顺序赋局部序号，保持稳定顺序，禁止重复节点、重复边、自边、未知端点、环和无效 opcode。Guest 再执行一次边界检查和 Kahn 拓扑校验。最多 16 个节点时可用 u16 前驱位图，边表只用于构建。执行中不接受原地改边。

| 字段 | 语义 |
|---|---|
| `execution` | Host 生成 128 位随机标识并持久映射到 runId、graphId、blueprintVersion、package.checksum、当前 permit 身份与 execution generation。无授权的运行不可因拿到标识而执行 |
| `boot_id`、session、Bridge PID、绑定主体 | hello 和 agent.bind 获得。绑定变化必须隔离旧执行，不能只看 PID |
| `nodes` | 每行 [局部序号, 操作码, 预计成本档 0..255]。0 表示未知，采用同操作历史中位数或统一缺省，估计不作为权限 |
| `edges` | [源, 目标] 局部序号对，仅表达依赖。通信内容仍由 Host 按清单过滤并在 dispatch 提供 |
| `ticket` | Host 为 (execution, superstep, stepId, attemptId, commitId) 建立不可复用的短标识映射。每个节点单次尝试。重试新建执行并显式恢复，首版不在旧图内复活失败节点 |

以离线探针的图为例，`nodes` 是 `[[0,1,255],[1,1,255],[2,1,255],[3,1,255],[4,1,255]]`，`edges` 是 `[[0,1],[0,2],[1,3],[2,4],[3,4]]`。其中 opcode 1 是实验用确定性工作，未接入实际工具。包摘要用于关联和发现不一致，Guest 无完整包，不能靠摘要验证投影的授权。会话信任边界沿用受控本地串口。

### 3.2 AOB RPC v1 扩展草案

所有请求沿用原 envelope。先 `system.hello` 校验协议、ABI 和完整方法集，再 `agent.bind`。给 hello 增加可选 `abi.acg=1`，检查旧客户端与完整 hello 响应的 1536 B 上限。新方法纳入 Host 的 `_BOUND_METHODS`、Guest 的 `needs_binding`、变更分类及协议 schema。每条请求带 `boot_id, execution`。所有变更都要有请求 ID 和幂等键。接口只供运行时使用，不默认加入模型工具目录。

| 方法 | 主要参数及返回 | 保证 |
|---|---|---|
| `acg.open` | schema、checksum、ttl_ms、nodes、edges → handle、limits | 仅校验并建表。相同 execution 的不同内容返回冲突。TTL 从 Guest 单调时钟起算，示例 30 s |
| `acg.dispatch` | handle、round、frontier_mask、items，每项含 index、ticket、受限输入、剩余时限 → accepted_mask | 校验全部再原子入队，校验失败整批拒绝。frontier 是允许集合，只有 items 授权实际执行。可分批到达 |
| `acg.poll` | handle、after_seq、limit → events、next_seq、状态、reaped | 立即返回。按序号分页，首版每页至多 2 个小结果，各 ≤384 B，按真实编码再限长。不得默默截断 |
| `acg.ack` | handle、ticket、commit 标识、decision → acked_mask | 仅在 Host 确认持久提交后标记 ACKED。deny 或取消不产生前驱完成位。可批量确认 |
| `acg.cancel` | handle、原因 → stopping / reaped | 先封闭入队和结果发布，再停 worker、释放资源。重复调用无额外效果 |
| `acg.status` / `acg.close` | execution 查询当前轮、各票据状态和终态，close 要求已结算且回收 | status 支持 open 回复丢失。关闭后保留有界终态摘要。过期查询报告 UNKNOWN，不默认未执行 |

`acg.open` 之外的变更均核对 handle。Host 编码后验证完整帧，Guest 对输入长度、嵌套、位运算范围和 TTL 独立限流。事件队列达到上限时暂停接单，保留未确认结果直到确认或过期。状态查询支持分页。首版不上传 Prompt、完整 Python 包、私有路径或 API 凭据。AOB 的 8 项响应缓存不能承担执行账本，协调器按 ticket 保存接收、完成和确认状态。Bridge 独占一个后端连接，协调器短轮询，多节点共享轮询器，取消请求优先，锁内不等待任务完成。

### 3.3 单步调用与整批屏障如何共存

1. 在 `ACGExecutionService.execute` 通过原编译校验后，创建 run 级协调器。执行前预检，`open` 不得执行任何用户操作。`prepare_superstep` 原逻辑完成后，向协调器登记本轮 ready 位图。保留图上的 `active_step_ids` 和失败通知。
2. `_ready_node_runner` 为各 step 取得真实 binding、lease 和 attempt。用已注册的 `ResourceExecutionAdapter` 接入，`node_runner.py` 继续组装上下文、运行 invocation_guard。协调器仅收集已经进入适配器的调用，发送前复核授权与期限。共享批次可等待一个事件循环轮次或最多 1 ms，先到先发，禁止等待全部节点先拿到租约。否则两个 ready 共享一个槽位就会死锁。
3. Guest 用 `pred_mask[i] & ~acked_mask == 0` 验证前驱，并校验轮次、完整 frontier 及未派发位。上一轮所有成员 ACKED 才能接收新轮首包。上例即使 B 已 ACK，也必须等 C。资源暂缺的同轮成员允许后续追加。Guest 按预算调度，禁止自动派发未收到 ticket 的节点。
4. `poll` 收到临时结果后校验执行身份、ticket、结果模式和输入版本，按 ticket 唤醒对应协程并返回 `AgentOutput`。节点审计、提交与 graph 事件仍由原路径处理。将 ACK 意图与权威提交一起持久化，或从已持久 commit 记录重建。异步补发 ACK，不在适配器返回前等待自身 ACK。下一轮 dispatch 前排空上一轮确认。`node_completed` 之类的内存事件不能独自充当持久提交证明。
5. `run` 完成、失败、审查中断或取消走统一 finally。通过原 cleanup 处理 binding。未决外部调用映射到 `ResourceExecutionError(outcome_unknown=True)`，沿用 `retained_unknown` 语义。只在明确未调用时才允许安全重试。恢复时先对账，首版不支持的 checkpoint 由原执行器在旧任务结清后接管。

~~~text
Guest   NEW → READY（当轮已授权）→ RUNNING → RESULT_PENDING → ACKED
例外    READY / RUNNING / RESULT_PENDING → STOPPING → REAPED
Host    有效尝试 → 发送记录 → 临时结果 → 审计 → 持久提交 → ACK 意图 → 已确认
~~~

| 故障注入 | 预期行为 |
|---|---|
| dispatch 成功但回包丢失，期间 9 次其他 RPC | 用原请求 reconcile，再按 execution/ticket 查账。最多一个生效尝试，绝不换新 ID 盲发 |
| B 已提交、C 失败或审核否决 | 保留 B 的持久前缀，停止剩余工作，D/E 不启动。检查取消期间刚完成的提交 |
| Host 写入后、ACK 前崩溃 | 从持久记录重建确认，无第二次产物写入。若 Guest 已丢失，保留 Host 提交并单独结算未知项 |
| Guest 重启、PID 复用、域代际变更 | 拒绝旧结果与新旧映射混用。旧票据未决则阻断自动切换。重启不等于没有副作用 |
| 串口断开或轮询停止 | 协调器自行超时清理子进程，重连后查父进程回收状态。分别记录停止、回收、账本结算时间 |
| 重规划与旧消息同时发生 | 先冻结派发，旧执行进入 draining，持久化冻结意图。首版等待旧票据结清再激活新 execution。旧结果不可写入新版本 |

## 4. 候选创新与可证伪假设

### I. 结合超步屏障和实际等待的调度提示（主线）

[Awkernel](https://arxiv.org/abs/2610.04861) 研究原生 DAG 调度，[Autellix](https://arxiv.org/abs/2502.13965) 研究程序级推理服务调度。这里需要验证的是，**在知弈的超步约束下，进程消耗 CPU 时遇到的真实阻塞，是否使内核比持有同一计划的 Guest 调度器更有优势**。单纯实现 DAG 或关键路径排序不作为首创主张。

- 用户态按逆拓扑计算 `L(v)=cost(v)+max L(child)`，叶节点取自身成本。作为传统关键路径基线。主方案在当前批内另估 `R(v)=剩余CPU + 可重叠等待 + 同批必要辅助工作`，以真实历史或预先冻结的算子配置估算，禁止用本次未来时长。没有可重叠等待时禁用计划偏好或回到 FIFO。比较 L、R、统一成本和打乱估计，验证拓扑是否真的提供额外信息。
- Guest 用相同 rank 管理待派发队列。内核只接收**当前** worker 的有界提示，如 `{instance, domain_generation, epoch, dispatch_seq, rank:u8, expires_tick}`。多批复用同一个 worker 时必须换 dispatch_seq。拒绝其他域、失效代际和非所属 worker。退出、超时、轮换、取消、复用均清除。原有 `inherited` 引用计数独立维护，禁止伪造等待边。
- 在 `abi/agent_collab.rs` 增设协商后的操作与统计版本，`user/src/collab.rs` 封装，`os/src/agent_wait.rs` 或独立模块校验所有者。`os/src/task/task.rs` 存固定提示，`manager.rs` 只改 `fetch_group` 的组内选择，`os/Cargo.toml` 增加默认关闭的 `acg-hint`。不在热路径解析图、申请内存或持有 WAITS 表反查任务。单 hart 实现遵守现有临界区顺序。
- 提议先限制扫描为全队列前 16 个槽位内的同组同队列候选，加上原 FIFO 候选。上限不含原调度器找组扫描。有效 handoff 最高，实际继承优先于预测，同等级按 rank 再按 FIFO。每 4 次该队列可选时至少 1 次恢复原选择，连续高等级挤压仍按原双队列交替。新增计数器记录预测命中、失效、改变队首、扫描量、最大等待和饥饿。限制只约束新增偏好，不宣称提供硬实时保证。

~~~text
group, queue, fifo = original_choice()
if valid_handoff: return original_handoff
if disabled or forced_fifo_turn: return fifo
candidates = bounded_ready_candidates(group, queue) + [fifo]
return stable_max(candidates, key=(actually_inherited, valid_rank_or_zero))
~~~

若 R 的增益完全由算子类型解释、打乱拓扑后不变，只能称作批内延迟优化。若已有 handoff 足以消除等待，保持现有内核。

### II. 让重规划失效与实际资源提交一致（独立路线）

[REVISE](https://arxiv.org/abs/2609.00643) 已研究修订后的有效性恢复，[DelegateGuard](https://arxiv.org/abs/2610.16005) 涉及委托权限和级联撤销。拟验证的差异是 Guest 进程仍存活、持有旧权限、迟到写入时，能否在实际对象提交点阻止旧执行生效。

先只实现一个隔离的测试报告对象。worker 只能写私有暂存，发布检查 `(object_version, execution_epoch, ticket, capability)`，检查与可见版本替换在同一临界区，重复提交返回原回执。冻结后若旧提交已先完成则保留其线性化记录，冻结先完成则拒绝。只在旧路径无未受控写入口时主张保证。先与无直接写权限的单一 Guest 发布代理比较。若代理已满足要求，则不新增通用内核事务。外部网络、真实模型费用和已完成的外部写入不在回滚范围。

### III. 按消费者释放 Context Path 快照（后续）

从 Guest 内部真实的共享快照开始。按已授权未终结消费者维护位图，最后一个读者结束后且恢复保留期已满才释放，失败、取消和图修订也要减少对应位。不能把共享前缀等同于可共享全部字段，读者权限必须覆盖整份快照，否则做过滤副本。对照复制、现有 COW、COW 加消费者回收，测峰值页框、页框×存活时间、额外缺页和错误回收。若普通引用计数同样有效，保留简单方案。

## 5. 实现顺序与验收

每行可独立评审和回退。下表新文件均为建议位置。Python 路径相对于 `apps/agentOS/src/`，Rust 路径相对于 rCore 根。

| 阶段 | 开发任务 | 进入下一阶段的条件 |
|---|---|---|
| S0 语义与负载盘点 | 从现有 Trace 取脱敏图结构、超步、资源排队、调用和结算时长。建立确定性重放 fixture。用脚本固定屏障，记录现有 P11 和 P12 回归基线 | 公布总图数、可执行比例、资源瓶颈、排除原因。若真实候选极少，将研究限定为内核原型 |
| S1 合同与模拟 | 在 `adapters/kernel/` 增加 acg_projection、acg_client，扩展 mock_guest、rcore_backend。rCore 更新 `docs/bridge/AGENT_OS_BRIDGE_V1.md`、schema、`methods.rs`，新建 `user/src/bridge/acg.rs`。Python/Rust 共用正反例 JSON | 两端解析同一帧。测试精确 4096 B 与超长、超深、冲突、未知方法、失效绑定、8 项缓存淘汰。旧 Guest 无新增方法能走原路径 |
| S2 最小闭环 | 新建 `user/src/bin/acg_coord.rs`、`user/src/acg_runtime.rs`，先固定算子和单 worker，再扩至 4 个。Host 新增 `adapters/agent/rcore_execution.py`，在 `acg_execution.py` 注册协调器，接入原提交持久化和清理。保持内核原样 | 五节点图顺序一致，结果、证据引用关系和审计一致。测试一个租约、同批失败、断线、取消、重启，运行 H1/HB/G0/GU |
| S3 调度实验 | 先收集同域竞争、实际 WAIT_REPLY 次数、handoff 比例、候选可改变队首的比例。只有存在竞争才改内核。加提示、统计、运行时关闭开关和过期回收 | 运行 GU/KN/K，形成性能与公平性报告。未通过第 7 节门槛时默认关闭或移除补丁 |
| S4 版本实验 | 先做 Host 过滤和 Guest 单发布代理，再按需要实现受控对象的原子发布和撤销。接入 `semantic_revision.py` 的修订冻结及恢复 | 枚举冻结前后竞态，报告成功写入的实际对象版本。独立于 S3 判定 |
| S5 上下文与扩展 | 按实测内存压力决定是否做位图回收。最后才考虑控制流分区、混合执行和跨超步流水线 | 逐项独立消融。没有等价性证据不得扩大准入范围 |

**建议首个合并请求**　只做 S0、S1 和无串口 mock 的单槽位闭环。沿用 `TEST/tests/contracts/test_compiled_acg.py`、`TEST/tests/test_acg_execution_graph.py`、`TEST/tests/runtime/test_acg_failure_settlement.py`、`TEST/tests/test_rcore_kernel_adapter.py`，新增 `test_acg_guest_projection.py`、`test_acg_guest_reconcile.py`。对每个执行模式保存同一组期望事件和最终状态。Guest 使用纯 Rust 测试验证拓扑与位图，再用 QEMU 验证 ABI、进程身份、回收和串口边界。

## 6. 怎样证明哪些层值得下沉

### 6.1 对照矩阵

只在同一列因素发生变化时做因果解释。所有跨 Guest 组合使用同一个 worker 二进制、输入快照、计算量、最大并发、轮询策略、审核和 Host 持久化。H1 至 K 均保留原超步。每组独立冷启动，组内固定预热后计时。已有代码不含下表全部模式，需在 S2/S3 实现。

| 组 | 编排、发包与 Guest 行为 | 内核 | 直接比较 |
|---|---|---|---|
| N | 现有知弈本地适配器执行等价算子 | 宿主 OS | 和候选方案比较用户侧总成本。硬件与运行环境不同，不归因于某个内核算法 |
| H1 | Host 逐个授权、每节点单独 dispatch，Guest 无图 FIFO | rCore 默认 | 跨串口逐步派发成本 |
| HB | H1 加合并发包，仍然无图，沿用同样的结果确认与批次 | 同上 | HB 对 H1 隔离批量传输 |
| G0 | HB 加 Guest 存图和前驱验证，仍按相同 FIFO | 同上 | G0 对 HB 测持图的额外开销与错误拦截 |
| GU | G0 加用户态排序，已派发进程由现有内核调度 | 同上 | GU 对 G0 隔离用户态策略 |
| KN | GU 发送相同提示，内核校验并记录但不改变选择 | 新内核，提示选择关闭 | KN 对 GU 衡量接口与记录成本 |
| K | 与 KN 相同，启用组内提示 | 同一镜像，提示选择开启 | K 对 KN 隔离选择效果，K 对 GU 衡量净增益 |
| A | 仅封闭实验图，由 Guest 自主推进，使用 GU 策略 | rCore 默认 | 同预授权、同无副作用的 Host 重放组对照。只估计减少往返的上界 |

**防止人为削弱用户态对照**　GU 允许按同样的 rank 排序、延迟发放并限定在途数量。在独立 pilot 上选定最好的稳定参数供 GU 与 K 共用。额外设置 Host 计算同一 rank 并在 HB 包内排序的 `HB-sort`。若 HB-sort 已等价于 GU，不能主张跨批持图必要。H1/HB 的无图模式仅限实验驱动，仍执行相同的票据、授权和输出校验。G0 故意派错时只做安全的无副作用验证，测漏判与误拒绝。

**算法消融**　固定默认 `domain-fair + dep-boost + slice-handoff` 做主实验。另做二因素对照（计划提示开关 × 实际等待优化开关），关闭 dep-boost 时同步关闭依赖它的 slice-handoff。补测仅关闭 handoff。比较 FIFO、L、R、仅算子类型、打乱拓扑、过期提示。原始轮转可作为历史参考，不能替代 GU。S4/S5 在主实验中全部关闭。

### 6.2 负载与可推翻的预期

| 编号 | 工作负载和参数 | 预期、反例与观测 |
|---|---|---|
| W0 负对照 | 8 节点串行链、4 等长纯 CPU 分支、无竞争、单槽位 | 无可重排机会。显著提速先查计时、工作量和漏作业。测提示固定开销 |
| W1 批量与屏障 | 探针五节点图，另设宽度 2/4/8，worker 1/2/4。注入固定额外往返 0/2/10 ms，单独记录原生串口 | 比 H1/HB/G0。测 RPC 数、字节、锁等待、批次尾部空转。注入延迟只用于敏感性分析 |
| W2 主性能负载 | 1 个入口→4 个同批节点→1 个汇合。1 个节点先做固定 CPU 再发起定时等待，3 个固定 CPU，4 个 worker，同组 8 个干扰者。轮换异步节点的图序 | 让异步等待与其他工作重叠。GU 也能优先派发。若 K 无净增益，接受用户态已足够 |
| W3 计划与实际偏差 | 同域 worker 依赖辅助进程的指定回复，链长 1/4/8，干扰 0/4/8，超时、退出、估计翻转 0/25/50%。辅助进程独立计数，所有组相同 | 记录真实 WAIT_REPLY 建边次数、继承、交接、提示改变选择次数。第 9 跳应被拒绝。跨域另测拒绝与普通 IPC，不伪造同域收益 |
| W4 公平性 | 用非 Agent 启动器创建两个独立根 CPU 组，校验账户不同，权重 1:1 与 1:2。A 持续饱和，B 的 worker 数 1/4/16 | 分开记录组间 CPU 份额与组内普通任务最大等待。不能拿 Bridge 下两个共用账户的子域测试组间公平性 |
| W5 真实语义 | P12 固定文件集 search→audit→summary，冻结模型决策，Host 另行保存结果。另取脱敏真实 ACG 可准入样本，按 CPU、I/O、模型占比分层 | 检查读取条数、版本、报告字段、授权顺序、证据一致。完整动态模型链路仅作独立外部验证，报告不支持和回退率 |
| W6 失效与恢复 | 对每个 dispatch、结果入队、审计、提交、ACK 边界前后注入超时、旧版本回包和崩溃。S4 再加入旧句柄直接写测试对象 | 测实际旧写次数、重复提交、遗留资源数、恢复时长和重复工作量。只检查 Host 最终文本不足以证明隔离 |

先用 pilot 校准确定性工作量，例如固定迭代次数使单份 CPU 工作约 1–3 个时钟片，异步等待约 4 个片。正式批次冻结迭代数、数据、计时器参数与编译配置。禁止使用忙等到墙钟截止代替固定工作。W2 另设真实文件事件版本，不能把睡眠收益外推成模型服务加速。

### 6.3 可复现实验和统计

沿用 rCore 的 `docs/experiments/p11/{RUNBOOK.md,plan.py,run.py,audit.py,contrast.py}` 方法，另建 `docs/experiments/acg/`，避免覆盖 P11 数据。建议按以下顺序实施。

1. **先过语义验收。** 固定种子生成 1,000 张上限内有向无环图，比较 Host 与 Guest 的超步序列、执行集合、依赖可见性、规范化输出、审计裁决、提交次数与失败前缀。忽略随机 ID 和合法并发顺序差异。失败竞态按允许的线性化顺序验收，受控重放再要求同一前缀。包含非法图、畸形帧和资源耗尽。性能组不得少做工作。
2. **预注册。** 独立 5 个 pilot 配对块评估方差和容量。正式实验先冻结 W2 的 K 对 GU 为唯一主性能比较，固定原生串口、4 worker、8 干扰者、同一操作成本。建议至少 30 个独立配对启动块，若 pilot 表明不足则提前扩大。每个块内各组使用相同种子、独立新盘，顺序平衡随机化，记录清单和摘要。每次启动预热 5 图，计时 30 图。主对照两组共 60 次正式启动、1,800 次计时运行。其余对照按问题选子集，不做无意义的全因子乘积。
3. **固定环境。** 单 hart RV64 QEMU，固定同一 CPU 亲和性、工具链、镜像、时钟、串口与日志等级。正式主实验串行启动，另做并行敏感性复测。记录两仓提交、dirty diff 摘要、特性位、工作量、输入版本、启动号、组、seed、worker 拓扑和 host 负载。无提示镜像与同镜像开关两套对照都保留。
4. **分层打点。** Host 单调钟从已编译图进入执行前到最后持久结算，计入 open、排队、序列化、ACK 和关闭，另记首次启动和最后产物可见时间。Guest 同钟记录接单、入队、首次运行、阻塞、唤醒、结果、回收。禁止跨时钟直接相减。热路径累计计数，结束后批量导出。冷启动与复用会话分表。
5. **审计与复测。** 每个 attempt 保存 `manifest.json`、`serial.log`、`host.jsonl`、`guest.csv`、`checks.json`。按 block/arm/seed/graph/round/ticket 关联，保留被取消、超时、失败和异常退出。基础设施失败标记原因并重跑完整配对块，原记录保留。执行错误不能删掉换样。成功延迟与全样本成功率同时发布，另对超时按预注册上限计入做敏感性分析。

主指标采用 Host 端到端耗时。先计算每次启动的计时图中位数 `T`，再算每块相对改善 `d_b = 1 − T_K,b / T_GU,b`。报告 `median(d_b)` 与按完整块成对 bootstrap 10,000 次的 95% 区间。种子固定。不能把同一次启动的 30 图当作独立启动。尾延迟用每次重采样保留块内所有图再估 P95，P99 仅在样本充足时报告。次要比较明确标注探索性，若作多项正式推断则提前指定 Holm 校正。

| 维度 | 至少报告 |
|---|---|
| 性能 | Host 总时长、Guest 完成时长、P95、吞吐、单位图 CPU ticks、串口字节与往返、调度耗时 |
| 归因 | 入队到首次运行、实际阻塞、唤醒后等待、有效交接、提示改变选择占比、组内长尾、批次空转。重叠时间不能直接相加 |
| 公平 | 对持续饱和组算 `max abs(实际 CPU 份额 − 权重份额)`，另列普通任务最大等待、进度和饥饿次数 |
| 正确性 | 错误派发、错误授权、旧版本可见写、重复提交、证据缺失、未决票据、残留进程/域/快照/能力和页框高水位 |
| 适用性 | 按真实任务数和墙钟时间加权的可准入率、回退原因、端到端改善。N 与 W5 单列，不用 QEMU 数据推断原生硬件吞吐 |

## 7. 合入门槛与结论模板

下列数值为**建议的工程门槛**，应结合 S0 基线调整并于正式采样前冻结。它们用于决定是否承担维护成本，并非已测结果或领域标准。

- **正确性先行。** 任一越权、不可解释的旧写、重复提交、遗漏步骤、屏障破坏、可复现泄漏或饥饿都停止合入。故障组允许明确 UNKNOWN，不允许伪报成功。零观察错误不等于形式化证明。
- **传输与持图分开。** 若 HB 已得到主要收益，GU 相对 HB-sort 的改进区间覆盖零且没有额外正确性要求，交付批量适配器即可。若 G0 能可靠拒绝漏前驱任务，只能主张这项校验价值。
- **内核门槛。** 建议 W2 的 K 对 GU 端到端改善中位数 ≥5%，95% 区间下界 >0，且 W3 机制指标能解释变化。W0 回退不超过 2%，W4 组份额最大误差相对 GU 增量 ≤2 个百分点，普通任务 P95 等待回退 ≤5%。护栏用区间上界判断，样本不足标为未决。单独 K 优于 KN、但不优于 GU，说明接口成本吞掉收益。
- **应用启用。** 只有 W5 实际任务复测也通过正确性和预先约定的延迟目标，才为对应资源开启。W2 成功、W5 无收益时只发布研究原型。若本地 N 更快，单独说明隔离需求及为此支付的代价。
- **独立的安全结论。** 若 Guest 单发布代理已经挡住所有受测旧写，缺乏扩展内核发布机制的证据。只有真实存在绕过代理的受控访问路径，且内核在同一威胁模型下能消除它，才继续 S4。不能用安全实验替代调度收益证明。

最终报告建议按“适用负载、最强对照、配对差值与区间、反例、代价、保留在哪一层”逐项填写。P11 的等待继承、写时复制与巡检数据只用于复现既有基线，不计为 ACG 下沉的增益。

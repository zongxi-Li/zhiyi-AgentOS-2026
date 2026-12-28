# 知弈架构阅读指南

[ACG 下沉到 rCore 的技术方案与对照实验](11-ACG下沉到rCore的技术方案与对照实验.md) 讨论 Guest 执行、内核调度和验证边界，当前处于设计阶段。

[仓库首页](../../README.md) · [六个应用目录](../../apps/README.md) · [内核源码](../../apps/agentOS/src/README.md) · [13 个部件](../../apps/agentOS/src/components/README.md) · [验证入口](../../TEST/README.md)

如果只读一条路径，建议跟踪一次 Mission 从提交到节点执行的过程。先查[请求链图](kinlin-agentos-current-architecture.md)，再拿一个具体问题对照下方代码。普通 OScode 聊天、桌面文件和 PTY 则从[应用导航](../../apps/README.md)进入。

## 五个平面怎样落到代码

沿用《知弈 AgentOS 开发文档》揭榜挂帅版（2026-11-24）第 4 章的五平面术语。第 7、8 章的模块名用于查找相应实现。源码核对基线为 `0245e478`。首页的六层图按能力展开，这张表按职责定位代码。一个请求可以同时涉及多个平面。

| 平面 | 负责回答的问题 | 当前实现 |
| --- | --- | --- |
| 交互与应用 | 谁提交、在哪里展示和审核 | [Vue 工作台](../../apps/frontend/src/workbench/README.md)、[桌面宿主](../../apps/desktop/README.md)、[Fastify 网关](../../apps/backend/src/README.md)、[FastAPI](../../apps/agent/app/README.md) |
| 控制 | 当前目标属于哪个工程，本次执行使用哪个版本 | [工程管理器](../../apps/agentOS/src/components/mission/README.md)、[运行编排](../../apps/agentOS/src/runtime/orchestration/README.md) |
| 认知与计算 | 如何把目标转为计划和可验证的图 | [规划器](../../apps/agentOS/src/components/planner/README.md)、[ACG 合同](../../apps/agentOS/src/contracts/acg/schema.py)、[包编译器](../../apps/agentOS/src/components/planner/package_compiler.py) |
| 运行与资源 | 哪些步骤就绪，由谁承载，执行产生什么结果 | [调度器](../../apps/agentOS/src/components/scheduler/README.md)、[资源器](../../apps/agentOS/src/components/resource/README.md)、[执行器](../../apps/agentOS/src/components/executor/README.md)、[环境器](../../apps/agentOS/src/components/environment/README.md) |
| 治理与可信 | 哪些信息能传递，何时阻断，怎样恢复 | [通信](../../apps/agentOS/src/components/communicator/README.md)、[记忆](../../apps/agentOS/src/components/memory/README.md)、[审计](../../apps/agentOS/src/components/auditor/README.md)、[恢复](../../apps/agentOS/src/components/recovery/README.md)、[安全](../../apps/agentOS/src/components/safe/README.md) |

[附件](../../apps/agentOS/src/components/attachments/README.md)把用户材料接入任务输入。[进化器](../../apps/agentOS/src/components/evolution/README.md)处理历史轨迹和版本候选。它们按各自场景参与，阅读单次执行时可以先跳过。

## 跟踪一次运行

以下是代码阅读顺序。不同任务可能复用已编译的包、进入审核、等待派发或从检查点继续。

| 顺序 | 查找对象 | 代码位置和判断依据 |
| --- | --- | --- |
| 1 | Mission、Run | [RuntimeApplication](../../apps/agentOS/src/runtime/orchestration/workflow.py) 的 `create_mission` 与 `prepare_run`。同一工程可能有多个 Run，先确认本轮 ID 和输入 |
| 2 | TaskPlan、Blueprint | [任务分解](../../apps/agentOS/src/components/planner/task_decomposer.py) 与 [蓝图构造](../../apps/agentOS/src/components/planner/acg_lowerer.py)。核对步骤、依赖和能力要求 |
| 3 | CompiledACGPackage | [ACGGraphCompiler.compile](../../apps/agentOS/src/components/executor/compiler.py) 对照蓝图 ID、版本和摘要，再由 `build_execution_graph` 检查包校验和 |
| 4 | ExecutionGraph、就绪集 | [ACGExecutionGraph.ready_steps](../../apps/agentOS/src/components/executor/graph.py) 调用 [select_ready_steps](../../apps/agentOS/src/components/scheduler/service.py)，根据前驱、活动集合和条件汇合选出步骤 |
| 5 | 资源绑定和执行尝试 | [运行时执行服务](../../apps/agentOS/src/runtime/orchestration/execution/acg_execution.py) 调用 [ResourceBinder.wait_ready](../../apps/agentOS/src/components/resource/allocation/binder.py)，管理租约和调用边界 |
| 6 | 节点输入、证据与输出 | 从 [ACGNodeRunner](../../apps/agentOS/src/components/executor/node_runner.py) 查上下文、审计和结果引用，沿 [值存储](../../apps/agentOS/src/components/executor/value_store.py) 核对所属 Run |
| 7 | 展示与恢复 | [工作台投影](../../apps/agentOS/src/runtime/projections/workspace.py) 用于显示。[检查点](../../apps/agentOS/src/components/recovery/checkpoint.py) 与 [运行时恢复](../../apps/agentOS/src/runtime/orchestration/execution/runtime_recovery.py) 处理恢复 |

## 对照旧文档时容易走错的地方

| 参考位置 | 当前代码的对应关系 |
| --- | --- |
| §4.1、§8.11 中的 WorkflowRuntime | 公开类型是 [ExecutionRuntime](../../apps/agentOS/src/runtime/workflow_runtime.py)，方法主体在 `RuntimeApplication`，后台任务由 [RunExecutionCoordinator](../../apps/agent/app/execution/coordinator.py) 持有 |
| §7.3.2、§8.3 的 SchedulerService.schedule_ready | 就绪选择和资源准入已分开。图上已就绪的步骤仍可能等待容量。另有 [mission/progress.py](../../apps/agentOS/src/components/mission/progress.py) 只汇总进度 |
| §4.2 的设计态和运行态 | 排查修订时还要区分物化、激活、交接、许可与派发。见[运行编排](../../apps/agentOS/src/runtime/orchestration/README.md)与[派发测试](../../TEST/tests/runtime/test_dispatch_admission.py) |
| §8.10 的联邦隐私协同 | [模型分区接入](../../apps/agentOS/src/components/safe/integration/model_partition.py) 可验证分区计划，执行接口仍报告不可用。独立 Safe 实验与产品主链分别验证 |
| §8.12 的存储一致性 | [平台消息](../../apps/backend/src/db.ts)、[身份仓储](../../apps/agentOS/src/storage/README.md)、[工作流记录](../../apps/agentOS/src/support/README.md) 和部件专属存储分别维护。按对象选择查询入口 |
| §8.13、§9 的接入与展示 | 当前原生栈使用 Vue、Fastify、FastAPI。OScode 还提供 [rCore Guest 宿主适配](../../apps/agentOS/src/adapters/kernel/rcore_backend.py)，具体可用性取决于运行环境与握手结果 |

## 维护规则

- 改用例入口时更新本页或[应用导航](../../apps/README.md)。算法、输入输出、错误与测试写在所属模块的 README。历史演示和实验成绩留在原始记录中。
- 目录保持 `apps → agentOS → src → components → 具体部件` 的阅读层级。五平面和核心、基础、增强分组只用于导航。变更目录前先看[架构约束](../../TEST/tests/architecture/test_directory_convergence.py)。
- 发现重复名称时先明确职责。`storage` 与 `support/stores`、图调度与资源绑定分别有独立的调用方和数据边界。确需迁移时同步修改导入、装配、测试和本地链接。

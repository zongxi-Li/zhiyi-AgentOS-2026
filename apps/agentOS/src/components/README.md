# AgentOS 部件索引

[内核分层](../README.md) · [应用导航](../../../README.md) · [五平面与代码对照](../../../../docs/架构设计/README.md)

目录使用 13 个固定英文名。下表的分组沿用[内核设计](../../README.md)，表示职责。一次请求只需要经过与当前操作有关的部件。

## 核心部件

| 从问题出发 | 先读 | 再看 |
| --- | --- | --- |
| 工程目标如何变成某一次 Run 的输入 | [工程管理器 mission](mission/README.md) | [工程语义](mission/semantic_service.py) |
| 任务分解正确但图连接不对 | [规划器 planner](planner/README.md) | [语义保持](planner/acg_semantic_validator.py) |
| 前驱已完成，为何还没有就绪 | [调度器 scheduler](scheduler/README.md) | [依赖与汇合组](scheduler/service.py) |
| 已就绪，为何还拿不到运行资源 | [资源器 resource](resource/README.md) | [绑定与容量租约](resource/allocation/binder.py) |
| 哪个步骤提交了当前结果 | [执行器 executor](executor/README.md) | [节点执行](executor/node_runner.py) |
| 上游提供的字段为何没有进入下游上下文 | [通信器 communicator](communicator/README.md) | [受控装配](communicator/broker.py) |
| 跨步骤召回了什么信息 | [记忆器 memory](memory/README.md) | [读写服务](memory/service.py) |
| 为什么节点需要审核，或任务不能交付 | [审计器 auditor](auditor/README.md) | [任务验收](auditor/task_acceptance.py) |
| 中断后如何继续，重启时如何处置遗留任务 | [恢复器 recovery](recovery/README.md) | [运行时恢复](../runtime/orchestration/execution/runtime_recovery.py) |

## 基础与增强部件

| 分组 | 部件 | 维护范围 |
| --- | --- | --- |
| 基础 | [材料存储 attachments](attachments/README.md) | 原件、文本提取、材料归属与上下文 |
| 基础 | [环境器 environment](environment/README.md) | [内容清单](environment/content/README.md)、[Hands](environment/hands/README.md)、[compact](environment/compact/README.md) |
| 增强 | [进化器 evolution](evolution/README.md) | 轨迹、提案、评估、版本发布边界 |
| 增强 | [安全部件 safe](safe/README.md) | 拆分推理、激活、隐私预算和接入限制 |

## 跨部件改动

用 [RuntimeApplication](../runtime/orchestration/workflow.py) 定位用例入口，再到部件找算法。例如“重试后读到了不同的记忆”会经过恢复、执行器输入快照与记忆读取。先查 Run 和尝试标识，再对照[重放测试](../../../../TEST/tests/components/executor/test_memory_input_replay.py)。

新增部件前检查[目录约束](../../../../TEST/tests/architecture/test_directory_convergence.py)。文档应写明输入输出、入口、失败表现和最短验证路径。对跨部件流程，保留一份[运行时说明](../runtime/README.md)，各部件链接到对应入口。

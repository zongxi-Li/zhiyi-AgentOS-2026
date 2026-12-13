# 调度器 · scheduler

[部件索引](../README.md) · [内核分层](../../README.md) · [运行时](../../runtime/README.md)

回答给定执行状态下哪些 Step 可以进入下一批。输入包含节点顺序、依赖、汇合组和完成、跳过、活动集合，输出是按图顺序排列的节点 ID 元组。

## 源码阅读顺序

1. [ACGExecutionGraph.ready_steps](../executor/graph.py) 从执行状态整理候选步骤。[蓝图辅助入口](blueprint.py) 复用同一套选择规则。
2. [dependency_status 与 select_ready_steps](service.py) 排除非步骤、已完成、活动中和跳过的节点，再判断依赖。`limit=0` 返回空元组，负数触发 `ValueError`。
3. [运行时执行服务](../../runtime/orchestration/execution/acg_execution.py) 为就绪步骤调用 [ResourceBinder.wait_ready](../resource/allocation/binder.py)。候选评分、容量和租约在资源器里处理。

## 从就绪到执行

```mermaid
flowchart TB
    Step["候选步骤"] --> Check{"前驱和汇合条件"}
    Check -->|跳过| Skip["标记跳过"]
    Check -->|未满足| Wait["等待前驱变化"]
    Check -->|满足| Ready["进入就绪集"]
    Ready --> Bind["申请资源绑定<br/>wait_ready"]
    Bind -->|已分配| Run["持有租约并执行"]
    Bind -->|容量不足| Queue["排队等待资源"]
    Queue -->|唤醒重查| Bind
    Bind -->|拒绝| Reject["记录调度失败"]

    classDef ready fill:#eaf2ff,stroke:#547db6,color:#183b71
    classDef wait fill:#fff2df,stroke:#ba7334,color:#774215
    classDef success fill:#e6f6f1,stroke:#398476,color:#115346
    classDef failure fill:#ffeced,stroke:#b85865,color:#81263b
    class Step,Check,Ready ready
    class Wait,Queue wait
    class Bind,Run success
    class Reject failure
```

图上等待前驱和等待资源是两种情况。前者尚未进入就绪集，后者已经过依赖判断。资源等待如设置了超时，还要检查返回时的排队状态。

## 排查与扩展

以分支 A、B 汇合到 C 为例。若 A 已完成、B 跳过，且两者属于 C 的同一个声明汇合组，C 可进入就绪集。若整组跳过，C 也跳过。若 B 是普通必需前驱，跳过 B 同样会让 C 跳过。

排查节点等待时先看依赖与活动集合。节点已就绪却未启动，再查资源拒绝原因和租约。区别于 [Mission 进度计算](../mission/progress.py)，此处没有数据库写入。

## 验证

从仓库根目录按[测试说明](../../../../../TEST/README.md)运行 [graph_selection](../../../../../TEST/tests/components/scheduler/test_graph_selection.py)、[binder](../../../../../TEST/tests/components/scheduler/test_binder.py)。

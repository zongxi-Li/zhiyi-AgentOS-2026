# 恢复器 · recovery

[部件索引](../README.md) · [内核分层](../../README.md) · [运行时](../../runtime/README.md)

一次节点失败、一处可恢复的中断和一次服务重启各有不同入口。先查原始失败事件与已有检查点，再决定应该读哪条路径。

## 源码阅读顺序

| 情况 | 输入与处理 | 结果 |
| --- | --- | --- |
| 节点失败 | [failure](failure.py) 转换异常，[RecoveryService.propose](service.py) 调用 [策略](planner.py) 和 [校验](validator.py) | 返回 `RecoveryPlan`，无效计划抛出 `ValueError` |
| 匹配已有处理方案 | [RecoveryRecipeRegistry](recipes.py) 按失败事实和应用次数匹配 | 返回候选方案，调用方负责执行 |
| 从中断继续 | [ACGCheckpointStore](checkpoint.py) 按 Run、检查点和版本读取快照 | [RuntimeApplication.resume_from_checkpoint](../../runtime/orchestration/workflow.py) 协调恢复 |
| 服务重启 | [协调器启动逻辑](../../../../agent/app/execution/coordinator.py) 调用[运行时恢复](../../runtime/orchestration/execution/runtime_recovery.py) | 处理失去执行者的 Run，并保留有明确交接语义的状态 |

## 服务重启时的判定顺序

下图跟踪一个未终态 Run。启动扫描先检查图激活记录，再判断审核与规划状态。协调器随后单独核对已接受的派发命令。

```mermaid
flowchart TB
    Scan["分批读取未终态 Run"] --> Active{"有图激活记录？"}
    Active -->|是| Verify["校验激活证据<br/>保留交接边界"]
    Active -->|否| Review{"等待人工审核？"}
    Review -->|是| Hold["核对审核信息<br/>保留等待状态"]
    Review -->|否| Plan{"有规划循环和蓝图？"}
    Plan -->|是| Retry["标记 RETRYING<br/>设置 restartPending"]
    Retry --> Submit["协调器重新提交"]
    Plan -->|否| Interrupted["检查中断状态<br/>必要时结束任务"]

    classDef check fill:#eaf2ff,stroke:#547db6,color:#183b71
    classDef hold fill:#fff2df,stroke:#ba7334,color:#774215
    classDef resume fill:#e6f6f1,stroke:#398476,color:#115346
    class Active,Review,Plan check
    class Verify,Hold,Interrupted hold
    class Retry,Submit resume
```

图激活证据缺失会触发校验错误。只有执行许可、没有已接受的派发记录时，协调器不会据此重启节点。

## 排查与扩展

出现重复执行疑虑时保留原 Run、尝试、检查点版本和外部操作回执。不能单凭检查点存在就重放带副作用的步骤。遇到重启后仍在运行的记录，检查图激活、等待审核和规划重试标记，再查 [分批扫描](../../support/stores/sqlite_workflow_store.py)。

## 验证

从仓库根目录按[测试说明](../../../../../TEST/README.md)运行 [recipes](../../../../../TEST/tests/components/recovery/test_recipes.py)、[acg_checkpoint_store](../../../../../TEST/tests/test_acg_checkpoint_store.py)、[parallel_checkpoint_recovery](../../../../../TEST/tests/runtime/test_parallel_checkpoint_recovery.py)。

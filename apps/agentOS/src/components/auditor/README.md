# 审计器 · auditor

[部件索引](../README.md) · [内核分层](../../README.md) · [运行时](../../runtime/README.md)

把执行中的风险与证据要求转为可追溯的决定。区分风险摘要、节点放行、产物验收与人工复核，排查时先确认看到的是哪一种结果。

## 源码阅读顺序

1. [AuditorService.assess](service.py) 对风险计数给出分数和等级。要追踪节点是否获准继续，读 [ExecutionAuditService.assess_node](execution_audit.py)。
2. 节点规则接收 [AuditRequest](../../contracts/governance.py)、风险计数及可选的记忆访问信息，输出 `PolicyDecision`。记忆违规或 critical 风险触发 `deny`，仅有 high 风险触发 `review`，其余情况由该规则返回 `allow`。
3. [DecisionStore](decision_store.py) 提供保存与核对接口。人工审核策略见 [human_review_policy](human_review_policy.py)，审核动作由 [运行时](../../runtime/orchestration/review/service.py) 协调。
4. 单件产物检查和任务整体交付分别见 [inspect_artifact](artifact_acceptance.py) 与 [evaluate_task_acceptance](task_acceptance.py)。

## 排查与扩展

拿到 `allow` 仍未交付时，核对决定的主体引用、产物要求与任务验收结果。节点规则使用引用和计数，不能据此断言已核实原文。修改优先级时加入多风险共存用例，并验证回读的决定与主体匹配。

## 验证

从仓库根目录按[测试说明](../../../../../TEST/README.md)运行 [execution_audit](../../../../../TEST/tests/components/auditor/test_execution_audit.py)、[decision_store](../../../../../TEST/tests/components/auditor/test_decision_store.py)、[task_acceptance](../../../../../TEST/tests/components/auditor/test_task_acceptance.py)。

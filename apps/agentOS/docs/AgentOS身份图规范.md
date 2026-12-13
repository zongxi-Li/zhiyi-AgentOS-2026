# AgentOS 身份图规范

[内核入口](../src/README.md) · [领域模型](../src/domain/models.py) · [身份仓储](../src/storage/README.md) · [HTTP 路由](../../agent/app/api/agentos.py)

[ExecutionRuntime](../src/runtime/workflow_runtime.py) 负责推进执行图。身份图记录工程、语义任务、蓝图、运行和执行尝试之间的关系，用于回答某个步骤为何执行、用了哪些资源、结果来自哪次尝试。

## 从一次执行追溯来源

`IdentityResolver.resolve_execution_origin` 从步骤执行标识出发，查找所属的尝试、运行、蓝图、任务及资源绑定。详见[解析器](../src/domain/identity_graph/resolver.py)。

```mermaid
flowchart LR
    Mission --> SemanticTask
    Mission --> WorkflowRun
    WorkflowRun --> AcgBlueprint
    AcgBlueprint --> Node["ACG 节点"]
    SemanticTask -->|任务绑定| Node
    WorkflowRun --> Attempt
    Attempt -->|资源绑定| ExecutionBinding
    Attempt --> StepExecution
```

- [PlannerIdentityBridge](../src/runtime/orchestration/identity/planner_bridge.py) 根据 `TaskPlan` 中的语义键登记 `SemanticTask`。任务描述要完成的工作，ACG 节点描述蓝图中的具体实现。
- 按 `blueprintId` 和 `acgNodeId` 查找主任务绑定。`graphId` 标识运行时图，不能替代蓝图主键。
- `WorkflowRun` 是身份图中的运行实体。`RuntimeRunRecord` 保存运行时状态，包含步骤、执行状态和检查点等信息。同一个 `runId` 关联这两种记录。

## 修订与重试

蓝图按版本保存。修订时保留已有蓝图，检查新图、任务绑定、受保护的已执行节点和交接证据，随后将 Run 关联到已接受的蓝图。对应实现见[图修订](../src/runtime/orchestration/graph/graph_revision.py)、[图激活](../src/runtime/orchestration/graph/graph_activation.py)和[执行交接](../src/runtime/orchestration/graph/graph_handoff.py)。

[身份存储](../src/storage/schema.py) 对 `(run_id, task_id, attempt_number)` 设置唯一约束。重放同一次尝试须沿用其身份。步骤执行与尝试必须属于同一个 Run 和语义任务。详见[仓储实现](../src/storage/repositories.py)和[生命周期控制](../src/components/mission/identity_lifecycle.py)。

## 查询与恢复

运行记录和身份图分别写入工作流库与身份库。[身份投影](../src/runtime/orchestration/identity/identity_projection.py) 消费运行事件，[启动对账](../src/runtime/orchestration/identity/reconciliation.py) 根据持久化记录检查投影差异。排查任务进度时先查运行记录，再查投影健康度。

以下路径相对于 HTTP 前缀 `/agentos/v2`。该前缀标识接口协议。

| 查询 | 路径 |
| --- | --- |
| 工程和历史运行 | `/missions/{mission_id}`、`/missions/{mission_id}/runs` |
| 运行执行树和尝试 | `/runs/{run_id}/execution-tree`、`/runs/{run_id}/attempts` |
| 执行详情和来源 | `/step-executions/{step_execution_id}`、`/step-executions/{step_execution_id}/provenance` |
| 投影积压和对账 | `/identity/health` |

回归用例见[身份图解析](../../../TEST/tests/domain/identity_graph/test_identity_graph.py)、[运行时投影](../../../TEST/tests/runtime/test_identity_projection_lifecycle.py)和[存储测试](../../../TEST/tests/storage/identity/)。

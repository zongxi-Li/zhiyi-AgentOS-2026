# 领域模型

[内核分层](../README.md) · [测试导航](../../../../TEST/README.md)

共享实体、关系和生命周期约束集中在这里。理解持久化记录时先看 [models](models.py)，沿 [仓储接口](repository/contracts.py) 追踪到 [SQLite 仓储](../storage/repositories.py)。

- 身份关系查 [relations](identity_graph/relations.py)，绑定查 [bindings](identity_graph/bindings.py)，解析查 [resolver](identity_graph/resolver.py)。
- 状态是否允许变化查 [require_transition](lifecycle.py)，状态怎样映射到展示模型查 [lifecycle_projection](lifecycle_projection.py)。
- 图上条件与关系运算查 [acg_graph](acg_graph.py)。何时推进节点由[执行器](../components/executor/README.md)决定。

保持领域规则独立于具体数据库和服务。变更时验证 [身份投影生命周期](../../../../TEST/tests/runtime/test_identity_projection_lifecycle.py) 和 [导入约束](../../../../TEST/tests/architecture/test_directory_convergence.py)。

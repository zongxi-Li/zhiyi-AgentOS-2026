# 测试导航

[仓库首页](../README.md) · [架构导航](../docs/架构设计/README.md) · [部件索引](../apps/agentOS/src/components/README.md)

从仓库根运行，Python 与 Node 依赖见 [Agent 环境](../apps/agent/README.md) 和 [CI 配置](../.github/workflows/application-ci.yml)。换成某个 README 给出的测试文件路径即可缩小验证范围。

```powershell
python -m pytest --rootdir=. -c apps/agentOS/pytest.ini TEST/tests/architecture -q
python -m pytest --rootdir=. -c apps/agentOS/pytest.ini TEST/tests/components/scheduler/test_graph_selection.py -q
```

| 改动范围 | 对应测试 |
| --- | --- |
| 目录分组、依赖方向与文档导航 | [architecture](tests/architecture/) |
| 部件算法、输入输出和存储合同 | [components](tests/components/) · [support](tests/support/) |
| 跨部件执行、派发、恢复和投影 | [runtime](tests/runtime/) |
| 拆分推理与隐私相关实现 | [safe](tests/safe/) |
| HTTP、生命周期、OScode、Guest | [Python 应用测试](../apps/agent/tests/) |
| 平台、数据库与网关 | [后端测试](../apps/backend/test/) · [后端 CI](../.github/workflows/backend-ci.yml) |
| 聊天和工作台交互 | [前端用例](../apps/frontend/src/views/) · [工作台核心](../apps/frontend/src/workbench/core/) |

## 易混淆的测试位置

- 工程语义分布在 [runtime](tests/runtime/test_mission_semantic_convergence.py) 和 [support](tests/support/test_mission_semantic_store.py)。
- 资源绑定用例在 [scheduler](tests/components/scheduler/test_binder.py)，实现位于资源器的 [binder](../apps/agentOS/src/components/resource/allocation/binder.py)。
- [内容清单测试](tests/components/content/test_manifest_store.py) 对应 `environment/content`。Hands 和 compact 还有各自的 Node 测试。

区分模拟、真实服务集成和端到端验收。运行带外部依赖的用例时用 `-rs` 查看跳过原因，保留所用配置与测试范围。

# 计算图导出

[内核分层](../README.md) · [测试导航](../../../../TEST/README.md)

[ACGToolsService](service.py) 提供两个入口。`serialize` 调用 [serializer](serializer.py) 将模型或 JSON 值序列化。`export` 接收图字典，由 [exporter](exporter.py) 分派到 [Mermaid](mermaid.py) 或 [DOT](graphviz.py)。

修改图形展示时，先检查输入节点、边和 [标签](labels.py)，再分别查看两种文本输出。验证时使用同一张含条件分支的图，逐项核对节点标识、边方向和转义字符。

如需改变运行依赖，转到[规划器](../components/planner/README.md)。文件与命令工具在[环境器](../components/environment/README.md)。

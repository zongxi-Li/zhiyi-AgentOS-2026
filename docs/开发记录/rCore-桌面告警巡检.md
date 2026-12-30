# OScode 桌面端的 rCore 告警巡检

如果只需要查询一次、统计或保存报告，可以使用 [P14 自然语言组队](rCore-自然语言组队.md)。本文介绍等待文件变化、按告警触发组队的持续巡检。

在 OScode 选择 rCore Guest，使用流式聊天，开启工具并选择宿主机模型。默认“请求批准”模式下只需一次审批。审批允许监听最多 120 秒、最多组队两次、每轮新建一份报告。拒绝或过期时不会启动监听。

## 演示

发送 `演示 scheduler 告警巡检并保存报告` 或 `/team-watch-demo 演示 scheduler 告警巡检并保存报告`。这两种写法都使用临时 QEMU，演示内容是 AgentFS 样本的告警转换。样本没有采集真实的调度器故障。

常驻 Guest 必须在线。桌面 AI 服务还需要 Docker 和本地镜像，默认使用 `rcore-oscode-guest:live-v1`，可通过 AI 服务设置 `RCORE_PATROL_DEMO_IMAGE` 指定其他支持 P12 的镜像。演示不会拉取镜像或挂载常驻 Guest 工作盘。串口仅映射到本机的动态端口。

| 样本版本 | 状态 | 验收行为 |
| --- | --- | --- |
| v2、v3 | ready | 建立基线并继续等待 |
| v4 | alert | 启动第一支团队，核验第一份报告 |
| v5 | alert | 保持告警，不再组队 |
| v6 | ready | 恢复正常 |
| v7 | alert | 启动第二支团队，核验第二份报告，回收监听进程 |

对话正文会显示临时 Guest 的启动标识、监听 PID、各角色的 PID、执行域和实例号、IPC 消息号及回读的报告正文。打开“内核轨迹 → 进程”查看回执。PID 可以复用，用启动标识和实例号区分进程。临时 Guest 结束后原文件随实例移除，历史对话保留报告正文。文件面板和内核实验室仍指向常驻 Guest。

## 协作拓扑

打开「对话信息 → 协作拓扑」。面板沿用 Workbench 的 AcgTopologyGraph、AcgExecutionFlow 和 AcgExecutionNode，侧栏使用纵向布局。默认跟随最新团队，可切换到其他轮次，点击节点查看角色实例和退出状态。

数据来自本次巡检使用的 Guest。后端复用已有的 patrol 和 team 轮询，在回执变化时通过聊天流推送 activity.patrolTopology。前端按会话消息、启动标识和团队区分任务，使用实例号区分复用同一 PID 的进程。无需前端再连接串口或创建 Workbench 工作流。

箭头表示 P12 的执行依赖，只有检索到复核的 IPC 消息号有单独回执。节点状态依据成员请求、退出和回收信息，不能据此推断线程正在占用 CPU。报告通过逐字回读之后才显示文件名。历史对话展示最后的快照，旧版记录只展示可从工具回执确认的成员及连线。

## 监听已有文件

发送 `/team-watch alpha scheduler` 或 `巡检 alpha 文件中的 scheduler 告警并保存报告`。alpha 必须是当前 Guest 内可访问的 AgentFS 文件，内容为不超过 72 字节的完整索引记录，例如 `scheduler=ready`。已有文件由业务写入方更新。巡检器不会改写源文件。初始告警不会直接触发团队，状态由正常变为告警后才触发。到期时按已核验报告的实际数量结束。

聊天入口按固定句式解析。模型仅收到角色任务及字段，在宿主机为检索和复核选择关键字、字段名。返回值必须与已批准的字段一致。Guest 负责事件监听、角色创建、IPC、汇总、写报告和资源回收。若缺少 RPC、模型回复不符、报告版本错误或回收未确认，任务会显示未完成，禁止用普通 Monitor 的唤醒结果代替。

## 复测

在仓库根目录的 PowerShell 运行以下命令。集成测试使用真实 Docker QEMU 和固定模型回复，测试会自行移除临时实例。

```powershell
$env:ZHIYI_PATROL_QEMU_TEST = "1"
python -m pytest apps/agent/tests/test_chat_guest_patrol.py -q
```

常驻 Guest 返回 `NOT_AUTHORIZED` 时检查 AI 进程的 Bridge 会话绑定。重启宿主服务时需要沿用已配置的 `RCORE_KERNEL_BRIDGE_SESSION_ID`。不要将会话值写入日志、文档或仓库。

# 平台与网关代码

[后端运行说明](../README.md) · [应用导航](../../README.md)

从 [main](main.ts) 和 [createApp](app.ts) 查启动、身份和路由注册。若请求还没有发往 Python，先检查 [identity](identity.ts)、[config](config.ts) 以及 [lifecycle](lifecycle.ts)。

## 按问题定位

| 现象 | 入口与状态 |
| --- | --- |
| 对话记录或业务数据不对 | [平台接口](platform.ts) 与 [数据库投影](db.ts)。正文和时间线可能按区间存储，返回时由 `messageWire` 还原 |
| 重连后消息缺失 | [chat](chat.ts) 处理命令，[ChatExecutions](chatExecutions.ts) 先发快照再跟随事件，[StreamCapture](chatCapture.ts) 聚合内容 |
| 终态写入失败或取消 | [ChatExecutions](chatExecutions.ts) 跟踪活动请求及待恢复 ID。重试只针对终态写入。收件箱处理见 [registerChat](chat.ts) |
| Python 已返回但界面缺少字段 | 对照 [gateway](gateway.ts) 与 [字段投影](gateway-projections.ts)，再检查前端类型与消费点 |
| 工具状态文字不一致 | [共享流处理](../../../packages/shared/chat-stream/index.mjs) 同时供前后端使用 |

验证时优先选取 [聊天执行](../test/chat-executions.test.ts)、[网关](../test/gateway.test.ts) 与 [PostgreSQL 集成](../test/platform.integration.test.ts)。数据库测试需准备独立的测试环境。

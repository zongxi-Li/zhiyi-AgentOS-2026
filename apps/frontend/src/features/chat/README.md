# OScode 聊天

[前端导航](../../../README.md) · [聊天页面](../../views/ChatView.vue) · [消息气泡](../../components/MessageBubble.vue)

从 [ChatView](../../views/ChatView.vue) 追踪用户操作，从 [Pinia store](../../stores/chat.ts) 追踪会话状态、历史恢复和发送。调整某一项行为时可直接从下列文件进入。

| 行为 | 文件 |
| --- | --- |
| 对话历史导航与首页动画 | [轮次与提纲](turns.ts) · [历史导航轨测量与跳转](useChatMinimap.ts) · [目录轨道](../components/ChatMinimap.vue) · [历史列表](../components/ChatHistoryPanel.vue) · [Logo 动画](useHeroLogoMotion.ts) |
| 输入与历史消息 | [附件草稿](attachmentDraft.ts) · [消息类型和元数据恢复](message.ts) |
| 流式处理 | [执行流](executionStream.ts) · [前后端共享协议](../../../../../packages/shared/README.md) |
| 执行详情 | [执行摘要](executionSummary.ts) · [缓存指标](cacheMetrics.ts) · [内核记录](kernelTrace.ts) |
| 页面样式 | [分区样式](styles/) 由 ChatView 按顺序以 scoped 方式引入 |

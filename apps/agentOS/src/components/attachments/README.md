# 附件与材料存储 · attachments

[部件索引](../README.md) · [内核分层](../../README.md) · [运行时](../../runtime/README.md)

接收 Mission 的输入材料，保存原件并提取可引用的内容。附件 ID 标识材料，提取出的内容可进入任务输入。长期记忆准入另见[记忆器](../memory/README.md)。

## 源码阅读顺序

1. [InputAttachmentService.upload](service.py) 校验扩展名、MIME、单文件与总量限制。原件由 [AttachmentStorage](storage.py) 管理。
2. [DocumentTextExtractorRegistry](extractors.py) 根据文件匹配文本、PDF、DOCX 等提取器。材料元数据由 [SQLiteInputAttachmentRepository](../../storage/repositories.py) 管理。
3. 正文通过[内容清单](../environment/content/README.md)组织。处理结果写为 ready 或 failed。[AttachmentContextBuilder](service.py) 组合附件时核对所有者、状态和字符预算。

## 排查与扩展

找不到附件、所有者不符、未就绪分别对应 404、403、409。增加格式时一起检查 MIME、提取器注册、尺寸上限与失败记录。OScode 的[插入正文](../../../../frontend/src/views/ChatView.vue)会把文本放入草稿，排查它时从聊天界面入手。

## 验证

从仓库根目录按[测试说明](../../../../../TEST/README.md)运行 [attachments](../../../../../TEST/tests/components/attachments/test_attachments.py)、[manifest_store](../../../../../TEST/tests/components/content/test_manifest_store.py)。

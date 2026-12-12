# 内容清单与工作集

[环境器](../README.md) · [附件入口](../../attachments/README.md) · [数据合同](../../../contracts/content.py)

输入材料可能大于一次模型调用的上下文。清单描述材料由哪些片段组成，工作集记录处理到哪个单元。二者分开后，读取方可以按需访问内容。

## 读写路径

- 写入时从 [ContentManifestStore](store.py) 的 `create_manifest`、`append_fragment`、`seal_manifest` 读起。已有完整字节时看 `create_from_bytes`。
- 读取时按需求选择 `read_fragment`、`read_page` 或 `stream_assembly`。需要完整结果时再看 `assemble`。
- 分批处理时从 [ContentWorksetSession](workset.py) 的 `pending_units` 检查剩余工作，沿 `persist_map_result` 追踪结果，最后看 `seal`。

排查缺页先核对清单 ID、顺序与封存状态，再确认工作集中的单元结果。修改持久化格式后运行 [清单测试](../../../../../../TEST/tests/components/content/test_manifest_store.py)。

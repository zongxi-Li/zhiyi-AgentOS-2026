# 前后端共享协议

前端和后端的 package.json 都通过本地依赖引用本目录。首次安装或锁文件更新后，在两个应用目录分别运行 `npm ci`。

| 入口 | 消费方 |
| --- | --- |
| [聊天流](chat-stream/index.mjs) 和 [类型声明](chat-stream/index.d.mts) | 前端与网关通过 `@zhiyi/shared/chat-stream` 读取同一套消息投影逻辑 |
| [运行默认值](runtime-defaults.json) | 网关和 Vite 通过包导出读取，Python 服务和本地启动脚本按源码路径读取 |

[便携包装配](../../ops/scripts/release/assemble_portable.py) 将共享包复制到网关依赖目录，并在 `apps/backend/dist/shared` 保留原生启动器和 Python 服务使用的 JSON 副本。

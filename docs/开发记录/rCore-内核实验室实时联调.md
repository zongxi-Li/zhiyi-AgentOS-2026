# rCore 内核实验室实时联调

桌面端切到 OScode 的 rCore Guest，在对话信息栏打开「内核实验室」。实时页每 2 秒读取一次，支持手动、1 秒、2 秒、5 秒和 10 秒。页面不可见或离开实验室时停止定时读取。错误后保留上次读数和时间，需刷新成功才能再次调参。实验档案单独使用 rCore 9d165ea 的 CSV。

## 连接与部署

本次桌面环境使用 127.0.0.1 的 44329 端口，Docker 容器名为 zhiyi-rcore-lab，重启策略为 unless-stopped。运行副本位于容器内 /lab/guest.img，删除容器前需备份工作盘。旧容器 zhiyi-rcore-terminal-acceptance 保留为停止状态，两者使用同一端口。开发容器的 4321 是另一份工作区，不作为本次数据源。新容器内的文件独立于源码树，源码修改需要重新构建和部署。

在 rCore 仓库执行 sh os/scripts/build-lab.sh 构建配套的 OSCODE 镜像，启动说明见该仓库 docs/bridge/GUEST_BRIDGE_IMPLEMENTATION.md。排查时先检查桌面启动器注入的 RCORE_KERNEL_BRIDGE_HOST、RCORE_KERNEL_BRIDGE_PORT 及实际 Guest 镜像，再检查握手和绑定。串口只能有一个客户端。普通用户测试镜像即使能连上 TCP 也无法处理 AOB 请求。

## 接口与复测

GET /ai/chat/guest-lab 通过共享的 RCoreBackend 调用 lab.sample。POST /ai/chat/guest-lab/tune 只接受 boot_id、domain_id、generation、parameter、value，携带最近一次成功采样的身份。每次只调整一个参数。域 CPU 权重为 1 到 16。Bridge 进程心跳为 10 到 60000 毫秒，0 关闭。权重调整只改变竞争时的相对份额。调参不会修改持久化配置。服务端对写入执行范围校验、会话绑定和结果核对。Guest 端核对启动标识及域代次。

在知弈仓库根目录运行以下命令。第二条会短暂调整当前组权重与 Bridge 心跳，随后恢复采样时的值，期间请勿并发调参。

```sh
python scripts/verify_rcore_lab.py
python scripts/verify_rcore_lab.py --tune
```

若启动器设置了端口偏移，追加 --port-offset N。测试按当前用户的本地网关路径执行，不直接占用串口。

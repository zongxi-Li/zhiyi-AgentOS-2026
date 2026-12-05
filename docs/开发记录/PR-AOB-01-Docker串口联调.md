# OScode 连接 Docker 中的 rCore

Windows 上的 OScode Python 服务连接 `127.0.0.1:4321`。Docker 将这个端口转发到容器里的 QEMU UART0，rCore 的 `oscode_bridge` 以 AOB RPC v1 接收工具调用。串口一次只服务一个客户端；运行验收时先关闭占用该串口的 OScode 会话。

## 本机运行

本机联调容器为 `zhiyi-aob-qemu`，使用现有 rCore 开发镜像，Guest 修复工作树在 WSL Ubuntu 的 `~/rcore-aob-fix`。原开发容器及工作树不需要迁移。容器端 QEMU 监听 `0.0.0.0:4321`，Docker 发布参数为 `-p 127.0.0.1:4321:4321`，所以串口只对宿主机开放。

容器启动而 QEMU 尚未运行时，从 PowerShell 执行一次：

```powershell
docker start zhiyi-aob-qemu
docker exec -d zhiyi-aob-qemu sh -lc 'make -C os run OSCODE=1 SERIAL_HOST=0.0.0.0 SERIAL_PORT=4321 > /tmp/aob-qemu.log 2>&1'
```

从知弈仓库根目录启动开发版 OScode。已运行的 Python 服务必须重新启动才能读取这些设置；停止或恢复桌面服务仍用现有启动器。

```powershell
$env:RCORE_KERNEL_BRIDGE_ENABLED = 'true'
$env:RCORE_KERNEL_BRIDGE_HOST = '127.0.0.1'
$env:RCORE_KERNEL_BRIDGE_PORT = '4321'
& .\ops\scripts\start-local-desktop.ps1
```

先让 OScode 查询 rCore 连接和能力，再让它用 `kernel_agent_create` 启动 Guest 文件系统里的 ELF，并通过 `kernel_agent_info` 与 `kernel_domain_info` 查询返回的 PID。默认审批模式下，创建会请求一次性审批。v1 能启动 Guest 内已有的 ELF 并查看内核对象；上传程序、下发任意脚本和读取任务 stdout 不在该协议中。

## 验收

Guest：在容器中对单独启动的 QEMU 运行 `python3 os/scripts/bridge-smoke.py --reboot`。测试包括拒绝错误帧、内核 errno、幂等缓存、缺失结果和重启后的身份变化。

Host：从专用 QEMU 的干净启动开始，因为 Agent 生命周期测试会保留一个运行中的 `infloop` 用例。让发布到 Windows 的 QEMU 保持运行，再从仓库根目录执行：

```powershell
$env:ZHIYI_AOB_QEMU_TEST = '1'
python -m pytest --rootdir=. -c apps/agentOS/pytest.ini apps/agent/tests/test_chat_rcore_qemu.py -q -s
```

已验证 OScode 工具执行入口及真实审批服务能跨 Docker 串口调用 Agent、Domain 和 Capability；真实 Guest 曾返回 `pid=3`、`domain_id=1`、`NOT_AUTHORIZED / errno=-13`。响应丢失对账仅在收到 Guest 的 `request.recorded` 事件后才重放原请求；没有凭据时保持未知且不发出新写入。此测试从工具执行入口开始，桌面聊天的自然语言选工具还需要可用模型。

本机验证基线：Host `9d33d4a3`，Guest `9b6d21ac`，另含双方修复工作树变更；Windows Python 3.14.5、Docker QEMU 7.0.0 与 Rust 1.100.1。Host 相关回归 80 项通过，干净启动后真实 QEMU 验收 2 项通过，Guest `bridge-smoke.py --reboot` 通过。反复使用同一 Guest 运行验收时曾遇到创建超时；干净启动后通过，尚未定位长时间连续创建的原因。修复后的 GitHub CI 和两条开发分支合并仍待完成。

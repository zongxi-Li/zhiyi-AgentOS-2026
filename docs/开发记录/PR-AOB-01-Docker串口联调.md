# OScode 连接 Docker 中的 rCore

Windows 上的 OScode Python 服务连接 `127.0.0.1:4321`。Docker 将这个端口转发到容器里的 QEMU UART0，rCore 的 `oscode_bridge` 以 AOB RPC v1 接收工具调用。串口一次只服务一个客户端；运行验收时先关闭占用该串口的 OScode 会话。

## 本机运行

本机统一使用 `zhiyi-rcore-dev` 开发、构建和运行 rCore。VS Code 可通过 **Dev Containers: Attach to Running Container** 连接该容器，再打开 `/home/lzx/rcore-aob-fix`。原工作树 `/home/lzx/rCore-Tutorial-v3` 和 Git 历史也保留在 WSL 中；工作树使用相同路径挂载，容器内可以正常执行 Git。容器端 QEMU 监听 `0.0.0.0:4321`，Docker 只在 Windows 回环地址发布 `127.0.0.1:4321`。

容器启动时会自动用已构建的内核与 Guest 文件系统启动 QEMU。从 PowerShell 可以启动容器、进入开发 shell：

```powershell
docker start zhiyi-rcore-dev
docker exec -it zhiyi-rcore-dev bash
```

修改 Guest 代码后，可在同一个容器内构建，再重启容器加载新镜像文件。运行中的 QEMU 正在使用 `fs.img`，构建前请等待当前 Guest 调用结束；构建会生成新的文件，重启时生效。

```powershell
docker exec zhiyi-rcore-dev make -C os build OSCODE=1
docker restart zhiyi-rcore-dev
```

从知弈仓库根目录启动开发版 OScode。已运行的 Python 服务必须重新启动才能读取这些设置；停止或恢复桌面服务仍用现有启动器。

```powershell
$env:RCORE_KERNEL_BRIDGE_ENABLED = 'true'
$env:RCORE_KERNEL_BRIDGE_HOST = '127.0.0.1'
$env:RCORE_KERNEL_BRIDGE_PORT = '4321'
& .\ops\scripts\start-local-desktop.ps1
```

如果桌面已经运行，或工作区弹层显示「服务待重启」，请在设置上述环境变量的同一个 PowerShell 窗口中运行 `& .\ops\scripts\start-local-desktop.ps1 -Recover`。直接再次打开桌面会复用正在运行的服务。

在 OScode 输入框上方打开工作区弹层，切换到 **rCore Guest**。显示已连接后，可以让 OScode 查询 Guest 能力，再用 `kernel_agent_create` 启动 Guest 文件系统里的 ELF，并通过 `kernel_agent_info` 与 `kernel_domain_info` 查询返回的 PID。默认审批模式下，创建会请求一次性审批。切回本机工作区即可继续使用原来信任的目录。切换从下一轮开始，Guest 对话使用独立的工具范围，本机待处理队列仍可切回本机查看。v1 能启动 Guest 内已有的 ELF 并查看内核对象；上传程序、下发任意脚本和读取任务 stdout 不在该协议中。

## 验收

Guest：从该容器的开发 shell 中在备用端口运行 `python3 os/scripts/bridge-smoke.py --port 4322 --reboot`。验收会另启 QEMU 和重新生成 Guest 文件系统，建议在独立构建目录执行。测试包括拒绝错误帧、内核 errno、幂等缓存、缺失结果和重启后的身份变化。

Host：从专用 QEMU 的干净启动开始，因为 Agent 生命周期测试会保留一个运行中的 `infloop` 用例。让发布到 Windows 的 QEMU 保持运行，再从仓库根目录执行：

```powershell
$env:ZHIYI_AOB_QEMU_TEST = '1'
python -m pytest --rootdir=. -c apps/agentOS/pytest.ini apps/agent/tests/test_chat_rcore_qemu.py -q -s
```

已验证 OScode 工具执行入口及真实审批服务能跨 Docker 串口调用 Agent、Domain 和 Capability；真实 Guest 曾返回 `pid=3`、`domain_id=1`、`NOT_AUTHORIZED / errno=-13`。响应丢失对账仅在收到 Guest 的 `request.recorded` 事件后才重放原请求；没有凭据时保持未知且不发出新写入。此测试从工具执行入口开始，桌面聊天的自然语言选工具还需要可用模型。

本机验证基线：Host `9d33d4a3`，Guest `9b6d21ac`，另含双方修复工作树变更；Windows Python 3.14.5、Docker QEMU 7.0.0 与 Rust 1.100.1。Host 相关回归 80 项通过，干净启动后真实 QEMU 验收 2 项通过，Guest `bridge-smoke.py --reboot` 通过。反复使用同一 Guest 运行验收时曾遇到创建超时；干净启动后通过，尚未定位长时间连续创建的原因。修复后的 GitHub CI 和两条开发分支合并仍待完成。

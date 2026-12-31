"""An approved demo gets a private, disposable QEMU disk and loopback serial port."""
import asyncio
import subprocess
from contextlib import asynccontextmanager
from uuid import uuid4

import anyio

from adapters.kernel import QemuSerialTcpClient, RCoreBackend
from adapters.kernel.protocols import KernelAdapterError
from app.config import settings


async def _docker(*args):
    process = await asyncio.create_subprocess_exec(
        "docker", *args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), 20)
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode:
        if args[0] == "rm" and b"No such container" in stderr:
            return ""
        raise RuntimeError("临时 Guest 操作失败，请检查 Docker 和本地巡检镜像")
    return stdout.decode().strip()


@asynccontextmanager
async def demo_guest(*, verify=False):
    name = "zhiyi-patrol-" + uuid4().hex
    backend = None
    try:
        await _docker("run", "--pull=never", "--rm", "-d", "--name", name,
                      "-p", "127.0.0.1::4321",
                      settings.RCORE_VERIFY_DEMO_IMAGE if verify else settings.RCORE_PATROL_DEMO_IMAGE)
        address = await _docker("port", name, "4321/tcp")
        port = int(address.removeprefix("127.0.0.1:"))
        backend = RCoreBackend(lambda: QemuSerialTcpClient("127.0.0.1", port, timeout_seconds=3),
                               timeout_seconds=3)
        for attempt in range(4):
            try:
                await backend.call("system.ping")
                break
            except KernelAdapterError:
                if attempt == 3:
                    raise
                await asyncio.sleep(.35)
        yield backend
    finally:
        with anyio.CancelScope(shield=True):
            try:
                if backend:
                    await backend.close()
            finally:
                await _docker("rm", "-f", name)

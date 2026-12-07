"""OScode composition for the optional local rCore Guest control plane."""
from __future__ import annotations

import re

from adapters.kernel import QemuSerialTcpClient, RCoreBackend, RCoreKernelToolProvider
from app.config import settings


def build_rcore_kernel_tool_provider() -> RCoreKernelToolProvider | None:
    """Build the provider without connecting; QEMU is contacted only on first tool use."""
    if not settings.RCORE_KERNEL_BRIDGE_ENABLED:
        return None
    host = str(settings.RCORE_KERNEL_BRIDGE_HOST or "").strip()
    port = int(settings.RCORE_KERNEL_BRIDGE_PORT)
    timeout = float(settings.RCORE_KERNEL_BRIDGE_TIMEOUT_SECONDS)
    if not host or not 1 <= port <= 65535 or timeout <= 0:
        raise ValueError("RCORE_KERNEL_BRIDGE_CONFIGURATION_INVALID")
    backend = RCoreBackend(
        lambda: QemuSerialTcpClient(host, port, timeout_seconds=timeout),
        timeout_seconds=timeout,
    )
    session_id = settings.RCORE_KERNEL_BRIDGE_SESSION_ID.strip()
    if session_id:
        if not re.fullmatch(r"[0-9a-f]{32}", session_id):
            raise ValueError("RCORE_KERNEL_BRIDGE_SESSION_ID_INVALID")
        backend.session_id = session_id
    return RCoreKernelToolProvider(backend)


__all__ = ["build_rcore_kernel_tool_provider"]

"""Async TCP client for QEMU's UART0 serial server."""
from __future__ import annotations

import asyncio

from adapters.kernel.protocols import KernelAdapterError
from adapters.kernel.rpc_v1 import MAX_FRAME_BYTES


class QemuSerialTcpClient:
    def __init__(self, host: str = "127.0.0.1", port: int = 4321, *, timeout_seconds: float = 5.0,
                 max_frame_bytes: int = MAX_FRAME_BYTES) -> None:
        self.host, self.port = host, port
        self.timeout_seconds = timeout_seconds
        self.max_frame_bytes = max_frame_bytes
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None

    async def connect(self) -> None:
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port, limit=self.max_frame_bytes + 1), self.timeout_seconds)
        except (OSError, TimeoutError, ValueError) as exc:
            raise KernelAdapterError("KERNEL_UNAVAILABLE", "QEMU serial endpoint is unavailable") from exc

    async def read_frame(self) -> bytes:
        if self._reader is None:
            raise KernelAdapterError("KERNEL_UNAVAILABLE", "serial client is not connected")
        try:
            frame = await asyncio.wait_for(self._reader.readline(), self.timeout_seconds)
        except (OSError, TimeoutError, ValueError) as exc:
            raise KernelAdapterError("KERNEL_UNAVAILABLE", "serial read failed") from exc
        if not frame:
            raise KernelAdapterError("KERNEL_DISCONNECTED", "QEMU serial connection closed")
        if len(frame) > self.max_frame_bytes:
            raise KernelAdapterError("AOB_FRAME_TOO_LARGE", "serial frame exceeds the configured limit")
        return frame

    async def write_frame(self, frame: bytes) -> None:
        if self._writer is None:
            raise KernelAdapterError("KERNEL_UNAVAILABLE", "serial client is not connected")
        try:
            self._writer.write(frame)
            await asyncio.wait_for(self._writer.drain(), self.timeout_seconds)
        except (OSError, TimeoutError) as exc:
            raise KernelAdapterError("KERNEL_DISCONNECTED", "serial write failed", outcome_unknown=True) from exc

    async def close(self) -> None:
        writer, self._writer = self._writer, None
        self._reader = None
        if writer is not None:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass


__all__ = ["QemuSerialTcpClient"]

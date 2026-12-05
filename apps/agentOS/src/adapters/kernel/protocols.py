"""Transport and backend contracts for the rCore control plane."""
from __future__ import annotations

from typing import Any, Protocol


class KernelAdapterError(RuntimeError):
    def __init__(self, code: str, message: str, *, outcome_unknown: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.outcome_unknown = outcome_unknown


class SerialTransport(Protocol):
    async def connect(self) -> None: ...
    async def read_frame(self) -> bytes: ...
    async def write_frame(self, frame: bytes) -> None: ...
    async def close(self) -> None: ...


class KernelBackend(Protocol):
    @property
    def boot_id(self) -> str | None: ...
    async def call(self, method: str, params: dict[str, Any] | None = None, *,
                   timeout_seconds: float | None = None, side_effect: bool = False,
                   tool_name: str | None = None) -> Any: ...
    async def reconcile(self, request_id: str) -> dict[str, Any]: ...


__all__ = ["KernelAdapterError", "KernelBackend", "SerialTransport"]

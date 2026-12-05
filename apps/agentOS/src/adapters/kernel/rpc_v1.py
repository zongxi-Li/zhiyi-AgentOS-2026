"""AOB v1 JSON-lines framing and validation."""
from __future__ import annotations

import json
from typing import Any

from adapters.kernel.protocols import KernelAdapterError

PREFIX = b"@@AOB/1 "
MAX_FRAME_BYTES = 4096


class RpcV1Codec:
    def __init__(self, max_frame_bytes: int = MAX_FRAME_BYTES) -> None:
        if max_frame_bytes < len(PREFIX) + 2:
            raise ValueError("max frame size is too small")
        self.max_frame_bytes = max_frame_bytes
        self._buffer = bytearray()

    def encode(self, message: dict[str, Any]) -> bytes:
        try:
            body = json.dumps(message, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise KernelAdapterError("AOB_INVALID_MESSAGE", "AOB message is not JSON serializable") from exc
        frame = PREFIX + body + b"\n"
        if len(frame) > self.max_frame_bytes:
            raise KernelAdapterError("AOB_FRAME_TOO_LARGE", "AOB frame exceeds the configured limit")
        return frame

    def feed(self, data: bytes) -> list[dict[str, Any]]:
        self._buffer.extend(data)
        frames: list[dict[str, Any]] = []
        while True:
            newline = self._buffer.find(b"\n")
            if newline < 0:
                if len(self._buffer) > self.max_frame_bytes:
                    self._buffer.clear()
                    raise KernelAdapterError("AOB_FRAME_TOO_LARGE", "incomplete AOB frame exceeds limit")
                break
            raw = bytes(self._buffer[:newline + 1])
            del self._buffer[:newline + 1]
            if len(raw) > self.max_frame_bytes:
                raise KernelAdapterError("AOB_FRAME_TOO_LARGE", "AOB frame exceeds the configured limit")
            if not raw.startswith(PREFIX):
                continue  # Ignore QEMU boot log lines.
            try:
                value = json.loads(raw[len(PREFIX):-1].decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise KernelAdapterError("AOB_INVALID_FRAME", "AOB frame is not valid UTF-8 JSON") from exc
            if not isinstance(value, dict):
                raise KernelAdapterError("AOB_INVALID_FRAME", "AOB payload must be a JSON object")
            frames.append(value)
        return frames

    def finish(self) -> None:
        if self._buffer:
            self._buffer.clear()
            raise KernelAdapterError("AOB_INCOMPLETE_FRAME", "serial stream ended in a partial frame")


__all__ = ["MAX_FRAME_BYTES", "PREFIX", "RpcV1Codec"]

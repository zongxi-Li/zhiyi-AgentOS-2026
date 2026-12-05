"""In-memory AOB v1 Guest used for offline adapter tests."""
from __future__ import annotations

import asyncio
import json
from typing import Any, Callable

from adapters.kernel.protocols import KernelAdapterError
from adapters.kernel.rpc_v1 import PREFIX


class MockGuest:
    def __init__(self, *, boot_id: str = "mock-boot-1", protocol: str = "1", abi: str = "1",
                 features: tuple[str, ...] = ("system.ping", "system.capabilities", "agent.create",
                                               "agent.info", "domain.info", "domain.release", "capability.call"),
                 handlers: dict[str, Callable[[dict[str, Any]], Any]] | None = None) -> None:
        self.boot_id, self.protocol, self.abi = boot_id, protocol, abi
        self.features = features
        self.handlers = handlers or {}
        self.requests: list[dict[str, Any]] = []
        self.effects: dict[str, Any] = {}
        self._responses: asyncio.Queue[bytes] = asyncio.Queue()
        self.connected = False
        self.drop_next_response = False

    def transport(self) -> "MockGuestTransport":
        return MockGuestTransport(self)

    async def handle(self, request: dict[str, Any]) -> dict[str, Any] | None:
        self.requests.append(request)
        method, params = request.get("method"), request.get("params", {})
        if method == "system.hello":
            result: Any = {"protocol": self.protocol, "abi": self.abi, "boot_id": self.boot_id,
                           "features": list(self.features)}
        elif method == "system.reconcile":
            result = self.effects.get(params.get("request_id"), {"status": "not_found"})
        elif method == "system.ping":
            result = {"alive": True}
        elif method == "system.capabilities":
            result = {"methods": list(self.features)}
        else:
            handler = self.handlers.get(str(method))
            result = handler(params) if handler else {"accepted": True, **params}
            if method in {"agent.create", "domain.release", "capability.call"}:
                request_id = params.get("request_id")
                if request_id:
                    self.effects[request_id] = {"status": "completed", "result": result}
        if self.drop_next_response and method != "system.hello":
            self.drop_next_response = False
            return None
        return {"id": request.get("id"), "result": result}


class MockGuestTransport:
    def __init__(self, guest: MockGuest) -> None:
        self.guest = guest
        self.closed = False

    async def connect(self) -> None:
        self.closed = False
        self.guest.connected = True

    async def write_frame(self, frame: bytes) -> None:
        if self.closed:
            raise KernelAdapterError("KERNEL_DISCONNECTED", "mock connection closed")
        try:
            request = json.loads(frame[len(PREFIX):-1].decode("utf-8"))
        except Exception as exc:
            raise KernelAdapterError("AOB_INVALID_FRAME", "mock received invalid frame") from exc
        response = await self.guest.handle(request)
        if response is not None:
            await self.guest._responses.put(PREFIX + json.dumps(response, separators=(",", ":")).encode() + b"\n")

    async def read_frame(self) -> bytes:
        if self.closed:
            raise KernelAdapterError("KERNEL_DISCONNECTED", "mock connection closed")
        return await self.guest._responses.get()

    async def close(self) -> None:
        self.closed = True
        self.guest.connected = False


__all__ = ["MockGuest", "MockGuestTransport"]

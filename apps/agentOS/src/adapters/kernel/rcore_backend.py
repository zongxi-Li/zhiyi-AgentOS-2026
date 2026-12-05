"""Session, hello negotiation, request correlation and outcome reconciliation."""
from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from typing import Any

from adapters.kernel.protocols import KernelAdapterError, SerialTransport
from adapters.kernel.rpc_v1 import RpcV1Codec


class RCoreBackend:
    def __init__(self, transport_factory: Callable[[], SerialTransport], *,
                 protocol_version: str = "1", abi_version: str | None = None,
                 timeout_seconds: float = 5.0, codec: RpcV1Codec | None = None) -> None:
        self._factory = transport_factory
        self.protocol_version, self.abi_version = protocol_version, abi_version
        self.timeout_seconds = timeout_seconds
        self.codec = codec or RpcV1Codec()
        self._transport: SerialTransport | None = None
        self._lock = asyncio.Lock()
        self.session_id: str | None = None
        self._boot_id: str | None = None
        self.features: tuple[str, ...] = ()
        self.pending: dict[str, dict[str, Any]] = {}
        self.completed: dict[str, dict[str, Any]] = {}
        self.audit_events: list[dict[str, Any]] = []
        self.last_boot_changed = False
        self._active_request_id: str | None = None

    @property
    def boot_id(self) -> str | None:
        return self._boot_id

    async def _connect(self) -> None:
        transport = self._factory()
        try:
            await transport.connect()
            self._transport = transport
            self.session_id = str(uuid.uuid4())
            hello = await self._exchange("system.hello", {
                "protocol": self.protocol_version,
                **({"abi": self.abi_version} if self.abi_version else {}),
                "session_id": self.session_id,
            }, timeout_seconds=self.timeout_seconds)
            if not isinstance(hello, dict):
                raise KernelAdapterError("AOB_HELLO_INVALID", "Guest hello response is invalid")
            if str(hello.get("protocol", "")) != self.protocol_version:
                raise KernelAdapterError("AOB_PROTOCOL_MISMATCH", "Guest protocol version is incompatible")
            guest_abi = hello.get("abi")
            if not isinstance(guest_abi, str) or not guest_abi:
                raise KernelAdapterError("AOB_HELLO_INVALID", "Guest hello omitted ABI version")
            if self.abi_version and guest_abi != self.abi_version:
                raise KernelAdapterError("AOB_ABI_MISMATCH", "Guest ABI version is incompatible")
            new_boot = hello.get("boot_id")
            if not isinstance(new_boot, str) or not new_boot:
                raise KernelAdapterError("AOB_HELLO_INVALID", "Guest hello omitted boot_id")
            self.last_boot_changed = self._boot_id is not None and self._boot_id != new_boot
            if self.last_boot_changed:
                active = self.pending.get(self._active_request_id) if self._active_request_id else None
                self.pending.clear()
                if active is not None:
                    self.pending[self._active_request_id] = active
                self.completed.clear()
            self._boot_id = new_boot
            features = hello.get("features", [])
            if not isinstance(features, list) or any(not isinstance(x, str) for x in features):
                raise KernelAdapterError("AOB_HELLO_INVALID", "Guest feature manifest is invalid")
            self.features = tuple(features)
        except BaseException:
            await transport.close()
            self._transport = None
            raise

    async def _exchange(self, method: str, params: dict[str, Any], *, timeout_seconds: float,
                        request_id: str | None = None) -> Any:
        assert self._transport is not None
        request_id = request_id or str(uuid.uuid4())
        await self._transport.write_frame(self.codec.encode({"id": request_id, "method": method, "params": params}))
        deadline = asyncio.get_running_loop().time() + timeout_seconds
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise TimeoutError
            raw = await asyncio.wait_for(self._transport.read_frame(), remaining)
            messages = self.codec.feed(raw)
            for message in messages:
                if message.get("id") != request_id:
                    continue
                if "error" in message:
                    error = message["error"]
                    if isinstance(error, dict):
                        code = str(error.get("code", "KERNEL_RPC_ERROR"))
                        errno = error.get("errno")
                        exc = KernelAdapterError(code, "Guest RPC returned an error")
                        if errno is not None:
                            exc.errno = errno
                        raise exc
                    raise KernelAdapterError("KERNEL_RPC_ERROR", "Guest RPC returned an error")
                if "result" not in message:
                    raise KernelAdapterError("AOB_INVALID_RESPONSE", "Guest response omitted result")
                return message["result"]

    async def call(self, method: str, params: dict[str, Any] | None = None, *,
                   timeout_seconds: float | None = None, side_effect: bool = False,
                   tool_name: str | None = None) -> Any:
        timeout = timeout_seconds or self.timeout_seconds
        if timeout <= 0:
            raise KernelAdapterError("TOOL_TIMEOUT", "timeout must be positive")
        async with self._lock:
            if method not in {"system.hello", "system.reconcile"} and self.features and method not in self.features:
                raise KernelAdapterError("KERNEL_METHOD_UNSUPPORTED", "Guest does not advertise this method")
            if self._transport is None:
                await self._connect()
            request_id = str(uuid.uuid4())
            self._active_request_id = request_id
            started_at = asyncio.get_running_loop().time()
            request = {"id": request_id, "method": method}
            self.pending[request_id] = {"request": request, "method": method, "status": "pending",
                                        "session_id": self.session_id, "boot_id": self.boot_id}
            try:
                # _connect owns hello; give actual call its own stable ID.
                request["session_id"] = self.session_id
                payload = {**(params or {}), "session_id": self.session_id}
                payload.setdefault("request_id", request_id)
                result = await self._exchange(method, payload, timeout_seconds=timeout,
                                              request_id=request_id)
                record = self.pending.pop(request_id)
                duration_ms = round((asyncio.get_running_loop().time() - started_at) * 1000, 3)
                record.update(status="completed", result=result, boot_id=self.boot_id,
                              duration_ms=duration_ms, result_code="OK")
                self.completed[request_id] = record
                self.audit_events.append({"tool": tool_name, "method": method, "request_id": request_id,
                                          "session_id": self.session_id, "boot_id": self.boot_id,
                                          "duration_ms": duration_ms, "result_code": "OK"})
                self._active_request_id = None
                return {"request_id": request_id, "session_id": self.session_id,
                        "boot_id": self.boot_id, "result": result}
            except TimeoutError as exc:
                self.pending[request_id]["status"] = "unknown" if side_effect else "timed_out"
                result_code = "OUTCOME_UNKNOWN" if side_effect else "KERNEL_TIMEOUT"
                duration_ms = round((asyncio.get_running_loop().time() - started_at) * 1000, 3)
                self.pending[request_id].update(result_code=result_code, duration_ms=duration_ms)
                self.audit_events.append({"tool": tool_name, "method": method, "request_id": request_id,
                                          "session_id": self.session_id, "boot_id": self.boot_id,
                                          "duration_ms": duration_ms, "result_code": result_code})
                self._active_request_id = None
                if self._transport is not None:
                    await self._transport.close()
                    self._transport = None
                if side_effect:
                    raise KernelAdapterError("OUTCOME_UNKNOWN", "Guest execution timed out; reconcile before retry",
                                             outcome_unknown=True) from exc
                raise KernelAdapterError("KERNEL_TIMEOUT", "Guest request timed out") from exc
            except (KernelAdapterError, asyncio.TimeoutError) as exc:
                self._active_request_id = None
                if getattr(exc, "code", None) in {"KERNEL_DISCONNECTED", "KERNEL_UNAVAILABLE"} and side_effect:
                    self.pending[request_id]["status"] = "unknown"
                    result_code = "OUTCOME_UNKNOWN"
                else:
                    result_code = getattr(exc, "code", "KERNEL_RPC_ERROR")
                    self.pending[request_id]["status"] = "failed"
                duration_ms = round((asyncio.get_running_loop().time() - started_at) * 1000, 3)
                self.pending[request_id].update(result_code=result_code, duration_ms=duration_ms)
                self.audit_events.append({"tool": tool_name, "method": method, "request_id": request_id,
                                          "session_id": self.session_id, "boot_id": self.boot_id,
                                          "duration_ms": duration_ms, "result_code": result_code})
                if result_code == "OUTCOME_UNKNOWN":
                    raise KernelAdapterError("OUTCOME_UNKNOWN", "Guest connection lost; reconcile before retry",
                                             outcome_unknown=True) from exc
                record = self.pending.get(request_id)
                if record is not None and record.get("status") == "pending":
                    record["status"] = "failed"
                    self.completed[request_id] = self.pending.pop(request_id)
                if self._transport is not None:
                    await self._transport.close()
                    self._transport = None
                raise

    async def reconcile(self, request_id: str) -> dict[str, Any]:
        record = self.pending.get(request_id) or self.completed.get(request_id)
        if record is None:
            return {"request_id": request_id, "status": "not_found", "boot_id": self.boot_id}
        if record.get("boot_id") != self.boot_id:
            return {"request_id": request_id, "status": "invalidated", "boot_id": self.boot_id}
        if record.get("status") != "unknown":
            return {"request_id": request_id, "status": record.get("status"), "boot_id": self.boot_id,
                    **({"result": record["result"]} if "result" in record else {})}
        answer = await self.call("system.reconcile", {"request_id": request_id}, side_effect=False)
        status = answer["result"] if isinstance(answer.get("result"), dict) else {"status": "unknown"}
        if status.get("status") == "completed":
            record.update(status="completed", result=status.get("result"))
            self.pending.pop(request_id, None)
            self.completed[request_id] = record
        return {"request_id": request_id, **status, "boot_id": self.boot_id}

    async def close(self) -> None:
        if self._transport is not None:
            await self._transport.close()
            self._transport = None


__all__ = ["RCoreBackend"]

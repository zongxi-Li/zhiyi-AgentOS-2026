"""AOB RPC v1 client: session negotiation, request correlation and safe reconciliation."""
from __future__ import annotations

import asyncio
import uuid
from collections import deque
from collections.abc import Callable
from copy import deepcopy
from typing import Any

from adapters.kernel.protocols import KernelAdapterError, SerialTransport
from adapters.kernel.rpc_v1 import RpcV1Codec


_PROTOCOL_ID = "aob.rpc.v1"
_DEFAULT_ABI = {"agent": 1, "domain": 1, "capability": 1}
_TRANSPORT_FAILURES = {
    "KERNEL_UNAVAILABLE", "KERNEL_DISCONNECTED", "AOB_INCOMPLETE_FRAME",
}


class RCoreBackend:
    def __init__(
        self,
        transport_factory: Callable[[], SerialTransport],
        *,
        abi_versions: dict[str, int] | None = None,
        timeout_seconds: float = 5.0,
        codec: RpcV1Codec | None = None,
        history_limit: int = 256,
    ) -> None:
        if timeout_seconds <= 0 or history_limit < 1:
            raise ValueError("invalid backend limits")
        self._factory = transport_factory
        self.abi_versions = dict(abi_versions or _DEFAULT_ABI)
        self.timeout_seconds = timeout_seconds
        self.codec = codec or RpcV1Codec()
        self._transport: SerialTransport | None = None
        self._lock = asyncio.Lock()
        self.session_id: str | None = None
        self._boot_id: str | None = None
        self._bridge_pid: int | None = None
        self.features: tuple[str, ...] = ()
        self.pending: dict[str, dict[str, Any]] = {}
        self.completed: dict[str, dict[str, Any]] = {}
        self.audit_events: deque[dict[str, Any]] = deque(maxlen=history_limit)
        self.events: deque[dict[str, Any]] = deque(maxlen=history_limit)
        self._last_event_seq = 0
        self.last_boot_changed = False
        self.last_bridge_changed = False
        self._history_limit = history_limit

    @property
    def boot_id(self) -> str | None:
        return self._boot_id

    @property
    def connected(self) -> bool:
        return self._transport is not None

    def _request_id(self) -> str:
        session = self.session_id or uuid.uuid4().hex
        return f"{session}:{uuid.uuid4().hex[:24]}"

    async def _connect(self) -> None:
        if self._transport is not None:
            return
        transport = self._factory()
        try:
            await transport.connect()
            self._transport = transport
            if self.session_id is None:
                self.session_id = uuid.uuid4().hex
            hello_id = f"{self.session_id}:hello"
            hello = await self._exchange(
                {
                    "v": 1,
                    "kind": "request",
                    "id": hello_id,
                    "session_id": self.session_id,
                    "method": "system.hello",
                    "params": {},
                },
                timeout_seconds=self.timeout_seconds,
            )
            if not isinstance(hello, dict):
                raise KernelAdapterError("AOB_HELLO_INVALID", "Guest hello response is invalid")
            if hello.get("protocol") != _PROTOCOL_ID:
                raise KernelAdapterError("AOB_PROTOCOL_MISMATCH", "Guest protocol version is incompatible")
            abi = hello.get("abi")
            if not isinstance(abi, dict):
                raise KernelAdapterError("AOB_HELLO_INVALID", "Guest hello omitted ABI versions")
            for name, expected in self.abi_versions.items():
                actual = abi.get(name)
                if isinstance(actual, bool) or actual != expected:
                    raise KernelAdapterError("AOB_ABI_MISMATCH", f"Guest {name} ABI version is incompatible")
            new_boot = hello.get("boot_id")
            if not isinstance(new_boot, str) or not new_boot:
                raise KernelAdapterError("AOB_HELLO_INVALID", "Guest hello omitted boot_id")
            bridge_pid = hello.get("bridge_pid")
            if isinstance(bridge_pid, bool) or not isinstance(bridge_pid, int) or bridge_pid <= 0:
                raise KernelAdapterError("AOB_HELLO_INVALID", "Guest hello omitted bridge process identity")
            self.last_boot_changed = self._boot_id is not None and self._boot_id != new_boot
            self.last_bridge_changed = (
                self._bridge_pid is not None and self._bridge_pid != bridge_pid
            )
            if self.last_boot_changed or self.last_bridge_changed:
                invalidation = "GUEST_REBOOTED" if self.last_boot_changed else "BRIDGE_RESTARTED"
                for request_id, record in list(self.pending.items()):
                    record.update(status="invalidated", result_code=invalidation)
                    self.completed[request_id] = record
                self.pending.clear()
            self._boot_id = new_boot
            self._bridge_pid = bridge_pid
            features = hello.get("features")
            if not isinstance(features, list) or any(not isinstance(item, str) for item in features):
                raise KernelAdapterError("AOB_HELLO_INVALID", "Guest feature manifest is invalid")
            self.features = tuple(features)
            self._last_event_seq = 0
        except (TimeoutError, asyncio.TimeoutError) as exc:
            await transport.close()
            self._transport = None
            raise KernelAdapterError(
                "KERNEL_TIMEOUT", "rCore Guest did not complete the AOB hello handshake", retryable=True
            ) from exc
        except BaseException:
            await transport.close()
            self._transport = None
            raise

    def _accept_event(self, message: dict[str, Any]) -> None:
        if message.get("session_id") != self.session_id:
            return
        seq = message["seq"]
        if seq <= self._last_event_seq:
            return
        self._last_event_seq = seq
        self.events.append(message)

    async def _exchange(self, envelope: dict[str, Any], *, timeout_seconds: float) -> Any:
        if self._transport is None:
            raise KernelAdapterError("KERNEL_UNAVAILABLE", "QEMU serial transport is not connected")
        frame = self.codec.encode(envelope)
        await self._transport.write_frame(frame)
        request_id = envelope["id"]
        deadline = asyncio.get_running_loop().time() + timeout_seconds
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise TimeoutError
            raw = await asyncio.wait_for(self._transport.read_frame(), remaining)
            try:
                decoded = self.codec.feed(raw)
            except KernelAdapterError as exc:
                raise KernelAdapterError(
                    exc.code,
                    "Guest returned an invalid AOB frame; operation outcome may be unknown",
                    outcome_unknown=True,
                    request_id=request_id,
                ) from exc
            for message in decoded:
                if message["kind"] == "event":
                    self._accept_event(message)
                    continue
                if message["id"] != request_id:
                    continue
                if message["ok"]:
                    return message["result"]
                error = message["error"]
                raise KernelAdapterError(
                    error["code"],
                    "Guest RPC returned an error",
                    retryable=error["retryable"],
                    errno=error["errno"],
                    request_id=request_id,
                    outcome_unknown=error["code"] == "OUTCOME_UNKNOWN",
                )

    def _remember_completed(self, request_id: str, record: dict[str, Any]) -> None:
        self.pending.pop(request_id, None)
        self.completed[request_id] = record
        while len(self.completed) > self._history_limit:
            self.completed.pop(next(iter(self.completed)))

    async def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout_seconds: float | None = None,
        side_effect: bool = False,
        tool_name: str | None = None,
        idempotency_key: str | None = None,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        timeout = self.timeout_seconds if timeout_seconds is None else timeout_seconds
        if timeout <= 0:
            raise KernelAdapterError("TOOL_TIMEOUT", "timeout must be positive")
        async with self._lock:
            if self._transport is None:
                await self._connect()
            if method not in {"system.hello", "system.capabilities"} and method not in self.features:
                raise KernelAdapterError("KERNEL_METHOD_UNSUPPORTED", "Guest does not advertise this method")
            assert self.session_id is not None
            request_id = request_id or self._request_id()
            if not isinstance(request_id, str) or not request_id or len(request_id) > 96:
                raise KernelAdapterError("AOB_INVALID_REQUEST_ID", "request id is invalid")
            if side_effect and not idempotency_key:
                idempotency_key = uuid.uuid4().hex
            envelope: dict[str, Any] = {
                "v": 1,
                "kind": "request",
                "id": request_id,
                "session_id": self.session_id,
                "method": method,
                "params": dict(params or {}),
            }
            if idempotency_key is not None:
                envelope["idempotency_key"] = idempotency_key
            record = {
                "envelope": deepcopy(envelope),
                "method": method,
                "tool": tool_name,
                "status": "pending",
                "session_id": self.session_id,
                "boot_id": self.boot_id,
                "bridge_pid": self._bridge_pid,
                "idempotency_key": idempotency_key,
            }
            self.pending[request_id] = record
            started = asyncio.get_running_loop().time()
            try:
                result = await self._exchange(envelope, timeout_seconds=timeout)
                duration_ms = round((asyncio.get_running_loop().time() - started) * 1000, 3)
                record.update(status="completed", result=result, duration_ms=duration_ms, result_code="OK")
                self._remember_completed(request_id, record)
                self.audit_events.append({
                    "tool": tool_name, "method": method, "request_id": request_id,
                    "session_id": self.session_id, "boot_id": self.boot_id,
                    "duration_ms": duration_ms, "result_code": "OK",
                })
                return {
                    "request_id": request_id,
                    "session_id": self.session_id,
                    "boot_id": self.boot_id,
                    "bridge_pid": self._bridge_pid,
                    "result": result,
                }
            except asyncio.CancelledError:
                record.update(
                    status="unknown" if side_effect else "cancelled",
                    result_code="OUTCOME_UNKNOWN" if side_effect else "CANCELLED",
                )
                if side_effect:
                    if self._transport is not None:
                        await self._transport.close()
                        self._transport = None
                else:
                    self._remember_completed(request_id, record)
                raise
            except (TimeoutError, asyncio.TimeoutError) as exc:
                duration_ms = round((asyncio.get_running_loop().time() - started) * 1000, 3)
                unknown = bool(side_effect)
                record.update(
                    status="unknown" if unknown else "timed_out",
                    result_code="OUTCOME_UNKNOWN" if unknown else "KERNEL_TIMEOUT",
                    duration_ms=duration_ms,
                )
                self.audit_events.append({
                    "tool": tool_name, "method": method, "request_id": request_id,
                    "session_id": self.session_id, "boot_id": self.boot_id,
                    "duration_ms": duration_ms, "result_code": record["result_code"],
                })
                if self._transport is not None:
                    await self._transport.close()
                    self._transport = None
                if unknown:
                    raise KernelAdapterError(
                        "OUTCOME_UNKNOWN", "Guest execution timed out; reconcile before retry",
                        outcome_unknown=True, request_id=request_id,
                    ) from exc
                self._remember_completed(request_id, record)
                raise KernelAdapterError("KERNEL_TIMEOUT", "Guest request timed out", retryable=True) from exc
            except KernelAdapterError as exc:
                duration_ms = round((asyncio.get_running_loop().time() - started) * 1000, 3)
                unknown = bool(side_effect and (exc.outcome_unknown or exc.code in _TRANSPORT_FAILURES))
                record.update(
                    status="unknown" if unknown else "failed",
                    result_code="OUTCOME_UNKNOWN" if unknown else exc.code,
                    duration_ms=duration_ms,
                )
                self.audit_events.append({
                    "tool": tool_name, "method": method, "request_id": request_id,
                    "session_id": self.session_id, "boot_id": self.boot_id,
                    "duration_ms": duration_ms, "result_code": record["result_code"],
                })
                if self._transport is not None and exc.code in _TRANSPORT_FAILURES:
                    await self._transport.close()
                    self._transport = None
                if unknown:
                    raise KernelAdapterError(
                        "OUTCOME_UNKNOWN", "Guest connection was lost; reconcile before retry",
                        outcome_unknown=True, request_id=request_id,
                    ) from exc
                self._remember_completed(request_id, record)
                raise

    async def reconcile(self, request_id: str) -> dict[str, Any]:
        """Reconcile by replaying the exact idempotent envelope, never by issuing a new operation."""
        async with self._lock:
            record = self.pending.get(request_id) or self.completed.get(request_id)
            if record is None:
                return {"request_id": request_id, "status": "not_found", "boot_id": self.boot_id, "bridge_pid": self._bridge_pid}
            if record.get("boot_id") != self.boot_id or record.get("bridge_pid") != self._bridge_pid:
                return {"request_id": request_id, "status": "invalidated", "boot_id": self.boot_id, "bridge_pid": self._bridge_pid}
            if record.get("status") != "unknown":
                return {
                    "request_id": request_id,
                    "status": record.get("status"),
                    "boot_id": self.boot_id,
                    "bridge_pid": self._bridge_pid,
                    **({"result": record["result"]} if "result" in record else {}),
                }
            if self._transport is None:
                await self._connect()
            if record.get("boot_id") != self.boot_id or record.get("bridge_pid") != self._bridge_pid:
                record.update(status="invalidated", result_code="GUEST_OR_BRIDGE_RESTARTED")
                self._remember_completed(request_id, record)
                return {"request_id": request_id, "status": "invalidated", "boot_id": self.boot_id, "bridge_pid": self._bridge_pid}
            try:
                result = await self._exchange(
                    deepcopy(record["envelope"]), timeout_seconds=self.timeout_seconds
                )
            except KernelAdapterError as exc:
                if exc.code == "OUTCOME_UNKNOWN":
                    return {"request_id": request_id, "status": "unknown", "boot_id": self.boot_id, "bridge_pid": self._bridge_pid}
                raise
            record.update(status="completed", result=result, result_code="OK")
            self._remember_completed(request_id, record)
            return {"request_id": request_id, "status": "completed", "result": result, "boot_id": self.boot_id, "bridge_pid": self._bridge_pid}

    async def close(self) -> None:
        if self._transport is not None:
            await self._transport.close()
            self._transport = None


__all__ = ["RCoreBackend"]

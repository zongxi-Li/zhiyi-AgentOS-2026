"""Protocol-conformant in-memory AOB v1 Guest for Host adapter tests."""
from __future__ import annotations

import asyncio
import json
from copy import deepcopy
from typing import Any, Callable

from adapters.kernel.protocols import KernelAdapterError
from adapters.kernel.rpc_v1 import PREFIX, RpcV1Codec, validate_message


class MockGuest:
    def __init__(
        self,
        *,
        boot_id: str = "mock-boot-1",
        bridge_pid: int = 7,
        abi: dict[str, int] | None = None,
        features: tuple[str, ...] = (
            "system.ping", "system.capabilities", "agent.create",
            "agent.info", "domain.info", "domain.release", "capability.call",
        ),
        handlers: dict[str, Callable[[dict[str, Any]], Any]] | None = None,
    ) -> None:
        self.boot_id = boot_id
        self.bridge_pid = bridge_pid
        self.abi = dict(abi or {"agent": 1, "domain": 1, "capability": 1})
        self.features = features
        self.handlers = handlers or {}
        self.requests: list[dict[str, Any]] = []
        self.effects: dict[str, Any] = {}
        self._responses: asyncio.Queue[bytes] = asyncio.Queue()
        self._codec = RpcV1Codec()
        self._session_id: str | None = None
        self._by_id: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}
        self._by_key: dict[str, tuple[str, str, dict[str, Any]]] = {}
        self.connected = False
        self.drop_next_response = False
        self.drop_next_request = False
        self._seq = 0

    def transport(self) -> "MockGuestTransport":
        return MockGuestTransport(self)

    def reboot(self, boot_id: str, *, bridge_pid: int | None = None) -> None:
        self.boot_id = boot_id
        self.bridge_pid = bridge_pid or (self.bridge_pid + 1)
        self._session_id = None
        self._by_id.clear()
        self._by_key.clear()
        self.effects.clear()

    def restart_bridge(self, *, bridge_pid: int | None = None) -> None:
        self.bridge_pid = bridge_pid or (self.bridge_pid + 1)
        self._session_id = None
        self._by_id.clear()
        self._by_key.clear()

    @staticmethod
    def _signature(request: dict[str, Any]) -> str:
        return json.dumps(
            {key: request[key] for key in ("method", "params")},
            sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        )

    @staticmethod
    def _is_mutation(request: dict[str, Any]) -> bool:
        method = request.get("method")
        if method in {"agent.create", "domain.release"}:
            return True
        if method == "capability.call":
            operation = (request.get("params") or {}).get("operation")
            return operation in {0, 2, 3, 4, 8}
        return False

    def _response(self, request: dict[str, Any], *, result: Any = None,
                  error: dict[str, Any] | None = None) -> dict[str, Any]:
        message = {
            "v": 1, "kind": "response", "id": request["id"],
            "ok": error is None,
        }
        if error is None:
            message["result"] = result if isinstance(result, dict) else {"value": result}
        else:
            message["error"] = error
        return message

    async def handle(self, request: dict[str, Any]) -> dict[str, Any] | None:
        validate_message(request)
        self.requests.append(deepcopy(request))
        method = request["method"]
        params = request["params"]
        session_id = request["session_id"]
        request_id = request["id"]
        signature = self._signature(request)
        id_key = (session_id, request_id)
        idempotency_key = request.get("idempotency_key")

        if method == "system.hello":
            if params:
                return self._response(request, error={
                    "code": "INVALID_PARAMS", "message": "hello params must be empty",
                    "retryable": False, "errno": None,
                })
            self._session_id = session_id
            result = {
                "protocol": "aob.rpc.v1",
                "guest_os": "zhiyi-rCore",
                "boot_id": self.boot_id,
                "bridge_pid": self.bridge_pid,
                "bridge_version": "0.1.0",
                "abi": dict(self.abi),
                "features": list(self.features),
            }
            response = self._response(request, result=result)
            self._by_id[id_key] = (signature, response)
            return response

        if self._session_id != session_id:
            return self._response(request, error={
                "code": "INVALID_REQUEST", "message": "system.hello is required for this session",
                "retryable": False, "errno": None,
            })
        if method not in self.features:
            return self._response(request, error={
                "code": "METHOD_NOT_FOUND", "message": "Unknown RPC method",
                "retryable": False, "errno": None,
            })

        cached = self._by_id.get(id_key)
        if cached is not None:
            if cached[0] != signature:
                return self._response(request, error={
                    "code": "DUPLICATE_ID_CONFLICT", "message": "request id reused with different content",
                    "retryable": False, "errno": None,
                })
            response = deepcopy(cached[1])
            response["id"] = request_id
            return None if self._drop_response() else response

        mutation = self._is_mutation(request)
        if mutation and not idempotency_key:
            return self._response(request, error={
                "code": "INVALID_PARAMS", "message": "mutation requires idempotency_key",
                "retryable": False, "errno": None,
            })
        if mutation and idempotency_key in self._by_key:
            old_session, old_signature, old_response = self._by_key[idempotency_key]
            if old_session != session_id or old_signature != signature:
                return self._response(request, error={
                    "code": "DUPLICATE_ID_CONFLICT", "message": "idempotency key reused with different content",
                    "retryable": False, "errno": None,
                })
            response = deepcopy(old_response)
            response["id"] = request_id
            self._by_id[id_key] = (signature, response)
            return None if self._drop_response() else response

        if method == "system.ping":
            result = {"pong": True, "uptime_ms": 1}
        elif method == "system.capabilities":
            result = {"abi": dict(self.abi), "features": list(self.features)}
        else:
            handler = self.handlers.get(method)
            if handler is not None:
                result = handler(params)
            elif method == "agent.create":
                result = {"pid": 42}
            elif method == "agent.info":
                result = {"pid": params["pid"], "agent_type": 0, "loop_state": 0}
            elif method == "domain.info":
                result = {"domain_id": params.get("domain_id", 1), "owner_pid": 1}
            elif method == "domain.release":
                result = {"released": True}
            elif method == "capability.call":
                result = {"handle": 7}
            else:
                result = {"accepted": True}

        response = self._response(request, result=result)
        self._by_id[id_key] = (signature, response)
        if mutation and idempotency_key:
            self._by_key[idempotency_key] = (session_id, signature, response)
            self.effects[idempotency_key] = {"status": "completed", "result": result}
            self._seq += 1
            await self._responses.put(self._codec.encode({
                "v": 1, "kind": "event", "session_id": session_id, "seq": self._seq,
                "event": "request.recorded", "data": {"request_id": request_id},
            }))
        return None if self._drop_response() else response

    def _drop_response(self) -> bool:
        if self.drop_next_response:
            self.drop_next_response = False
            return True
        return False


class MockGuestTransport:
    def __init__(self, guest: MockGuest) -> None:
        self.guest = guest
        self.closed = False
        self.codec = RpcV1Codec()

    async def connect(self) -> None:
        self.closed = False
        self.guest.connected = True

    async def write_frame(self, frame: bytes) -> None:
        if self.closed:
            raise KernelAdapterError("KERNEL_DISCONNECTED", "mock connection closed", outcome_unknown=True)
        messages = self.codec.feed(frame)
        if frame == b"\n":
            return
        if len(messages) != 1:
            raise KernelAdapterError("AOB_INVALID_FRAME", "mock expected exactly one request frame")
        if self.guest.drop_next_request and messages[0]["method"] != "system.hello":
            self.guest.drop_next_request = False
            return
        response = await self.guest.handle(messages[0])
        if response is not None:
            await self.guest._responses.put(self.codec.encode(response))

    async def read_frame(self) -> bytes:
        if self.closed:
            raise KernelAdapterError("KERNEL_DISCONNECTED", "mock connection closed", outcome_unknown=True)
        return await self.guest._responses.get()

    async def close(self) -> None:
        self.closed = True
        self.guest.connected = False


__all__ = ["MockGuest", "MockGuestTransport"]

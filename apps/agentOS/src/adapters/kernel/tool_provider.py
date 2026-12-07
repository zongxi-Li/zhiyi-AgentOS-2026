"""Named, schema-validated rCore tools backed by the real Guest ABI."""
from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import uuid
from collections.abc import AsyncIterator, Iterable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, ValidationError, model_validator

from adapters.kernel.protocols import KernelAdapterError, KernelBackend
from contracts.tools import ToolDefinition, ToolResult

_U64_MAX = (1 << 64) - 1
_AGENT_TYPES = {
    "general": 0,
    "monitor": 1,
    "worker": 2,
    "coordinator": 3,
    "auditor": 4,
}


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Empty(_Args):
    pass


class _Pid(_Args):
    pid: StrictInt = Field(gt=0, le=_U64_MAX)


class _DomainInfo(_Args):
    pid: StrictInt | None = Field(default=None, gt=0, le=_U64_MAX)
    domain_id: StrictInt | None = Field(default=None, gt=0, le=_U64_MAX)

    @model_validator(mode="after")
    def exactly_one_target(self):
        if (self.pid is None) == (self.domain_id is None):
            raise ValueError("exactly one of pid or domain_id is required")
        return self


class _Domain(_Args):
    domain_id: StrictInt = Field(gt=0, le=_U64_MAX)


class _Create(_Args):
    path: StrictStr = Field(min_length=1, max_length=127, pattern=r"^[A-Za-z0-9_-]+$")
    agent_type: Literal["general", "monitor", "worker", "coordinator", "auditor"] = "general"
    context_pages: StrictInt = Field(default=0, ge=0, le=16)


class _FileSearch(_Args):
    after: StrictInt = Field(default=0, ge=0, le=_U64_MAX)
    kind: StrictStr | None = Field(default=None, min_length=1, max_length=24)
    tag: StrictStr | None = Field(default=None, min_length=1, max_length=64)
    keyword: StrictStr | None = Field(default=None, min_length=1, max_length=72)
    name: StrictStr | None = Field(default=None, min_length=1, max_length=63)


class _ContextRecord(_Args):
    sequence: StrictInt = Field(gt=0, le=_U64_MAX)


class _WorkerReceipt(_Domain):
    generation: StrictInt = Field(gt=0, le=_U64_MAX)


class _AgentLoopTrace(_Domain):
    generation: StrictInt = Field(gt=0, le=_U64_MAX)
    event: Literal["file_changed", "heartbeat"]


class _FileCreate(_Args):
    name: StrictStr = Field(min_length=1, max_length=63)


class _FileWrite(_Args):
    file_id: StrictInt = Field(gt=0, le=_U64_MAX)
    content: StrictStr = Field(min_length=1, max_length=255)


class _FileRead(_Args):
    file_id: StrictInt = Field(gt=0, le=_U64_MAX)
    offset: StrictInt = Field(default=0, ge=0, le=64 * 1024)
    limit: StrictInt = Field(default=480, gt=0, le=480)


class _ShellRun(_Args):
    command: StrictStr = Field(min_length=1, max_length=255, pattern=r"^[^\x00-\x1f\x7f]+$")


class _FileSetAttribute(_Args):
    file_id: StrictInt = Field(gt=0, le=_U64_MAX)
    attribute: Literal["kind", "tags"]
    value: StrictStr = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._,-]+$")

    @model_validator(mode="after")
    def validate_attribute_value(self):
        tokens = self.value.split(",")
        max_tokens = 1 if self.attribute == "kind" else 4
        if len(tokens) > max_tokens or any(not 1 <= len(token) <= 24 for token in tokens):
            raise ValueError("kind needs one token and tags need one to four tokens, each 1–24 characters")
        return self


class _FileGrantRead(_Args):
    file_id: StrictInt = Field(gt=0, le=_U64_MAX)
    pid: StrictInt = Field(gt=0, le=_U64_MAX)
    instance: StrictInt = Field(gt=0, le=_U64_MAX)
    lease_ms: StrictInt = Field(gt=0, le=60_000)


class _CapCreate(_Args):
    domain_id: StrictInt = Field(gt=0, le=_U64_MAX)
    generation: StrictInt = Field(gt=0, le=_U64_MAX)
    rights: StrictInt = Field(ge=0, le=_U64_MAX)
    lease_ms: StrictInt = Field(ge=0, le=_U64_MAX)


class _CapInfo(_Args):
    handle: StrictInt = Field(gt=0, le=_U64_MAX)


class _CapDelegate(_Args):
    handle: StrictInt = Field(gt=0, le=_U64_MAX)
    rights: StrictInt = Field(ge=0, le=_U64_MAX)
    lease_ms: StrictInt = Field(ge=0, le=_U64_MAX)
    target_pid: StrictInt = Field(gt=0, le=_U64_MAX)
    target_instance: StrictInt = Field(gt=0, le=_U64_MAX)


class _CapRestrict(_Args):
    handle: StrictInt = Field(gt=0, le=_U64_MAX)
    rights: StrictInt = Field(ge=0, le=_U64_MAX)
    lease_ms: StrictInt = Field(default=0, ge=0, le=_U64_MAX)


class _CapRevoke(_Args):
    handle: StrictInt = Field(gt=0, le=_U64_MAX)


class _CapQueryDomain(_Args):
    handle: StrictInt = Field(gt=0, le=_U64_MAX)
    domain_id: StrictInt = Field(gt=0, le=_U64_MAX)
    generation: StrictInt = Field(gt=0, le=_U64_MAX)


class _CapSubject(_Args):
    domain_id: StrictInt = Field(gt=0, le=_U64_MAX)
    target_pid: StrictInt = Field(gt=0, le=_U64_MAX)


class _CapNext(_Args):
    handle: StrictInt = Field(default=0, ge=0, le=_U64_MAX)


class _CapRotate(_Args):
    handle: StrictInt = Field(default=0, ge=0, le=_U64_MAX)
    domain_id: StrictInt = Field(gt=0, le=_U64_MAX)
    generation: StrictInt = Field(gt=0, le=_U64_MAX)


class _Reconcile(_Args):
    request_id: StrictStr = Field(min_length=1, max_length=96)


_SPECS: dict[str, tuple[str, type[_Args], bool]] = {
    "kernel.shell.run": ("shell.start", _ShellRun, True),
    "kernel.shell.poll": ("shell.poll", _Pid, False),
    "kernel.system.ping": ("system.ping", _Empty, False),
    "kernel.system.capabilities": ("system.capabilities", _Empty, False),
    "kernel.agent.create": ("agent.create", _Create, True),
    "kernel.agent.programs": ("agent.programs", _Empty, False),
    "kernel.agent.subject": ("agent.subject", _Pid, False),
    "kernel.agent.worker_receipt": ("agent.worker_receipt", _WorkerReceipt, False),
    "kernel.agent.loop_trace": ("agent.loop_trace", _AgentLoopTrace, False),
    "kernel.file.search": ("file.search", _FileSearch, False),
    "kernel.file.read": ("file.read_content", _FileRead, False),
    "kernel.context.record": ("context.record", _ContextRecord, False),
    "kernel.file.create": ("file.create", _FileCreate, True),
    "kernel.file.write_text": ("file.write_text", _FileWrite, True),
    "kernel.file.set_attribute": ("file.set_attribute", _FileSetAttribute, True),
    "kernel.file.grant_read": ("file.grant_read", _FileGrantRead, True),
    "kernel.agent.info": ("agent.info", _Pid, False),
    "kernel.domain.info": ("domain.info", _DomainInfo, False),
    "kernel.domain.release": ("domain.release", _Domain, True),
    "kernel.capability.create": ("capability.call", _CapCreate, True),
    "kernel.capability.info": ("capability.call", _CapInfo, False),
    "kernel.capability.delegate": ("capability.call", _CapDelegate, True),
    "kernel.capability.restrict": ("capability.call", _CapRestrict, True),
    "kernel.capability.revoke": ("capability.call", _CapRevoke, True),
    "kernel.capability.query_domain": ("capability.call", _CapQueryDomain, False),
    "kernel.capability.subject": ("capability.call", _CapSubject, False),
    "kernel.capability.next": ("capability.call", _CapNext, False),
    "kernel.capability.rotate": ("capability.call", _CapRotate, True),
}
_OPS = {
    "kernel.capability.create": 0,
    "kernel.capability.info": 1,
    "kernel.capability.delegate": 2,
    "kernel.capability.restrict": 3,
    "kernel.capability.revoke": 4,
    "kernel.capability.query_domain": 5,
    "kernel.capability.subject": 6,
    "kernel.capability.next": 7,
    "kernel.capability.rotate": 8,
}


def _schema(model: type[_Args]) -> dict[str, Any]:
    return model.model_json_schema()


class RCoreKernelToolProvider:
    """Control-plane tools; Host approval never substitutes for Guest Capability checks."""

    def __init__(self, backend: KernelBackend, *, allowed_tools: Iterable[str] | None = None) -> None:
        self.backend = backend
        names = {*_SPECS, "kernel.request.reconcile"}
        self._allowed = frozenset(names if allowed_tools is None else set(allowed_tools) & names)

    def list_tools(self) -> tuple[ToolDefinition, ...]:
        definitions = []
        guest_features = set(getattr(self.backend, "features", ()))
        for name, (method, model, _) in _SPECS.items():
            if name in self._allowed and (not guest_features or method in guest_features):
                definitions.append(ToolDefinition(
                    name=name,
                    source="kernel",
                    description=f"Operate on the rCore QEMU Guest: {name.removeprefix('kernel.').replace('.', ' ')}.",
                    parameters=_schema(model),
                ))
        if "kernel.request.reconcile" in self._allowed:
            definitions.append(ToolDefinition(
                name="kernel.request.reconcile",
                source="kernel",
                description="Reconcile an earlier rCore request by replaying its exact idempotent envelope; never creates a new operation.",
                parameters=_schema(_Reconcile),
            ))
        return tuple(definitions)

    def describe(self, name: str) -> ToolDefinition | None:
        return next((tool for tool in self.list_tools() if tool.name == name), None)

    @staticmethod
    def is_read_only(name: str) -> bool:
        if name == "kernel.request.reconcile":
            return True
        spec = _SPECS.get(name)
        return bool(spec is not None and not spec[2])

    def scoped(self, allowed_tools: Iterable[str]) -> "RCoreKernelToolProvider":
        return RCoreKernelToolProvider(self.backend, allowed_tools=self._allowed.intersection(allowed_tools))

    async def run(self, text: str, **kwargs: Any) -> Any:
        raise KernelAdapterError("KERNEL_NAMED_TOOLS_ONLY", "kernel tools require a named invocation")

    @staticmethod
    def _idempotency_key(name: str, kwargs: dict[str, Any]) -> str:
        explicit = kwargs.get("idempotency_key")
        if isinstance(explicit, str) and explicit:
            return explicit[:96]
        stable = kwargs.get("commit_id") or kwargs.get("call_id")
        if stable:
            return hashlib.sha256(f"rcore:{name}:{stable}".encode("utf-8")).hexdigest()
        return uuid.uuid4().hex

    async def execute(self, name: str, arguments: dict[str, Any], **kwargs: Any) -> ToolResult:
        if name not in self._allowed:
            raise KernelAdapterError("TOOL_NOT_AUTHORIZED", "kernel tool is outside the current scope")

        if name == "kernel.request.reconcile":
            try:
                values = _Reconcile.model_validate(arguments).model_dump(mode="json")
            except ValidationError as exc:
                raise KernelAdapterError("KERNEL_INVALID_ARGUMENTS", "reconcile arguments failed schema validation") from exc
            outcome = await self.backend.reconcile(values["request_id"])
            return ToolResult(name=name, source="kernel", status="succeeded", output=outcome)

        spec = _SPECS.get(name)
        if spec is None:
            raise KernelAdapterError("TOOL_NOT_FOUND", "unknown kernel tool")
        method, schema, side_effect = spec
        try:
            values = schema.model_validate(arguments).model_dump(mode="json", exclude_none=True)
        except ValidationError as exc:
            raise KernelAdapterError("KERNEL_INVALID_ARGUMENTS", "kernel tool arguments failed schema validation") from exc

        if name == "kernel.agent.create":
            values["agent_type"] = _AGENT_TYPES[values["agent_type"]]
        if name == "kernel.domain.info":
            pass
        if name in _OPS:
            values = {"operation": _OPS[name], "request": values}

        call_options: dict[str, Any] = {
            "timeout_seconds": kwargs.get("timeout_seconds"),
            "side_effect": side_effect or name == "kernel.shell.poll",
            "tool_name": name,
        }
        if side_effect:
            call_options["idempotency_key"] = self._idempotency_key(name, kwargs)
        raw = await self.backend.call(method, values, **call_options)
        if not isinstance(raw, dict) or not isinstance(raw.get("result"), dict):
            raise KernelAdapterError("AOB_INVALID_RESPONSE", "kernel tool result must be an object")
        output = {
            **raw["result"],
            "request_id": raw.get("request_id"),
            "session_id": raw.get("session_id"),
            "boot_id": raw.get("boot_id"),
            "bridge_pid": raw.get("bridge_pid"),
        }
        if name == "kernel.file.read":
            self._decode_file_read(output, values)
        if name in {"kernel.shell.run", "kernel.shell.poll"}:
            output.update(await self._collect_shell_output(output["pid"], output))
        return ToolResult(name=name, source="kernel", status="succeeded", output=output)

    async def _collect_shell_output(self, pid: int, first: dict[str, Any]) -> dict[str, Any]:
        chunks = bytearray()
        frame = first
        deadline = asyncio.get_running_loop().time() + 4
        while True:
            if "output_b64" in frame:
                try:
                    chunks.extend(base64.b64decode(frame["output_b64"], validate=True))
                except (ValueError, TypeError, binascii.Error) as exc:
                    raise KernelAdapterError("AOB_INVALID_RESPONSE", "Guest shell returned invalid output") from exc
            exit_code = frame.get("exit_code")
            if exit_code is not None or len(chunks) >= 4096 or asyncio.get_running_loop().time() >= deadline:
                return {
                    "pid": pid, "exit_code": exit_code, "running": exit_code is None,
                    "output_b64": None, "output": chunks.decode("utf-8", errors="replace"),
                }
            if not frame.get("output_b64"):
                await asyncio.sleep(0.05)
            response = await self.backend.call("shell.poll", {"pid": pid}, side_effect=True)
            if (response.get("boot_id"), response.get("session_id")) != (first.get("boot_id"), first.get("session_id")):
                raise KernelAdapterError("GUEST_SHELL_SESSION_CHANGED", "The Guest session changed while collecting output")
            frame = response["result"]

    @staticmethod
    def _decode_file_read(output: dict[str, Any], arguments: dict[str, Any]) -> None:
        encoded = output.get("content_b64")
        if not isinstance(encoded, str):
            raise KernelAdapterError("AOB_INVALID_RESPONSE", "Guest file read omitted its content")
        try:
            content = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise KernelAdapterError("AOB_INVALID_RESPONSE", "Guest returned invalid file bytes") from exc
        if (output.get("file_id"), output.get("offset"), output.get("bytes_read")) != (
            arguments["file_id"], arguments["offset"], len(content),
        ) or len(content) > arguments["limit"]:
            raise KernelAdapterError("AOB_INVALID_RESPONSE", "Guest file read does not match the request")
        try:
            output["content"] = content.decode("utf-8")
        except UnicodeDecodeError:
            output["content"] = None
        else:
            del output["content_b64"]

    async def astream_execute(
        self, name: str, arguments: dict[str, Any], **kwargs: Any
    ) -> AsyncIterator[dict[str, Any]]:
        raise KernelAdapterError(
            "TOOL_STREAM_UNSUPPORTED",
            "AOB RPC v1 does not expose a Guest event stream through this provider",
        )
        yield {}


__all__ = ["RCoreKernelToolProvider"]

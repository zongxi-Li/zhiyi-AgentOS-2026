"""Named, schema-validated kernel tools for the existing ToolRuntime chain."""
from __future__ import annotations

from collections.abc import AsyncIterator, Iterable
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, ValidationError

from adapters.kernel.protocols import KernelAdapterError, KernelBackend
from contracts.tools import ToolDefinition, ToolResult


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Empty(_Args): pass
class _Pid(_Args): pid: StrictInt = Field(gt=0)
class _Domain(_Args): domain_id: StrictInt = Field(gt=0)
class _Create(_Args): path: StrictStr = Field(min_length=1, max_length=512); agent_type: StrictStr = Field(min_length=1, max_length=64); context_pages: StrictInt = Field(ge=1, le=4096)
class _CapCreate(_Args): subject: StrictInt = Field(gt=0); rights: StrictInt = Field(ge=0)
class _CapInfo(_Args): capability_id: StrictInt = Field(gt=0)
class _CapDelegate(_Args): capability_id: StrictInt = Field(gt=0); subject: StrictInt = Field(gt=0); rights: StrictInt = Field(ge=0)
class _CapRestrict(_Args): capability_id: StrictInt = Field(gt=0); rights: StrictInt = Field(ge=0)
class _CapRevoke(_Args): capability_id: StrictInt = Field(gt=0)
class _CapQueryDomain(_Args): domain_id: StrictInt = Field(gt=0)
class _CapSubject(_Args): capability_id: StrictInt = Field(gt=0)
class _CapNext(_Args): capability_id: StrictInt = Field(gt=0)
class _CapRotate(_Args): capability_id: StrictInt = Field(gt=0)


_SPECS: dict[str, tuple[str, type[_Args], bool]] = {
    "kernel.system.ping": ("system.ping", _Empty, False),
    "kernel.system.capabilities": ("system.capabilities", _Empty, False),
    "kernel.agent.create": ("agent.create", _Create, True),
    "kernel.agent.info": ("agent.info", _Pid, False),
    "kernel.domain.info": ("domain.info", _Domain, False),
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
_OPS = {"kernel.capability.create": 0, "kernel.capability.info": 1, "kernel.capability.delegate": 2,
        "kernel.capability.restrict": 3, "kernel.capability.revoke": 4, "kernel.capability.query_domain": 5,
        "kernel.capability.subject": 6, "kernel.capability.next": 7, "kernel.capability.rotate": 8}


def _schema(model: type[_Args]) -> dict[str, Any]:
    return model.model_json_schema()


class RCoreKernelToolProvider:
    def __init__(self, backend: KernelBackend, *, allowed_tools: Iterable[str] | None = None) -> None:
        self.backend = backend
        self._allowed = frozenset(_SPECS if allowed_tools is None else set(allowed_tools) & set(_SPECS))

    def list_tools(self) -> tuple[ToolDefinition, ...]:
        return tuple(ToolDefinition(name=name, source="kernel", description=f"rCore Guest control: {name[7:]}.",
                                    parameters=_schema(_SPECS[name][1]))
                     for name in _SPECS if name in self._allowed)

    def describe(self, name: str) -> ToolDefinition | None:
        return next((tool for tool in self.list_tools() if tool.name == name), None)

    def scoped(self, allowed_tools: Iterable[str]) -> "RCoreKernelToolProvider":
        return RCoreKernelToolProvider(self.backend, allowed_tools=self._allowed.intersection(allowed_tools))

    async def run(self, text: str, **kwargs: Any) -> Any:
        raise KernelAdapterError("KERNEL_NAMED_TOOLS_ONLY", "kernel tools require a named invocation")

    async def execute(self, name: str, arguments: dict[str, Any], **kwargs: Any) -> ToolResult:
        if name not in self._allowed or name not in _SPECS:
            raise KernelAdapterError("TOOL_NOT_AUTHORIZED", "kernel tool is outside the current scope")
        method, schema, side_effect = _SPECS[name]
        try:
            values = schema.model_validate(arguments).model_dump(mode="json")
        except ValidationError as exc:
            raise KernelAdapterError("KERNEL_INVALID_ARGUMENTS", "kernel tool arguments failed schema validation") from exc
        if name in _OPS:
            values = {"operation": _OPS[name], **values}
        raw = await self.backend.call(method, values, timeout_seconds=kwargs.get("timeout_seconds"),
                                      side_effect=side_effect, tool_name=name)
        if not isinstance(raw, dict):
            raise KernelAdapterError("AOB_INVALID_RESPONSE", "kernel tool result must be an object")
        result = raw.get("result")
        data = result if isinstance(result, dict) else {"value": result}
        output = {**data, "request_id": raw.get("request_id"), "session_id": raw.get("session_id"),
                  "boot_id": raw.get("boot_id")}
        return ToolResult(name=name, source="kernel", status="succeeded", output=output)

    async def astream_execute(self, name: str, arguments: dict[str, Any], **kwargs: Any) -> AsyncIterator[dict[str, Any]]:
        raise KernelAdapterError("TOOL_STREAM_UNSUPPORTED", "kernel RPC v1 does not provide event streaming")
        yield {}


__all__ = ["RCoreKernelToolProvider"]

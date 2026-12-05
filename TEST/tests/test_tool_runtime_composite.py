from __future__ import annotations

from collections.abc import AsyncIterator, Iterable
from typing import Any

import pytest

from adapters.tool.composite import CompositeToolRuntime, with_kernel_provider
from adapters.tool.protocols import (
    clear_kernel_tool_runtime_factory,
    clear_tool_runtime_factory,
    configured_tool_runtime,
    register_kernel_tool_runtime_factory,
    register_tool_runtime_factory,
)
from contracts.tools import ToolDefinition


class StubRuntime:
    def __init__(self, name: str, source: str) -> None:
        self.name = name
        self.source = source
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.text_calls: list[str] = []

    def list_tools(self):
        return (ToolDefinition(
            name=self.name,
            source=self.source,
            description=self.name,
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
        ),)

    def describe(self, name: str):
        return self.list_tools()[0] if name == self.name else None

    def scoped(self, allowed_tools: Iterable[str]):
        return self if self.name in set(allowed_tools) else EmptyRuntime()

    async def run(self, text: str, **kwargs: Any):
        self.text_calls.append(text)
        return {"runtime": self.name}

    async def execute(self, name: str, arguments: dict[str, Any], **kwargs: Any):
        self.calls.append((name, arguments))
        return {"runtime": self.name, "arguments": arguments}

    async def astream_execute(self, name: str, arguments: dict[str, Any], **kwargs: Any) -> AsyncIterator[dict[str, Any]]:
        yield await self.execute(name, arguments, **kwargs)


class EmptyRuntime(StubRuntime):
    def __init__(self) -> None:
        super().__init__("__empty__", "test")

    def list_tools(self):
        return ()

    async def run(self, text: str, **kwargs: Any):
        raise RuntimeError("empty runtime")


@pytest.mark.asyncio
async def test_composite_routes_named_tools_and_keeps_text_runtime_on_existing_provider():
    local = StubRuntime("fs.read", "hands")
    kernel = StubRuntime("kernel.system.ping", "kernel")
    runtime = with_kernel_provider(local, kernel)

    assert {tool.name for tool in runtime.list_tools()} == {"fs.read", "kernel.system.ping"}
    assert await runtime.execute("kernel.system.ping", {}) == {"runtime": "kernel.system.ping", "arguments": {}}
    assert await runtime.run("existing text flow") == {"runtime": "fs.read"}
    assert kernel.calls == [("kernel.system.ping", {})]
    assert local.text_calls == ["existing text flow"]


@pytest.mark.asyncio
async def test_composite_scope_only_shrinks_and_rejects_out_of_scope_calls():
    runtime = CompositeToolRuntime(StubRuntime("fs.read", "hands"), StubRuntime("kernel.agent.create", "kernel"))
    scoped = runtime.scoped(["kernel.agent.create", "kernel.domain.release"])

    assert [tool.name for tool in scoped.list_tools()] == ["kernel.agent.create"]
    with pytest.raises(PermissionError):
        await scoped.execute("fs.read", {})
    with pytest.raises(PermissionError):
        await scoped.execute("kernel.domain.release", {})


def test_composite_rejects_ambiguous_names():
    with pytest.raises(ValueError, match="duplicate tool name"):
        CompositeToolRuntime(StubRuntime("kernel.system.ping", "kernel"), StubRuntime("kernel.system.ping", "other"))


def test_configured_runtime_layers_kernel_factory_without_replacing_base():
    local = StubRuntime("fs.read", "hands")
    kernel = StubRuntime("kernel.system.ping", "kernel")
    register_tool_runtime_factory(lambda: local)
    register_kernel_tool_runtime_factory(lambda: kernel)
    try:
        runtime = configured_tool_runtime()
        assert runtime is not None
        assert {tool.name for tool in runtime.list_tools()} == {"fs.read", "kernel.system.ping"}
    finally:
        clear_kernel_tool_runtime_factory()
        clear_tool_runtime_factory()

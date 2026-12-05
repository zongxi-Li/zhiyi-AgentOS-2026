"""Compose independent named-tool providers behind the existing ToolRuntime API."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterable
from typing import Any

from adapters.tool.protocols import ToolRuntime


class CompositeToolRuntime:
    """Route named calls while preserving provider scopes and legacy text runtime."""

    def __init__(self, *runtimes: ToolRuntime, _allowed_tools: frozenset[str] | None = None) -> None:
        if not runtimes:
            raise ValueError("at least one tool runtime is required")
        self.runtimes = tuple(runtimes)
        owners: dict[str, ToolRuntime] = {}
        for runtime in self.runtimes:
            for definition in runtime.list_tools():
                if definition.name in owners:
                    raise ValueError(f"duplicate tool name in composite runtime: {definition.name}")
                owners[definition.name] = runtime
        self._owners = owners
        self._allowed_tools = frozenset(owners) if _allowed_tools is None else _allowed_tools.intersection(owners)

    @property
    def allowed_tools(self) -> frozenset[str]:
        return self._allowed_tools

    def list_tools(self) -> tuple:
        return tuple(
            definition
            for runtime in self.runtimes
            for definition in runtime.list_tools()
            if definition.name in self._allowed_tools
        )

    def describe(self, name: str):
        if name not in self._allowed_tools:
            return None
        runtime = self._owners.get(name)
        return runtime.describe(name) if runtime is not None else None

    def scoped(self, allowed_tools: Iterable[str]) -> "CompositeToolRuntime":
        allowed = self._allowed_tools.intersection(allowed_tools)
        return CompositeToolRuntime(
            *(runtime.scoped(allowed) for runtime in self.runtimes),
            _allowed_tools=frozenset(allowed),
        )

    async def run(self, text: str, **kwargs: Any) -> Any:
        """Keep unstructured orchestration on the original (first) runtime only."""
        return await self.runtimes[0].run(text, **kwargs)

    async def execute(self, name: str, arguments: dict[str, Any], **kwargs: Any) -> Any:
        if name not in self._allowed_tools:
            raise PermissionError(f"tool is not authorized for this run: {name}")
        return await self._owners[name].execute(name, arguments, **kwargs)

    def astream_execute(
        self, name: str, arguments: dict[str, Any], **kwargs: Any
    ) -> AsyncIterator[dict[str, Any]]:
        if name not in self._allowed_tools:
            raise PermissionError(f"tool is not authorized for this run: {name}")
        return self._owners[name].astream_execute(name, arguments, **kwargs)

    def bind_context(self, context, guard) -> "CompositeToolRuntime":
        bound = []
        for runtime in self.runtimes:
            binder = getattr(runtime, "bind_context", None)
            bound.append(binder(context, guard) if callable(binder) else runtime)
        return CompositeToolRuntime(*bound, _allowed_tools=self._allowed_tools)

    async def verified_observations(self, context):
        observations = []
        for runtime in self.runtimes:
            collect = getattr(runtime, "verified_observations", None)
            if callable(collect):
                observations.extend(await collect(context))
        return observations

    async def previous_attempt_observations(self, context):
        observations = []
        for runtime in self.runtimes:
            collect = getattr(runtime, "previous_attempt_observations", None)
            if callable(collect):
                result = await collect(context)
                if result:
                    observations.extend(result)
        return observations or None


def with_kernel_provider(runtime: ToolRuntime, kernel_provider: ToolRuntime) -> CompositeToolRuntime:
    """Add kernel named tools without replacing the application's existing runtime."""
    return CompositeToolRuntime(runtime, kernel_provider)


__all__ = ["CompositeToolRuntime", "with_kernel_provider"]

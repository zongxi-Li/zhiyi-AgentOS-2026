"""Regression tests for imports required by the default runtime path."""

from TEST.tests._paths import REPO_ROOT, AGENTOS_ROOT, TEST_ROOT

import ast
import importlib
from pathlib import Path

import pytest


RUNTIME_SOURCE = AGENTOS_ROOT / "src" / "runtime"


def test_runtime_constructs_the_current_planning_engine() -> None:
    from runtime.workflow_runtime import ExecutionRuntime

    runtime = ExecutionRuntime()

    assert runtime.planning_engine.__class__.__name__ == "PlanningEngine"


def test_retrieval_adapter_does_not_require_the_removed_retrieval_package() -> None:
    adapter = importlib.import_module("adapters.retrieval.external")

    assert adapter.__all__ == []


@pytest.mark.parametrize(
    "module_name",
    [
        "orchestration/execution/acg_execution.py",
        "orchestration/execution/binding.py",
        "composition/ports.py",
        "orchestration/review/service.py",
        "orchestration/execution/runtime_recovery.py",
        "orchestration/graph/semantic_revision.py",
        "orchestration/execution/state_persistence.py",
    ],
)
def test_extracted_runtime_services_do_not_import_the_runtime_facade(
    module_name: str,
) -> None:
    source = (RUNTIME_SOURCE / module_name).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported_modules = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module is not None
    }
    imported_names = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    }

    assert "runtime.workflow_runtime" not in imported_modules
    assert "ExecutionRuntime" not in imported_names

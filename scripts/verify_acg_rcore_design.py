"""Offline design probe. No serial traffic, Guest execution or timing claims."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps/agentOS/src"))

from adapters.kernel.rpc_v1 import RpcV1Codec
from components.executor.compiler import ACGGraphCompiler
from components.executor.graph import ACGExecutionState
from contracts.acg.planning import ACGResourcePlan, AgentBindingSpec
from contracts.acg.schema import ACGBlueprint, ACGEdge, StepNode


def fixture(names, edges):
    blueprint = ACGBlueprint(
        graphId="probe",
        nodes=[StepNode(nodeId=n) for n in names],
        edges=[ACGEdge(edgeId=a + b, sourceId=a, targetId=b) for a, b in edges],
        resourcePlan=ACGResourcePlan(bindings=tuple(
            AgentBindingSpec(stepId=n, plannedAgentId="probe-worker") for n in names
        )),
    )
    compiler = ACGGraphCompiler()
    package = compiler.compile_package(blueprint, run_id="probe")
    graph = compiler.compile(blueprint, run_id="probe", package=package)
    assert package.package_version == 5
    return package, graph


async def check_barrier(graph):
    release_c = asyncio.Event()
    state = ACGExecutionState(runId="probe")
    batches = []
    observed = False

    async def run(step, _state):
        if step == "C":
            await release_c.wait()
        if step == "D":
            assert "C" in state.completed_step_ids
        return {"outputSummary": step}

    async for event in graph.astream(state, run):
        if event["type"] == "nodes_scheduled":
            batches.append("".join(event["stepIds"]))
        if "B" in state.completed_step_ids and "C" not in state.completed_step_ids:
            assert batches == ["A", "BC"]
            assert graph.ready_steps(state) == ("D",)
            observed = True
            release_c.set()
    assert observed and batches == ["A", "BC", "D", "E"]
    return batches


def check_frame(package, graph):
    # Proposed acg.open shape only. Synthetic opcode 1 has no external effects.
    index = {name: i for i, name in enumerate(graph.nodes)}
    rows = [[i, 1, 255] for i in index.values()]
    edges = [[index[a], index[b]] for a, b in graph.edges]
    assert len(rows) <= 16 and len(edges) <= 32
    params = dict(boot_id="b" * 32, schema=1, execution="e" * 32,
                  checksum=package.checksum, ttl_ms=30000, nodes=rows, edges=edges)
    codec = RpcV1Codec()
    frame = codec.encode_request(
        request_id="r" * 96, session_id="s" * 64, method="acg.open",
        params=params, idempotency_key="k" * 96,
    )
    assert codec.feed(frame)[0]["params"] == params
    return len(frame) - 1


async def main():
    package, graph = fixture("ABCDE", ["AB", "AC", "BD", "CE", "DE"])
    batches = await asyncio.wait_for(check_barrier(graph), timeout=5)
    print("v5 supersteps:", " / ".join(batches), "frame bytes:", check_frame(package, graph))
    names = "ABCDEFGHIJKLMNOP"
    edges = [(a, b) for a in names[:4] for b in names[4:12]]
    print("16 nodes, 32 edges, frame bytes:", check_frame(*fixture(names, edges)))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    asyncio.run(main())

"""ACG discovers, authorizes and replays the real read-only tool adapters."""
import pytest
import json

from app.config import settings
from app.tools.runtime import AgentsToolRuntime
from app.tools.contracts import ToolPayload
from adapters.agent.tool_session import AgentToolSession
from adapters.tool.audited_runtime import AuditedToolRuntime, ToolAuthorizationError
from adapters.tool.guarded import ToolInvocationError
from apps.agent.packs.workspace import WorkspaceDeveloper
from TEST.tests.adapters.test_unified_tools import stack, node, context_for, GeneralAgent, ANSWER


def bind_catalog(stack, monkeypatch):
    monkeypatch.setattr(settings, 'TOOL_RUNTIME_ENABLED', True)
    fallback = AgentsToolRuntime()
    stack.tools.delegate.delegate.fallback = fallback
    stack.tools = AuditedToolRuntime(delegate=stack.tools.delegate, allowed_tools=fallback.allowed_tools)
    return fallback


@pytest.mark.asyncio
@pytest.mark.parametrize('agent_type', [GeneralAgent, WorkspaceDeveloper])
async def test_catalog_tool_executes_in_node_session_and_replays(stack, monkeypatch, agent_type):
    fallback = bind_catalog(stack, monkeypatch)
    runner, _, step, http = node(stack, agent_type(),
        [[('current_datetime', {'timezone': 'UTC'})], {'answer': 'read'}])
    context = context_for(runner, step)
    session = AgentToolSession(context)
    result = await session.generate_json(prompt='read', schema=ANSWER)
    assert result.data == {'answer': 'read'}
    names = {t['function']['name'] for t in http.requests[0]['tools']}
    assert {'current_datetime', 'industrial_calculator', 'codebase_search', 'fs__read', 'shell__exec'} <= names
    assert not {'run_command', 'terminal', 'read_archived_tool_result'} & names
    async def unexpected(*args, **kwargs):
        pytest.fail('replay must reuse the persisted result')
    monkeypatch.setattr(fallback, 'execute', unexpected)
    assert (await AgentToolSession(context).generate_json(prompt='read', schema=ANSWER)).data == result.data
    assert len(http.requests) == 2


@pytest.mark.asyncio
async def test_readonly_scope_cannot_regain_catalog_tools(stack, monkeypatch):
    bind_catalog(stack, monkeypatch)
    narrowed = stack.tools.scoped({'fs.read', 'fs.list'})
    assert {t.name for t in narrowed.list_tools()} == {'fs.read', 'fs.list'}
    with pytest.raises(PermissionError):
        await narrowed.execute('current_datetime', {})


@pytest.mark.asyncio
async def test_task_input_only_blocks_external_search_before_dispatch(stack, monkeypatch):
    fallback = bind_catalog(stack, monkeypatch)
    runner, _, step, _ = node(stack, GeneralAgent())
    context = context_for(runner, step)
    context.run.acg_blueprint = {'metadata': {'evidenceScope': 'task_input_only'}}
    async def unexpected(*args, **kwargs):
        pytest.fail('external retrieval was dispatched')
    monkeypatch.setattr(fallback, 'execute', unexpected)
    with pytest.raises(ToolInvocationError) as denied:
        await context.tool_runtime.execute('knowledge_search', {'query': 'private'}, operation_key='search')
    assert isinstance(denied.value.__cause__, ToolAuthorizationError)


@pytest.mark.asyncio
@pytest.mark.parametrize('name,arguments', [
    ('knowledge_search', {'query': 'evidence'}),
    ('codebase_search', {'query': 'evidence'}),
    ('web_search', {'query': 'evidence'}),
    ('web_extract', {'urls': ['https://example.com']}),
    ('industrial_calculator', {'operation': 'cost', 'inputs': {'quantity': 2, 'unit_cost': 3}}),
])
async def test_each_catalog_schema_dispatches_and_preserves_observations(stack, monkeypatch, name, arguments):
    fallback = bind_catalog(stack, monkeypatch)
    monkeypatch.setattr(settings, 'TAVILY_API_KEY', 'test-only-no-network')
    calls = []
    original = fallback.catalog.execute
    async def execute(tool, values, **kwargs):
        calls.append((tool, values))
        if tool == 'industrial_calculator':
            return await original(tool, values, **kwargs)
        return ToolPayload(summary='verified adapter observation', data={'evidence': 'found'})
    monkeypatch.setattr(fallback.catalog, 'execute', execute)
    runner, _, step, http = node(stack, GeneralAgent(), [[(name, arguments)], {'answer': 'read'}])
    context = context_for(runner, step)
    assert (await AgentToolSession(context).generate_json(prompt='read', schema=ANSWER)).data == {'answer': 'read'}
    assert calls == [(name, arguments)]
    observation = next(message['content'] for message in http.requests[1]['messages'] if message['role'] == 'tool')
    assert 'completed' in observation
    assert ('6.0' in observation if name == 'industrial_calculator' else 'found' in observation)


def test_catalog_schemas_are_isolated_and_disabled_tools_are_hidden(monkeypatch):
    monkeypatch.setattr(settings, 'TOOL_RUNTIME_ENABLED', True)
    runtime = AgentsToolRuntime(allowed_tools=['current_datetime'])
    runtime.list_tools()[0].parameters.clear()
    assert 'timezone' in runtime.list_tools()[0].parameters['properties']
    monkeypatch.setattr(settings, 'TOOL_RUNTIME_ENABLED', False)
    assert runtime.list_tools() == ()


@pytest.mark.asyncio
async def test_legacy_named_call_keeps_its_result_protocol(stack, monkeypatch):
    bind_catalog(stack, monkeypatch)
    runner, _, step, _ = node(stack, GeneralAgent())
    context = context_for(runner, step)
    result = await context.tool_runtime.execute('current_datetime', {'timezone': 'UTC'})
    assert json.loads(result.text)['ok'] is True


@pytest.mark.asyncio
async def test_completed_result_rejects_changed_arguments(stack, monkeypatch):
    bind_catalog(stack, monkeypatch)
    runner, _, step, _ = node(stack, GeneralAgent())
    context = context_for(runner, step)
    await context.tool_runtime.execute('current_datetime', {'timezone': 'UTC'}, operation_key='time')
    with pytest.raises(ToolInvocationError) as conflict:
        await context.tool_runtime.execute('current_datetime', {'timezone': 'Asia/Shanghai'}, operation_key='time')
    assert isinstance(conflict.value.__cause__, ValueError)
    assert str(conflict.value.__cause__) == 'immutable tool operation conflict'

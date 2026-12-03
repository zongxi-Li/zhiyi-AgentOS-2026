import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from agents import SQLiteSession

from app.tools.chat_catalog import ChatToolCatalog
from app.tools.operation_journal import OperationJournal
from app.tools.workspace_context import WorkspaceCodeIndex, project_instructions
from app.tools.contracts import ToolPayload


def binding(root, workspace='workspace'):
    return {'workspaceId': workspace, 'grantId': 'grant', 'resourceId': 'hands',
            'workspaceRoot': str(root), 'rootIdentity': 'fixture'}


def test_workspace_indexes_are_isolated_and_refresh_edits_and_deletions(tmp_path):
    a, b = tmp_path / 'a', tmp_path / 'b'
    a.mkdir()
    b.mkdir()
    (a / 'main.py').write_text('alpha_unique = 1')
    (b / 'main.py').write_text('beta_unique = 1')
    first = WorkspaceCodeIndex(root=a, cache_dir=tmp_path / 'cache-a', validate=lambda: None)
    second = WorkspaceCodeIndex(root=b, cache_dir=tmp_path / 'cache-b', validate=lambda: None)
    assert first.search_code('alpha_unique')
    assert not second.search_code('alpha_unique')
    previous = first.search_code('alpha_unique')[0]['metadata']['fileVersion']
    (a / 'main.py').write_text('changed_unique = 123')
    assert not first.search_code('alpha_unique')
    assert first.search_code('changed_unique')[0]['metadata']['fileVersion'] != previous
    (a / 'main.py').unlink()
    assert not first.search_code('changed_unique')


def test_nested_project_rules_have_scope_and_versions(tmp_path):
    (tmp_path / 'AGENTS.md').write_text('Root instructions')
    nested = tmp_path / 'src'
    nested.mkdir()
    (nested / 'AGENTS.md').write_text('Nested instructions')
    rules = project_instructions(binding(tmp_path), 'src/file.py')
    assert [item['path'] for item in rules] == ['AGENTS.md', 'src/AGENTS.md']
    before = rules[-1]['sha256']
    (nested / 'AGENTS.md').write_text('Changed nested instructions')
    assert project_instructions(binding(tmp_path), 'src/file.py')[-1]['sha256'] != before
    with pytest.raises(PermissionError):
        project_instructions(binding(tmp_path), '../another-project')


@pytest.mark.asyncio
async def test_normal_runtime_freezes_workspace_and_delivers_nested_rules_before_writes(tmp_path):
    from app.tools.runtime import AgentsToolRuntime
    from contracts.local_runtime import LocalRuntimeAuthorizationRef
    a, b = tmp_path / 'a', tmp_path / 'b'
    a.mkdir()
    b.mkdir()
    (a / 'AGENTS.md').write_text('Root A rules')
    (b / 'AGENTS.md').write_text('Root B rules')
    (a / 'src').mkdir()
    (a / 'src/AGENTS.md').write_text('Nested A rules')
    writes = []

    def make(root, name):
        async def execute(tool, arguments, **kwargs):
            writes.append((name, tool))
            return ToolPayload(summary='executed', data={'result': {}})
        return SimpleNamespace(authorization=LocalRuntimeAuthorizationRef(workspaceId=name, grantId='grant'),
            workspace_binding=binding(root, name), validate_workspace=lambda: None, execute=execute)

    first, second = make(a, 'a'), make(b, 'b')
    selected = [first]
    catalog = ChatToolCatalog(local_runtime_executor=first, legacy_terminal_enabled=False,
                              workspace_executor_factory=lambda: selected[0])
    runtime = AgentsToolRuntime(catalog=catalog)
    context_a = runtime._context(session_id='context')
    selected[0] = second
    await context_a.catalog.prepare_session(None)
    assert 'Root A rules' in context_a.catalog.workspace_rules
    response = await context_a.catalog.execute('write_file', {'path': 'src/file.py', 'content': 'x'}, call_id='first')
    assert response.data['operationExecuted'] is False
    assert 'Nested A rules' in response.data['projectInstructions'][0]['content']
    assert not writes
    await context_a.catalog.execute('write_file', {'path': 'src/file.py', 'content': 'x'}, call_id='second')
    assert writes == [('a', 'write_file')]
    context_b = runtime._context(session_id='context')
    await context_b.catalog.prepare_session(None)
    assert 'Root B rules' in context_b.catalog.workspace_rules


def test_durable_intent_survives_restart_and_blocks_duplicate_unknown_side_effects(tmp_path):
    journal = OperationJournal(tmp_path / 'protocol.sqlite3')
    journal.initialize()
    row, created = journal.begin('route', 'call', binding(tmp_path), 'write_file', {'path': 'x'}, 'request')
    assert created
    restarted = OperationJournal(journal.path)
    assert restarted.pending('route')[0]['call_id'] == 'call'
    original, created = restarted.begin('route', 'new-call', binding(tmp_path), 'write_file', {'path': 'x'}, 'request')
    assert not created and original['call_id'] == 'call'
    with pytest.raises(ValueError, match='CHAT_OPERATION_CONFLICT'):
        restarted.begin('route', 'call', binding(tmp_path), 'write_file', {'path': 'different'}, 'request')
    restarted.admitted('route', 'call', 'execution')
    with pytest.raises(ValueError, match='COMMAND_JOB_UNKNOWN'):
        restarted.owned_execution('another-route', 'workspace', 'execution')
    with pytest.raises(ValueError, match='COMMAND_JOB_UNKNOWN'):
        restarted.owned_execution('route', 'another-workspace', 'execution')


@pytest.mark.asyncio
@pytest.mark.parametrize('state', ['COMPLETED', 'CANCELLED'])
async def test_recovery_commits_verified_results_to_sdk_journal_once(tmp_path, state):
    from contracts.local_runtime import LocalRuntimeAuthorizationRef
    queries = []
    executor = SimpleNamespace(
        authorization=LocalRuntimeAuthorizationRef(workspaceId='workspace', grantId='grant'),
        workspace_binding=binding(tmp_path), validate_workspace=lambda: None,
        bind_operation_scope=lambda route: None)

    async def reconcile(call, tool):
        queries.append(call)
        return {'state': state, 'executionId': 'execution', 'result': SimpleNamespace(
            status='completed', output={'receiptChecksum': 'verified', 'bytesWritten': 1}, error=None)}

    executor.reconcile = reconcile
    session = SQLiteSession('route', tmp_path / 'protocol.sqlite3')
    catalog = ChatToolCatalog(local_runtime_executor=executor, legacy_terminal_enabled=False)
    journal = OperationJournal(Path(session.db_path))
    journal.initialize()
    journal.begin('route', 'call', binding(tmp_path), 'write_file', {'path': 'x'}, 'request')
    await catalog.prepare_session(session)
    raw = await session.get_items()
    assert [item['type'] for item in raw] == ['function_call', 'function_call_output']
    assert json.loads(raw[-1]['output'])['ok'] is (state == 'COMPLETED')
    await catalog.prepare_session(session)
    assert len(await session.get_items()) == 2
    assert queries == ['call']
    session.close()


@pytest.mark.asyncio
async def test_recovered_command_output_resets_volatile_cursor_and_keeps_scope(tmp_path):
    from contracts.local_runtime import LocalRuntimeAuthorizationRef
    scopes = []
    executor = SimpleNamespace(
        authorization=LocalRuntimeAuthorizationRef(workspaceId='workspace', grantId='grant'),
        workspace_binding=binding(tmp_path), validate_workspace=lambda: None,
        bind_operation_scope=scopes.append)

    async def reconcile(*args):
        assert scopes[-1] == 'route'
        return {'state': 'COMPLETED', 'executionId': 'execution', 'result': SimpleNamespace(
            status='completed', output={'stdout': 'done', 'exitCode': 0}, error=None)}

    executor.reconcile = reconcile
    session = SQLiteSession('route', tmp_path / 'protocol.sqlite3')
    catalog = ChatToolCatalog(local_runtime_executor=executor, legacy_terminal_enabled=False)
    await catalog.prepare_session(session)
    catalog._journal.begin('route', 'call', binding(tmp_path), 'run_command', {'command': 'test'}, 'request')
    catalog._journal.admitted('route', 'call', 'execution')
    payload = await catalog.execute('get_command_output', {'execution_id': 'execution', 'after': 10})
    assert payload.data['cursorReset'] is True
    assert payload.data['outputCursor'] == 0
    assert payload.data['terminal']['stdout'] == 'done'
    with pytest.raises(ValueError, match='COMMAND_CURSOR_INVALID'):
        await catalog.execute('get_command_output', {'execution_id': 'execution', 'after': -1})
    with pytest.raises(ValueError, match='COMMAND_JOB_UNKNOWN'):
        await catalog.execute('get_command_output', {'execution_id': 'some-other-execution'})
    payload = await catalog.execute('cancel_command', {'execution_id': 'execution'})
    assert payload.data['status'] == 'completed'
    session.close()


@pytest.mark.asyncio
async def test_unknown_recovery_is_never_dispatched_or_recorded_as_success(tmp_path):
    from contracts.local_runtime import LocalRuntimeAuthorizationRef
    executor = SimpleNamespace(
        authorization=LocalRuntimeAuthorizationRef(workspaceId='workspace', grantId='grant'),
        workspace_binding=binding(tmp_path), validate_workspace=lambda: None,
        bind_operation_scope=lambda route: None)

    async def reconcile(*args):
        return {'state': 'UNKNOWN'}

    executor.reconcile = reconcile
    session = SQLiteSession('route', tmp_path / 'protocol.sqlite3')
    journal = OperationJournal(Path(session.db_path))
    journal.initialize()
    journal.begin('route', 'call', binding(tmp_path), 'write_file', {'path': 'x'}, 'request')
    catalog = ChatToolCatalog(local_runtime_executor=executor, legacy_terminal_enabled=False)
    await catalog.prepare_session(session)
    assert [item['type'] for item in await session.get_items()] == ['function_call']
    assert journal.pending('route')[0]['outcome'] is None
    session.close()

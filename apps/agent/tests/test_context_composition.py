"""Context composition: unit partition, tool refs, publication and persistence."""
import json
from types import SimpleNamespace

import httpx
import pytest
from agents.run import ModelInputData
from fastapi import FastAPI

from app.api import chat_compaction
from app.config import settings
from app.context_compaction.composition import (
    COMPOSITION_VERSION, IMAGE_QUOTA, MAX_ENTRIES, build_context_composition,
    classify_tool, item_units, rules_composition, session_composition, tool_label,
)
from app.context_compaction.runtime import TypeScriptInputFilter, _upper_bound
from app.llm import chat_session


def tool_call(call_id, name, arguments):
    return {'type': 'function_call', 'call_id': call_id, 'name': name, 'arguments': json.dumps(arguments)}


def tool_output(call_id, output):
    return {'type': 'function_call_output', 'call_id': call_id, 'output': output}


def items():
    return [
        {'role': 'user', 'content': '检查仓库并按需修复测试'},
        {'type': 'reasoning', 'content': [{'type': 'reasoning_text', 'text': '先读文件再决定'}]},
        tool_call('call_read', 'read_file', {'path': 'src/main.ts'}),
        tool_output('call_read', 'x' * 400),
        tool_call('call_shell', 'run_command', {'command': 'npm test -- --run'}),
        tool_output('call_shell', 'y' * 900),
        tool_call('call_web', 'web_search', {'query': 'node assert API'}),
        tool_output('call_web', 'z' * 300),
        tool_call('call_kernel', 'kernel_file_read', {'file_id': 7}),
        tool_output('call_kernel', 'k' * 120),
        {'role': 'assistant', 'content': [{'type': 'output_text', 'text': '修复完成'}]},
        {'role': 'user', 'content': [
            {'type': 'input_text', 'text': '附件预览'},
            {'type': 'input_image', 'image_url': 'data:image/png;base64,AAAA'},
        ]},
    ]


def sections():
    return [
        ('system', 'You are a careful Coding Agent.'),
        ('workspaceRules', '\nWorkspace project instructions:\nNever commit secrets.'),
        ('toolCatalog', '\nCurrently available tools: read_file, run_command.'),
        ('runtimeNotes', '\nrun_command is available through the managed Local Runtime.'),
        ('runtimeNotes', '\nThe terminal is available only inside the configured workspace.'),
    ]


def tools():
    return [
        {'type': 'function', 'name': 'read_file', 'description': 'Read one file', 'parameters': {'type': 'object'}},
        {'type': 'function', 'name': 'run_command', 'description': 'Run a bounded command', 'parameters': {'type': 'object'}},
    ]


def test_composition_is_an_exact_partition_of_the_input_filter_upper_bound():
    entries = items()
    chunks = sections()
    instructions = ''.join(text for _, text in chunks)
    snapshot = build_context_composition(entries, chunks, tools())

    buckets = {bucket['id']: bucket for bucket in snapshot['session']['buckets']}
    assert snapshot['version'] == COMPOSITION_VERSION
    assert snapshot['unit'] == 'bytes-upper-bound'
    assert sum(bucket['units'] for bucket in buckets.values()) == snapshot['session']['units']
    assert sum(item_units(item) for item in entries) == snapshot['session']['units']
    # Images are charged the same fixed quota as `_upper_bound`.
    assert buckets['images']['units'] == IMAGE_QUOTA
    assert buckets['images']['items'] == 1
    assert (snapshot['session']['units'] + snapshot['rules']['units'] + 64
            == _upper_bound(entries, instructions, tools()))


def test_tool_buckets_keep_call_refs_and_short_labels():
    snapshot = build_context_composition(items(), sections(), tools(), tool_names={'kernel_file_read': 'kernel.file.read'})
    buckets = {bucket['id']: bucket for bucket in snapshot['session']['buckets']}

    units = [bucket['units'] for bucket in snapshot['session']['buckets']]
    assert units == sorted(units, reverse=True)
    ids = [bucket['id'] for bucket in snapshot['session']['buckets']]
    assert {'terminal', 'files', 'otherTools', 'reasoning', 'images', 'messages'} <= set(ids)
    terminal = buckets['terminal']
    assert terminal['items'] == 1
    shell = terminal['entries'][0]
    assert shell['ref'] == {'kind': 'tool', 'callId': 'call_shell', 'toolName': 'run_command'}
    assert shell['label'] == 'npm test -- --run'
    assert shell['units'] > 900  # call arguments plus output, in wire bytes

    files = buckets['files']
    by_call = {entry['ref']['callId']: entry for entry in files['entries']}
    assert set(by_call) == {'call_read', 'call_kernel'}
    assert by_call['call_read']['label'] == 'src/main.ts'
    assert by_call['call_read']['ref']['toolName'] == 'read_file'
    # Kernel tools report their SDK name in the journal and display name in the ref.
    assert by_call['call_kernel']['ref']['toolName'] == 'kernel.file.read'

    other = buckets['otherTools']
    assert other['entries'][0]['ref'] == {'kind': 'tool', 'callId': 'call_web', 'toolName': 'web_search'}
    assert other['entries'][0]['label'] == 'node assert API'


def test_non_tool_buckets_aggregate_without_copying_message_bodies():
    snapshot = build_context_composition(items(), sections(), tools())
    buckets = {bucket['id']: bucket for bucket in snapshot['session']['buckets']}

    assert [entry['label'] for entry in buckets['reasoning']['entries']] == ['思考']
    assert buckets['reasoning']['entries'][0].get('count', 1) >= 1
    assert 'ref' not in buckets['reasoning']['entries'][0]
    assert buckets['images']['entries'][0]['label'] == '图片'
    assert buckets['images']['entries'][0].get('count', 1) == 1

    messages = buckets['messages']
    assert messages['items'] == 3
    labels = [entry['label'] for entry in messages['entries']]
    assert '检查仓库并按需修复测试' in labels
    assert '附件预览' in labels or '用户消息' in labels
    assert all('ref' not in entry for entry in messages['entries'])
    assert all(len(entry['label']) <= 60 for entry in messages['entries'])


def test_compaction_checkpoints_get_their_own_bucket():
    from app.context_compaction.protocol import FRAME, FIELDS
    summary = {key: [] for key in FIELDS}
    summary['facts'] = ['Keep REST']
    checkpoint = FRAME + json.dumps({'summary': summary, 'source_references': []})
    snapshot = session_composition([{'role': 'user', 'content': checkpoint}, {'role': 'user', 'content': 'next'}])
    buckets = {bucket['id']: bucket for bucket in snapshot['buckets']}
    assert buckets['compaction']['entries'][0]['label'] == '历史摘要'
    assert buckets['messages']['items'] == 1


def test_entries_are_bounded_but_units_stay_complete():
    many = []
    for index in range(MAX_ENTRIES * 2):
        many.append(tool_call(f'call_{index}', 'run_command', {'command': f'echo {index} ' + 'x' * (index % 7)}))
        many.append(tool_output(f'call_{index}', 'y' * (index * 3)))
    snapshot = session_composition(many)
    terminal = snapshot['buckets'][0]
    assert terminal['id'] == 'terminal'
    assert terminal['items'] == MAX_ENTRIES * 2
    assert len(terminal['entries']) == MAX_ENTRIES
    assert terminal['units'] == sum(item_units(item) for item in many)
    assert terminal['entries'][0]['units'] >= terminal['entries'][-1]['units']


def test_tool_classification_and_labels():
    assert classify_tool('read_file') == 'files'
    assert classify_tool('patch_file') == 'files'
    assert classify_tool('kernel.file.read') == 'files'
    assert classify_tool('kernel_fs_list') == 'files'
    assert classify_tool('run_command') == 'terminal'
    assert classify_tool('terminal') == 'terminal'
    assert classify_tool('kernel.shell.run') == 'terminal'
    assert classify_tool('web_search') == 'otherTools'
    assert classify_tool('') == 'otherTools'
    assert tool_label('write_file', {'file_path': 'a/b.ts'}) == 'a/b.ts'
    assert tool_label('read_file', '{bad json') == 'read_file'
    assert tool_label('run_command', {'command': '  echo   hi  '}) == 'echo hi'


def test_rules_sections_merge_and_include_tool_schemas():
    rules = rules_composition(sections(), tools())
    ids = [section['id'] for section in rules['sections']]
    assert ids == ['system', 'workspaceRules', 'toolCatalog', 'runtimeNotes', 'tools']
    merged = {section['id']: section for section in rules['sections']}
    assert merged['runtimeNotes']['units'] == len(
        '\nrun_command is available through the managed Local Runtime.'
        '\nThe terminal is available only inside the configured workspace.'.encode('utf8'))
    assert merged['tools']['count'] == 2
    assert rules['units'] == sum(section['units'] for section in rules['sections'])
    assert rules_composition([], [])


@pytest.fixture
def journal(tmp_path, monkeypatch):
    monkeypatch.setattr(chat_session, 'APP_DATA_DIR', tmp_path)
    user = SimpleNamespace(user_id='owner', tenant_id='tenant')
    monkeypatch.setattr(chat_session, 'current_trusted_user', lambda: user)
    monkeypatch.setattr(settings, 'OSCODE_CONTEXT_COMPACTION_MODELS', {})
    return user


def open_session(history=None):
    return chat_session.open_chat_session('ctx-compose', 'mock', 'https://mock.test', None, history)


def hook(target, notify=None, **overrides):
    values = dict(context_id='ctx-compose', model='mock', base_url='https://mock.test', api_key='unused',
        budget={'contextWindow': 100000, 'outputReserve': 1000, 'safetyMargin': 500},
        config={'retainTurns': 1, 'retainRatio': 0, 'maxSummaryCalls': 2},
        tools=tools(), session=target, notify=notify,
        instruction_sections=sections())
    values.update(overrides)
    return TypeScriptInputFilter(**values)


async def test_filter_publishes_composition_and_persists_it_for_readonly_reads(journal):
    raw = [{'role': 'user', 'content': 'hello'}]
    events = []
    async with open_session(raw) as target:
        data = await target.get_items()
        projection = hook(target, notify=lambda name, payload: events.append((name, payload)))
        try:
            await projection.project(ModelInputData(input=data, instructions='You are a careful Coding Agent.'))
            ready = [payload for name, payload in events if name == 'model_phase' and payload.get('phase') == 'context_ready']
            assert ready and ready[-1]['contextComposition'] == projection.context_composition
            snapshot = ready[-1]['contextComposition']
            assert snapshot['session']['buckets'][0]['entries'][0]['label'] == 'hello'
            assert [section['id'] for section in snapshot['rules']['sections']] == [
                'system', 'workspaceRules', 'toolCatalog', 'runtimeNotes', 'tools']
        finally:
            await projection.close()
        stored = await chat_session.read_context_composition('ctx-compose', 'mock', 'https://mock.test', None)
        assert stored == projection.context_composition
        assert (await chat_session.read_context_usage('ctx-compose', 'mock', 'https://mock.test', None))['measurement'] == 'unknown'


async def test_restored_session_reads_composition_back_from_the_projection_row(journal):
    raw = [{'role': 'user', 'content': 'first'}, {'role': 'assistant', 'content': 'answer'}]
    async with open_session(raw) as target:
        data = await target.get_items()
        projection = hook(target)
        try:
            await projection.project(ModelInputData(input=data, instructions='rules'))
        finally:
            await projection.close()
    async with open_session([]) as restored:
        view = await restored.get_items()
        assert view  # balanced view still reads the journal as before
        assert restored.last_view.metadata['contextComposition']['session']['units'] > 0
        assert restored.last_view.metadata['contextComposition']['rules']['units'] > 0


async def test_stale_journal_branch_does_not_reuse_the_old_composition(journal):
    import sqlite3
    async with open_session([{'role': 'user', 'content': 'first'}]) as target:
        data = await target.get_items()
        projection = hook(target)
        try:
            await projection.project(ModelInputData(input=data, instructions='rules'))
        finally:
            await projection.close()
        with sqlite3.connect(target.db_path) as db:
            db.execute('UPDATE agent_messages SET message_data=? WHERE session_id=? AND id=(SELECT min(id) FROM agent_messages WHERE session_id=?)',
                (json.dumps({'role': 'user', 'content': 'edited branch'}), target.session_id, target.session_id))
        assert await chat_session.read_context_composition('ctx-compose', 'mock', 'https://mock.test', None) is None
        await target.get_items()
        assert 'contextComposition' not in target.last_view.metadata


async def test_context_usage_http_returns_the_published_composition(journal, monkeypatch):
    raw = [{'role': 'user', 'content': 'hello'}]
    async with open_session(raw) as target:
        data = await target.get_items()
        projection = hook(target)
        try:
            await projection.project(ModelInputData(input=data, instructions='rules'))
        finally:
            await projection.close()
    app = FastAPI()
    app.include_router(chat_compaction.router, prefix='/ai')
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
        response = await client.get('/ai/chat/context/usage', params={
            'context_id': 'ctx-compose', 'model': 'mock', 'base_url': 'https://mock.test'})
    assert response.status_code == 200
    body = response.json()
    assert body['contextUsage']['measurement'] == 'unknown'
    assert body['contextComposition']['version'] == COMPOSITION_VERSION
    assert body['contextComposition']['session']['units'] > 0


async def test_agent_assembly_records_sections_that_partition_the_fixed_allowance():
    from app.context_compaction.composition import rules_composition
    from app.context_compaction.runtime import model_input_tools
    from app.tools.chat_catalog import ChatToolCatalog
    from app.tools.runtime import AgentsToolRuntime
    runtime = AgentsToolRuntime(ChatToolCatalog(), allowed_tools=['read_file', 'run_command', 'web_search'])
    context = runtime._context(None, session_id='ctx-assembly')
    agent, client, metadata = runtime._build_agent(
        context, model='deepseek-chat', base_url='https://example.com/v1', api_key='test-key',
        require_evidence=True, thinking_mode='disabled')
    try:
        sections = metadata.pop('_instructionSections')
        assert ''.join(text for _, text in sections) == agent.instructions
        ids = [section for section, _ in sections]
        assert ids[0] == 'system' and 'toolCatalog' in ids and 'runtimeNotes' in ids
        rules = rules_composition(sections, model_input_tools(agent))
        assert rules['units'] == metadata['contextFixedTokens'] - 64
        assert [entry['id'] for entry in rules['sections']][-1] == 'tools'
        assert rules['sections'][-1]['count'] == len(model_input_tools(agent)) > 0
        assert '_instructionSections' not in metadata
    finally:
        await client.close()


def test_provider_usage_event_carries_per_call_cache_read():
    from app.llm.observable_chat_model import ObservableChatModel
    from openai import AsyncOpenAI
    model = ObservableChatModel(model='mock', openai_client=AsyncOpenAI(api_key='test', base_url='http://127.0.0.1:9'))
    progress, observed = [], []
    model.on_progress = lambda name, payload: progress.append((name, payload))
    model.on_usage = lambda usage: observed.append(usage) or None
    model.request_number = 2
    model.attempt_id = 'attempt_a'
    model.cache_tokens = [None, None]
    model.record_usage(SimpleNamespace(prompt_tokens=200, completion_tokens=10,
        prompt_tokens_details=SimpleNamespace(cached_tokens=150)))
    name, payload = progress[-1]
    assert name == 'model_context'
    assert payload['contextMeasurement'] == 'provider-usage'
    assert payload['cacheReadTokens'] == 150
    assert payload['attemptId'] == 'attempt_a' and payload['turn'] == 2
    assert observed[-1].cache_read_tokens == 150 and observed[-1].cache_read_reported is True
    assert model.cache_tokens == [None, 150]

    # Missing provider statistics stay unknown: no fabricated zero cache read.
    model.request_number = 3
    model.attempt_id = 'attempt_b'
    model.cache_tokens.append(None)
    model.record_usage(SimpleNamespace(prompt_tokens=300, completion_tokens=5))
    name, payload = progress[-1]
    assert 'cacheReadTokens' not in payload
    assert observed[-1].cache_read_tokens is None and observed[-1].cache_read_reported is False
    assert model.cache_tokens == [None, 150, None]

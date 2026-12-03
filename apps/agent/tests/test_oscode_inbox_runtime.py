from types import SimpleNamespace
import json
import pytest
from agents import SQLiteSession
from app.llm import chat_session
from app.llm.inbox import runtime
from app.llm.inbox.store import InboxConflict


@pytest.fixture
def environment(tmp_path, monkeypatch):
    from app.ai_engine import model_runtime
    monkeypatch.setattr(model_runtime, 'resolve_system_runtime_config', lambda model='': (model or 'test', 'https://test.invalid/v1', 'not-persisted'))
    monkeypatch.setattr(chat_session, 'APP_DATA_DIR', tmp_path)
    monkeypatch.setattr(chat_session, 'current_trusted_user', lambda: SimpleNamespace(user_id='user',tenant_id='tenant'))
    runtime.active.clear()
    yield
    runtime.active.clear()


class Projection:
    async def __call__(self, call):
        return call.model_data
    async def close(self):
        pass


def make_filter():
    binding={'workspaceId':'workspace','rootIdentity':'root'}
    context=SimpleNamespace(session_id='context',request_id='execution',catalog=SimpleNamespace(_binding=lambda: binding))
    session=SQLiteSession(runtime.scope_for('context') + ':model',chat_session.APP_DATA_DIR/'oscode_sessions.sqlite3')
    return runtime.InboxInputFilter(Projection(),context,session), session, binding


@pytest.mark.asyncio
async def test_guide_is_durable_and_visible_at_safe_boundary_without_repeating_tools(environment):
    from agents.run import ModelInputData
    adapter,session,binding=make_filter()
    try:
        adapter.store.submit(adapter.scope,'guide',delivery='next-step',target='execution',text='focus on tests',workspace=binding)
        source=[{'type':'function_call','call_id':'call','name':'read_file','arguments':'{}'}]
        with pytest.raises(RuntimeError,match='INBOX_UNSETTLED_TOOL_BATCH'):
            await adapter(SimpleNamespace(model_data=ModelInputData(input=source,instructions='system')))
        assert adapter.store.snapshot(adapter.scope)['items'][0]['state']=='queued'
        source.append({'type':'function_call_output','call_id':'call','output':'evidence'})
        data=await adapter(SimpleNamespace(model_data=ModelInputData(input=source,instructions='system')))
        assert len(data.input)==3 and data.input[-1]['content'].endswith('focus on tests')
        assert adapter.store.snapshot(adapter.scope)['items']==[]
        next_data=await adapter(SimpleNamespace(model_data=ModelInputData(input=source+[{'role':'assistant','content':'next'}],instructions='system')))
        assert sum(item.get('role')=='user' for item in next_data.input)==1
        assert len(await session.get_items())==1
    finally:
        await adapter.close();session.close()


@pytest.mark.asyncio
async def test_late_guidance_is_followup_and_failure_pauses_queue(environment):
    adapter,session,binding=make_filter()
    adapter.store.submit(adapter.scope,'late',delivery='next-step',target='execution',text='new requirement',workspace=binding)
    adapter.interrupted=True
    await adapter.close()
    snapshot=adapter.store.snapshot(adapter.scope)
    assert snapshot['held'] and snapshot['items'][0]['delivery']=='next-turn'
    assert adapter.scope not in runtime.active
    session.close()


@pytest.mark.asyncio
async def test_api_reconciles_guide_journal_write_before_lost_ack(environment,monkeypatch):
    from app.api import chat_inbox as api
    adapter,session,binding=make_filter()
    monkeypatch.setattr(api,'get_chat_tool_runtime',lambda:SimpleNamespace(catalog=SimpleNamespace(bind_workspace=lambda:adapter.context.catalog)))
    adapter.store.submit(adapter.scope,'guide',delivery='next-step',target='execution',text='confirmed',workspace=binding)
    adapter.store.claim(adapter.scope,owner='execution',delivery='next-step',target='execution',workspace=binding)
    await session.add_items([{'role':'user','content':'[OScode guidance guide]\nconfirmed'}])
    runtime.active.clear()  # Simulated process loss, not an HTTP disconnect.
    snapshot=api.control(api.InboxRequest(context_id='context'))
    assert snapshot['items']==[] and snapshot['held']
    session.close()


def test_api_never_accepts_browser_workspace_authority_and_rejects_guidance_without_execution(environment,monkeypatch):
    from app.api import chat_inbox as api
    binding={'workspaceId':'workspace','rootIdentity':'root'}
    monkeypatch.setattr(api,'get_chat_tool_runtime',lambda:SimpleNamespace(catalog=SimpleNamespace(bind_workspace=lambda:SimpleNamespace(_binding=lambda:binding))))
    with pytest.raises(InboxConflict,match='INBOX_NO_ACTIVE_EXECUTION'):
        api.control(api.InboxRequest(context_id='context',action='submit',delivery='next-step',command_id='guide',text='hello'))
    result=api.control(api.InboxRequest(context_id='context',action='submit',command_id='queue',text='hello'))
    assert result['items'][0]['workspace']==binding
    with pytest.raises(ValueError,match='INBOX_SETTINGS_INVALID'):
        api.control(api.InboxRequest(context_id='context',action='submit',command_id='secret',text='hello',settings={'apiKey':'secret'}))

@pytest.mark.asyncio
async def test_real_sdk_loop_delivers_after_tool_results_and_restores_balanced_history(environment):
    import httpx
    from openai import AsyncOpenAI
    from agents import Agent, Runner, RunConfig, OpenAIChatCompletionsModel, function_tool
    requests=[]
    adapter,session,binding=make_filter()
    async def provider(request):
        messages=json.loads(request.content)['messages'];requests.append(messages)
        if len(requests)==1:
            message={'role':'assistant','content':None,'tool_calls':[{'id':'call','type':'function','function':{'name':'inspect_file','arguments':'{}'}}]}
            reason='tool_calls'
        else:
            message={'role':'assistant','content':'guided answer'};reason='stop'
        return httpx.Response(200,json={'id':'response','object':'chat.completion','created':0,'model':'test',
            'choices':[{'index':0,'message':message,'finish_reason':reason}],
            'usage':{'prompt_tokens':10,'completion_tokens':3,'total_tokens':13}})
    @function_tool
    async def inspect_file()->str:
        adapter.store.submit(adapter.scope,'during-tool',delivery='next-step',target='execution',text='please focus on tests',workspace=binding)
        return 'confirmed file evidence'
    client=AsyncOpenAI(api_key='offline',http_client=httpx.AsyncClient(transport=httpx.MockTransport(provider)))
    try:
        agent=Agent(name='test',model=OpenAIChatCompletionsModel(model='test',openai_client=client),tools=[inspect_file])
        result=await Runner.run(agent,'inspect',session=session,run_config=RunConfig(tracing_disabled=True,call_model_input_filter=adapter))
        assert result.final_output=='guided answer'
        assert len(requests)==2
        roles=[item['role'] for item in requests[-1]]
        assert roles[-2:]==['tool','user']
        assert 'please focus on tests' in str(requests[-1][-1])
        raw=await session.get_items()
        assert sum('[OScode guidance during-tool]' in str(item) for item in raw)==1
        calls=[i for i,item in enumerate(raw) if item.get('type')=='function_call']
        outputs=[i for i,item in enumerate(raw) if item.get('type')=='function_call_output']
        guide=next(i for i,item in enumerate(raw) if '[OScode guidance during-tool]' in str(item))
        assert calls[0]<outputs[0]<guide
    finally:
        await adapter.close();await client.close();session.close()


def test_queue_uses_server_profile_reference_without_persisting_credentials(environment,monkeypatch):
    from app.api import chat_inbox as api
    result=api.queue_settings({'model':'test','baseUrl':'https://test.invalid/v1'})
    assert result['profileRef']=='environment'
    assert 'not-persisted' not in json.dumps(result)
    with pytest.raises(ValueError,match='INBOX_MODEL_NOT_SERVER_CONFIGURED'):
        api.queue_settings({'baseUrl':'https://different.invalid/v1'})

@pytest.mark.asyncio
async def test_lost_submit_ack_can_be_retried_after_execution_ends(environment,monkeypatch):
    from app.api import chat_inbox as api
    adapter,session,binding=make_filter()
    monkeypatch.setattr(api,'get_chat_tool_runtime',lambda:SimpleNamespace(catalog=SimpleNamespace(bind_workspace=lambda:adapter.context.catalog)))
    request=api.InboxRequest(context_id='context',action='submit',command_id='stable',delivery='next-step',execution='execution',text='keep this instruction')
    api.control(request)
    adapter.interrupted=True
    await adapter.close()
    restored=api.control(request)
    assert restored['held'] and len(restored['items'])==1
    assert restored['items'][0]['delivery']=='next-turn'
    with pytest.raises(InboxConflict,match='INBOX_COMMAND_CONFLICT'):
        api.control(request.model_copy(update={'text':'different instruction'}))
    session.close()

@pytest.mark.asyncio
async def test_guidance_rejects_stale_execution_identity(environment,monkeypatch):
    from app.api import chat_inbox as api
    adapter,session,binding=make_filter()
    monkeypatch.setattr(api,'get_chat_tool_runtime',lambda:SimpleNamespace(catalog=SimpleNamespace(bind_workspace=lambda:adapter.context.catalog)))
    with pytest.raises(InboxConflict,match='INBOX_EXECUTION_CHANGED'):
        api.control(api.InboxRequest(context_id='context',action='submit',command_id='stale',
            delivery='next-step',execution='old-execution',text='do not steer the new task'))
    assert adapter.store.snapshot(adapter.scope)['items']==[]
    await adapter.close();session.close()

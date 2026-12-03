"""Authenticated inbox controls; workspace authority is resolved on the server."""
import asyncio
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from app.llm.inbox.runtime import active, database, scope_for
from app.tools import get_chat_tool_runtime
from app.llm.inbox.store import InboxConflict

router = APIRouter()

class InboxRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    context_id: str = Field(min_length=1, max_length=100)
    action: Literal['list', 'submit', 'remove', 'hold', 'resume', 'claim', 'ack'] = 'list'
    command_id: str = Field(default='', max_length=200)
    text: str = Field(default='', max_length=200000)
    delivery: Literal['next-step', 'next-turn'] = 'next-turn'
    revision: int | None = None
    execution: str | None = Field(default=None, max_length=220)
    settings: dict = Field(default_factory=dict)


def queue_settings(values):
    from app.llm.profiles import get_profile_store, resolve_active_profile
    from app.ai_engine.model_runtime import resolve_system_runtime_config
    requested_base = str(values.get('baseUrl') or '').rstrip('/')
    profiles = get_profile_store().list_profiles()
    profile = next((item for item in profiles if requested_base and item.base_url.rstrip('/') == requested_base and item.is_usable()), None)
    if not requested_base:
        profile = resolve_active_profile()
    result = dict(values)
    if profile is not None:
        result.update(profileRef='stored:' + profile.name, baseUrl=profile.base_url,
                      model=values.get('model') or profile.model)
    else:
        model, base, _ = resolve_system_runtime_config(str(values.get('model') or ''))
        if requested_base and requested_base != base.rstrip('/'):
            raise ValueError('INBOX_MODEL_NOT_SERVER_CONFIGURED')
        result.update(profileRef='environment', baseUrl=base, model=model)
    return result


def control(request):
    scope = scope_for(request.context_id)
    store = database()
    snapshot = store.snapshot(scope)
    live = active.get(scope)
    # Recover only when no SDK route for this conversation owns a live lease.
    from app.llm import chat_session
    if not live and not any(key.startswith(scope + ':') for key in chat_session._active):
        owners = {row['target'] for row in snapshot['items'] if row['delivery'] == 'next-step'}
        for owner in owners:
            # A claimed guide may already be durable despite a lost ACK. Reconcile
            # its marker from the raw journal before returning unconsumed work.
            with store.database.connect() as db:
                exists = db.execute("SELECT 1 FROM sqlite_master WHERE name='agent_messages'").fetchone()
                for row in snapshot['items']:
                    if exists and row['target'] == owner and row['state'] == 'claimed':
                        marker = '[OScode guidance ' + row['command_id'] + ']\\n'
                        found = db.execute('SELECT 1 FROM agent_messages WHERE session_id LIKE ? AND message_data LIKE ? LIMIT 1',
                                           (scope + ':%', '%' + marker + '%')).fetchone()
                        if found:
                            store.acknowledge(scope, row['command_id'], owner)
            store.recover_owner(scope, owner)
        snapshot = store.snapshot(scope)
    if request.action == 'list':
        return {**snapshot, 'active': bool(live), 'execution': live['owner'] if live else None}
    if request.action == 'submit':
        existing = store.submitted(scope, request.command_id)
        if existing is not None:
            if (existing['text'] != request.text or existing.get('submittedDelivery') != request.delivery
                    or existing.get('submittedSettings') != request.settings
                    or request.delivery == 'next-step' and existing.get('submittedTarget') != request.execution):
                raise InboxConflict('INBOX_COMMAND_CONFLICT')
            return snapshot
    if request.action in ('remove', 'hold', 'resume'):
        if request.revision is None:
            raise ValueError('INBOX_REVISION_REQUIRED')
        if request.action == 'remove':
            store.remove(scope, request.command_id, request.revision)
        else:
            store.hold(scope, request.action == 'hold', request.revision)
        return store.snapshot(scope)
    catalog = get_chat_tool_runtime().catalog.bind_workspace()
    binding = catalog._binding()
    if request.action == 'submit':
        if request.delivery == 'next-step' and not live:
            raise InboxConflict('INBOX_NO_ACTIVE_EXECUTION')
        if request.delivery == 'next-step' and request.execution != live['owner']:
            raise InboxConflict('INBOX_EXECUTION_CHANGED')
        if live and live['workspace'] != binding:
            raise InboxConflict('INBOX_WORKSPACE_CHANGED')
        allowed = {'model', 'baseUrl', 'thinkingMode', 'reasoningEffort', 'approvalMode', 'toolMode'}
        if set(request.settings) - allowed or any(not isinstance(value, str) or len(value) > 2000 for value in request.settings.values()):
            raise ValueError('INBOX_SETTINGS_INVALID')
        store.submit(scope, request.command_id, delivery=request.delivery, text=request.text,
            workspace=binding, target=live['owner'] if request.delivery == 'next-step' else None,
            settings=queue_settings(request.settings), submitted_settings=request.settings)
    elif request.action == 'claim':
        if live or any(key.startswith(scope + ':') for key in chat_session._active):
            return {'items': []}
        pending = snapshot['items']
        if snapshot['held'] or not pending:
            return {'items': []}
        row = pending[0]
        if row['workspace'] != binding:
            raise InboxConflict('INBOX_WORKSPACE_CHANGED')
        # Gateway uses this stable identity for prepareChat idempotency, including
        # recovery after preparation succeeded but its acknowledgement was lost.
        if row['state'] == 'claimed':
            return {'items': [row]}
        return {'items': store.claim(scope, owner='queue:' + row['command_id'],
            delivery='next-turn', workspace=binding)}
    elif request.action == 'ack':
        store.acknowledge(scope, request.command_id, 'queue:' + request.command_id)
    return store.snapshot(scope)


@router.post('/chat/inbox')
async def inbox_control(request: InboxRequest):
    try:
        return await asyncio.to_thread(control, request)
    except PermissionError as error:
        raise HTTPException(403, detail={'code': str(error)}) from error
    except InboxConflict as error:
        raise HTTPException(409, detail={'code': str(error)}) from error
    except ValueError as error:
        raise HTTPException(422, detail={'code': str(error)}) from error

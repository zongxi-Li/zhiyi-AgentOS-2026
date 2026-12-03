"""Adapters for the existing SDK loop. Inbox state remains in the protocol database."""
import asyncio
import threading
from types import SimpleNamespace

from app.llm import chat_session
from app.llm.inbox.store import ConversationInbox

active = {}
_initialized = set()
_initialization_lock = threading.Lock()


def database():
    store = ConversationInbox(chat_session.APP_DATA_DIR / 'oscode_sessions.sqlite3')
    with _initialization_lock:
        store.initialize()
        path = str(store.database.path)
        if path not in _initialized:
            with store.database.connect() as db:
                db.execute("""UPDATE oscode_inbox_state SET held=1,revision=revision+1
                    WHERE scope IN (SELECT scope FROM oscode_inbox WHERE state IN ('queued','claimed'))""")
            _initialized.add(path)
    return store


def scope_for(context_id):
    scope = chat_session.conversation_scope(context_id)
    if not scope or not context_id:
        raise PermissionError('INBOX_AUTHENTICATION_REQUIRED')
    return scope


class InboxInputFilter:
    def __init__(self, projection, context, session):
        self.projection, self.context, self.session = projection, context, session
        self.scope = scope_for(context.session_id)
        self.owner = context.request_id or session.session_id
        self.binding = context.catalog._binding()
        self.store = database()
        self.insertions = []
        active[self.scope] = {'owner': self.owner, 'workspace': self.binding}

    def __getattr__(self, name):
        return getattr(self.projection, name)

    async def __call__(self, call):
        from agents.run import ModelInputData
        source = list(call.model_data.input)
        calls = {item.get('call_id') for item in source if item.get('type') == 'function_call'}
        outputs = {item.get('call_id') for item in source if item.get('type') == 'function_call_output'}
        if calls - outputs:
            raise RuntimeError('INBOX_UNSETTLED_TOOL_BATCH')
        self.context.catalog._binding()  # Grant may have been revoked while waiting.
        items = await asyncio.to_thread(self.store.claim, self.scope, owner=self.owner,
            delivery='next-step', target=self.owner, workspace=self.binding)
        if items:
            messages = []
            for item in items:
                marker = '[OScode guidance ' + item['command_id'] + ']\n'
                message = {'role': 'user', 'content': marker + item['text']}
                # Delivery is written before ACK. The marker also allows restart
                # reconciliation without re-dispatching any tool operation.
                await self.session.add_items([message])
                await asyncio.to_thread(self.store.acknowledge, self.scope, item['command_id'], self.owner)
                messages.append(message)
            self.insertions.append((len(source), messages))
        for position, messages in reversed(self.insertions):
            source[position:position] = messages
        wrapped = SimpleNamespace(model_data=ModelInputData(input=source, instructions=call.model_data.instructions))
        return await self.projection(wrapped)

    async def close(self):
        try:
            if active.get(self.scope, {}).get('owner') == self.owner:
                active.pop(self.scope, None)
            await asyncio.to_thread(self.store.finish, self.scope, self.owner, stopped=getattr(self, 'interrupted', False))
        finally:
            await self.projection.close()

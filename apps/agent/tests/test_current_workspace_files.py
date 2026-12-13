"""The Chat file explorer reads the user's selected workspace, never a caller-chosen root."""
import base64
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.local_workspace import create_router
from app.security.internal_auth import TrustedUserContext, _trusted_user_context
from contracts.local_runtime import LocalRuntimeAuthorizationRef

PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 16
BASE = '/ai/agentos/v2/workspaces/current'
ACTOR = TrustedUserContext(user_id='owner', subject='owner', role='operator', tenant_id='tenant')


class Runtime:
    """Selected-grant composition with a recording Local Runtime client."""

    def __init__(self, *, selected=True, revoking=False, missing=False, startup=False, configured=True):
        self.authorization = LocalRuntimeAuthorizationRef(grantId='grant', workspaceId='workspace')
        self.calls = []
        self.answers = {}

        def resolve_current(actor):
            if revoking:
                raise PermissionError('Workspace grant is revoked')
            if missing:
                raise FileNotFoundError('the trusted directory was removed')
            return self.authorization if selected and actor.user_id == 'owner' else None

        self.workspace_authority = None if startup else SimpleNamespace(resolve_current=resolve_current)
        self.local_runtime_authorization = self.authorization if startup or not configured else None
        self.local_runtime_resource = SimpleNamespace(profile=SimpleNamespace(runtime_id='hands'))
        if not configured:
            return
        owner = self

        class Client:
            async def workspace_root(self, authorization):
                return 'C:/selected'

            async def execute(self, invocation, **kwargs):
                owner.calls.append((invocation, kwargs))
                answer = owner.answers.get((invocation.capability_id, invocation.input.get('path')))
                if isinstance(answer, Exception):
                    raise answer
                return answer or completed({'entries': []} if invocation.capability_id == 'fs.list' else {})

        self.local_runtime_client = Client()


def client_for(runtime):
    app = FastAPI()
    app.include_router(create_router(runtime), prefix='/ai')
    return AsyncClient(transport=ASGITransport(app=app), base_url='http://test')


def completed(output):
    return SimpleNamespace(status='completed', output=output, error=None)


@pytest.fixture
def actor():
    token = _trusted_user_context.set(ACTOR)
    try:
        yield
    finally:
        _trusted_user_context.reset(token)


async def test_listing_reads_the_selected_grant_and_derives_child_paths(actor):
    runtime = Runtime()
    runtime.answers[('fs.list', 'docs')] = completed({'entries': [
        {'name': 'note.md', 'type': 'file'}, {'name': 'sub', 'type': 'directory'},
        {'name': '../escape', 'type': 'file'}, {'name': 'C:\\Windows', 'type': 'directory'},
        {'name': 'streams', 'type': 'symlink'},
    ]})
    async with client_for(runtime) as client:
        response = await client.get(BASE + '/files', params={'path': 'docs'})
        repeated = await client.get(BASE + '/files', params={'path': 'docs'})
        unaliased = await client.get('/ai/local-workspace/files')
    assert response.status_code == 200, response.text
    assert response.json() == {'workspaceRoot': 'C:/selected', 'path': 'docs', 'entries': [
        {'name': 'note.md', 'type': 'file', 'path': 'docs/note.md'},
        {'name': 'sub', 'type': 'directory', 'path': 'docs/sub'},
    ]}
    assert unaliased.status_code == 200
    invocation, options = runtime.calls[0]
    assert invocation.capability_id == 'fs.list' and invocation.input == {'path': 'docs'}
    assert options['authorization'] is runtime.authorization
    assert options['resource_id'] == 'hands'
    # Every browse is a fresh invocation: a retried read can never replay an older listing.
    assert len({call[0].invocation_id for call in runtime.calls}) == len(runtime.calls) == 3


async def test_unauthenticated_and_unselected_requests_never_reach_the_runtime():
    for runtime in (Runtime(), Runtime(selected=False)):
        async with client_for(runtime) as client:
            response = await client.get(BASE + '/files')
            preview = await client.get(BASE + '/file', params={'path': 'note.md'})
        assert (response.status_code, preview.status_code) == (401, 401)
    runtime = Runtime(selected=False)
    with _trusted_user_context.set(ACTOR):
        async with client_for(runtime) as client:
            response = await client.get(BASE + '/files')
            preview = await client.get(BASE + '/file', params={'path': 'note.md'})
    assert (response.status_code, preview.status_code) == (409, 409)
    assert response.json()['detail'] == 'Select a directory before browsing workspace files'
    assert runtime.calls == []


@pytest.mark.parametrize('path', ['../outside', 'C:/Windows', '/etc', 'docs/../../etc'])
async def test_paths_outside_the_workspace_are_rejected_before_the_runtime(actor, path):
    runtime = Runtime()
    async with client_for(runtime) as client:
        listing = await client.get(BASE + '/files', params={'path': path})
        preview = await client.get(BASE + '/file', params={'path': path})
    assert (listing.status_code, preview.status_code) == (400, 400)
    assert runtime.calls == []


async def test_revoked_grants_and_runtime_failures_keep_their_status(actor):
    runtime = Runtime(revoking=True)
    async with client_for(runtime) as client:
        response = await client.get(BASE + '/files')
    assert response.status_code == 403
    assert runtime.calls == []

    runtime = Runtime()
    runtime.answers[('fs.list', '.')] = SimpleNamespace(status='failed', output=None, error=SimpleNamespace(code='PATH_NOT_FOUND'))
    runtime.answers[('fs.read', 'gone.txt')] = SimpleNamespace(status='failed', output=None, error=SimpleNamespace(code='GRANT_EXPIRED'))
    runtime.answers[('fs.read', 'offline.txt')] = ConnectionError('hands unreachable')
    runtime.answers[('fs.read', 'odd.txt')] = completed(['not', 'an', 'object'])
    async with client_for(runtime) as client:
        missing = await client.get(BASE + '/files')
        denied = await client.get(BASE + '/file', params={'path': 'gone.txt'})
        offline = await client.get(BASE + '/file', params={'path': 'offline.txt'})
        odd = await client.get(BASE + '/file', params={'path': 'odd.txt'})
    assert [item.status_code for item in (missing, denied, offline, odd)] == [404, 403, 503, 502]
    assert 'hands unreachable' not in offline.text


async def test_a_deleted_trusted_directory_asks_for_a_new_selection(actor):
    runtime = Runtime(missing=True)
    async with client_for(runtime) as client:
        listing = await client.get(BASE + '/files')
        preview = await client.get(BASE + '/file', params={'path': 'note.md'})
    assert [item.status_code for item in (listing, preview)] == [409, 409]
    assert 'select it again' in listing.json()['detail']
    assert runtime.calls == []


async def test_file_preview_reads_text_and_falls_back_to_a_binary_preview(actor):
    runtime = Runtime()
    binary = completed({'binary': True, 'encoding': 'base64',
                        'content': base64.b64encode(PNG).decode('ascii')})

    async def answer(invocation, **kwargs):
        # The editor chain refuses non-text; only the binary read returns bytes.
        runtime.calls.append((invocation, kwargs))
        if invocation.input['path'] == 'notes.md':
            return completed({'text': '<script>literal text</script>', 'version': 'v1'})
        if invocation.input.get('binary'):
            return binary
        return SimpleNamespace(status='failed', output=None, error=SimpleNamespace(code='FS_NOT_TEXT'))

    runtime.local_runtime_client.execute = answer
    async with client_for(runtime) as client:
        text = await client.get(BASE + '/file', params={'path': 'notes.md'})
        image = await client.get(BASE + '/file', params={'path': 'image.png'})
    assert text.json() == {'workspaceRoot': 'C:/selected', 'path': 'notes.md',
                           'content': '<script>literal text</script>', 'version': 'v1'}
    payload = image.json()
    assert payload['kind'] == 'image' and payload['mime'] == 'image/png' and payload['version'] is None
    assert payload['content'].startswith('data:image/png;base64,')
    assert [call[0].input for call in runtime.calls[1:]] == [
        {'path': 'image.png', 'versioned': True}, {'path': 'image.png', 'binary': True}]


async def test_startup_grant_and_unconfigured_hosts(actor):
    runtime = Runtime(startup=True)
    async with client_for(runtime) as client:
        response = await client.get(BASE + '/files')
    assert response.status_code == 200, response.text
    assert runtime.calls[0][1]['authorization'] is runtime.authorization

    runtime = Runtime(configured=False)
    async with client_for(runtime) as client:
        response = await client.get(BASE + '/files')
    assert response.status_code == 503

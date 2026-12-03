from concurrent.futures import ThreadPoolExecutor

import pytest

from app.llm.inbox.store import ConversationInbox, InboxConflict


@pytest.fixture
def inbox(tmp_path):
    result = ConversationInbox(tmp_path / 'oscode_sessions.sqlite3')
    result.initialize()
    return result


WORKSPACE = {'workspaceId': 'a', 'rootIdentity': 'root-a'}


def submit(inbox, command='command', **kwargs):
    return inbox.submit('conversation', command, delivery='next-turn', text='do work', workspace=WORKSPACE, **kwargs)


def test_concurrent_duplicate_admission_is_exactly_once(inbox):
    with ThreadPoolExecutor(max_workers=8) as workers:
        outcomes = list(workers.map(lambda _: submit(inbox), range(16)))
    assert sum(not item['duplicate'] for item in outcomes) == 1
    assert len(inbox.snapshot('conversation')['items']) == 1
    with pytest.raises(InboxConflict, match='INBOX_COMMAND_CONFLICT'):
        inbox.submit('conversation', 'command', delivery='next-turn', text='different work', workspace=WORKSPACE)


def test_scope_and_workspace_isolation(inbox):
    submit(inbox)
    assert inbox.snapshot('another-user-conversation')['items'] == []
    assert inbox.claim('conversation', owner='execution', delivery='next-turn', workspace={'workspaceId': 'b', 'rootIdentity': 'root-b'}) == []
    assert len(inbox.snapshot('conversation')['items']) == 1


def test_claim_acknowledgement_and_restart_preserve_order(inbox):
    submit(inbox, 'first')
    submit(inbox, 'second')
    first = inbox.claim('conversation', owner='execution', delivery='next-turn', workspace=WORKSPACE)
    assert [item['command_id'] for item in first] == ['first']
    restarted = ConversationInbox(inbox.database.path)
    restarted.initialize()
    assert restarted.snapshot('conversation')['items'][0]['state'] == 'claimed'
    assert not restarted.acknowledge('conversation', 'first', 'wrong-owner')
    assert restarted.acknowledge('conversation', 'first', 'execution')
    assert not restarted.acknowledge('conversation', 'first', 'execution')
    assert restarted.claim('conversation', owner='execution-2', delivery='next-turn', workspace=WORKSPACE)[0]['command_id'] == 'second'


def test_stale_edit_and_claimed_removal_rejected(inbox):
    submit(inbox)
    revision = inbox.snapshot('conversation')['revision']
    inbox.claim('conversation', owner='execution', delivery='next-turn', workspace=WORKSPACE)
    with pytest.raises(InboxConflict, match='INBOX_REVISION_STALE'):
        inbox.remove('conversation', 'command', revision)
    with pytest.raises(InboxConflict, match='INBOX_ALREADY_CLAIMED'):
        inbox.remove('conversation', 'command', inbox.snapshot('conversation')['revision'])


def test_stop_retains_claimed_and_pending_guides_and_holds_queue(inbox):
    for command in ('claimed', 'pending'):
        inbox.submit('conversation', command, delivery='next-step', target='execution', text=command, workspace=WORKSPACE)
    items = inbox.claim('conversation', owner='execution', delivery='next-step', target='execution', workspace=WORKSPACE)
    assert len(items) == 2
    assert inbox.acknowledge('conversation', 'claimed', 'execution')
    inbox.submit('conversation', 'unclaimed', delivery='next-step', target='execution', text='later', workspace=WORKSPACE)
    assert inbox.recover_owner('conversation', 'execution') == 2
    snapshot = inbox.snapshot('conversation')
    assert snapshot['held']
    assert all(item['state'] == 'queued' and item['delivery'] == 'next-turn' and item['target'] is None for item in snapshot['items'])
    assert inbox.claim('conversation', owner='new', delivery='next-turn', workspace=WORKSPACE) == []
    inbox.hold('conversation', False, snapshot['revision'])
    assert inbox.claim('conversation', owner='new', delivery='next-turn', workspace=WORKSPACE)[0]['command_id'] == 'pending'


def test_delete_then_retry_does_not_resurrect_input(inbox):
    submit(inbox)
    assert inbox.remove('conversation', 'command', inbox.snapshot('conversation')['revision'])
    assert submit(inbox)['state'] == 'removed'
    assert inbox.snapshot('conversation')['items'] == []


@pytest.mark.parametrize('delivery,target', [('wrong', None), ('next-step', None), ('next-turn', 'execution')])
def test_invalid_delivery_is_rejected(inbox, delivery, target):
    with pytest.raises(ValueError):
        inbox.submit('conversation', 'command', delivery=delivery, target=target, text='work', workspace=WORKSPACE)


def test_concurrent_claims_do_not_overtake_unacknowledged_input(inbox):
    submit(inbox, 'first')
    submit(inbox, 'second')
    with ThreadPoolExecutor(max_workers=4) as workers:
        batches = list(workers.map(lambda owner: inbox.claim('conversation', owner=owner,
            delivery='next-turn', workspace=WORKSPACE), ['a', 'b', 'c', 'd']))
    assert sum(len(batch) for batch in batches) == 1
    assert next(batch for batch in batches if batch)[0]['command_id'] == 'first'

"""Durable, conversation-scoped input admission; no agent loop or execution authority."""
import hashlib
import json
import time

from app.tools.operation_journal import OperationJournal, wire


class InboxConflict(ValueError):
    pass


class ConversationInbox:
    def __init__(self, path):
        self.database = OperationJournal(path)

    def initialize(self):
        self.database.path.parent.mkdir(parents=True, exist_ok=True)
        with self.database.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS oscode_inbox_state (
                    scope TEXT PRIMARY KEY, revision INTEGER NOT NULL DEFAULT 0,
                    held INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS oscode_inbox (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT NOT NULL,
                    command_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
                    delivery TEXT NOT NULL, target TEXT, payload TEXT NOT NULL,
                    state TEXT NOT NULL DEFAULT 'queued', claim_owner TEXT,
                    admitted_at REAL NOT NULL, UNIQUE(scope,command_id));
            ''')

    @staticmethod
    def _state(db, scope):
        db.execute('INSERT OR IGNORE INTO oscode_inbox_state(scope) VALUES(?)', (scope,))
        return db.execute('SELECT revision,held FROM oscode_inbox_state WHERE scope=?', (scope,)).fetchone()

    @staticmethod
    def _advance(db, scope):
        db.execute('UPDATE oscode_inbox_state SET revision=revision+1 WHERE scope=?', (scope,))

    @staticmethod
    def _revision(state, expected):
        if isinstance(expected, bool) or not isinstance(expected, int) or expected != state['revision']:
            raise InboxConflict('INBOX_REVISION_STALE')

    def submit(self, scope, command_id, *, delivery, text, workspace, target=None, settings=None, submitted_settings=None):
        if not scope or not command_id or len(command_id) > 200:
            raise ValueError('INBOX_ID_INVALID')
        if delivery not in ('next-step', 'next-turn'):
            raise ValueError('INBOX_DELIVERY_INVALID')
        if not isinstance(text, str) or not text.strip() or len(text.encode()) > 200_000:
            raise ValueError('INBOX_INPUT_INVALID')
        if (delivery == 'next-step') != bool(target):
            raise ValueError('INBOX_TARGET_INVALID')
        if not isinstance(workspace, dict) or not workspace.get('workspaceId') or not workspace.get('rootIdentity'):
            raise ValueError('INBOX_WORKSPACE_REQUIRED')
        payload = wire({'text': text, 'workspace': workspace, 'settings': settings or {},
                        'submittedSettings': submitted_settings if submitted_settings is not None else settings or {},
                        'submittedDelivery': delivery, 'submittedTarget': target})
        digest = hashlib.sha256(wire([delivery, target, json.loads(payload)]).encode()).hexdigest()
        with self.database.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            self._state(db, scope)
            existing = db.execute('SELECT * FROM oscode_inbox WHERE scope=? AND command_id=?', (scope, command_id)).fetchone()
            if existing:
                if existing['fingerprint'] != digest:
                    raise InboxConflict('INBOX_COMMAND_CONFLICT')
                return {'duplicate': True, 'sequence': existing['sequence'], 'state': existing['state']}
            count = db.execute("SELECT count(*) FROM oscode_inbox WHERE scope=? AND state IN ('queued','claimed')", (scope,)).fetchone()[0]
            if count >= 64:
                raise ValueError('INBOX_FULL')
            row = db.execute('''INSERT INTO oscode_inbox
                (scope,command_id,fingerprint,delivery,target,payload,admitted_at) VALUES(?,?,?,?,?,?,?)''',
                (scope, command_id, digest, delivery, target, payload, time.time()))
            self._advance(db, scope)
            return {'duplicate': False, 'sequence': row.lastrowid, 'state': 'queued'}

    def snapshot(self, scope):
        with self.database.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            state = self._state(db, scope)
            rows = db.execute("SELECT * FROM oscode_inbox WHERE scope=? AND state IN ('queued','claimed') ORDER BY sequence", (scope,))
            return {'revision': state['revision'], 'held': bool(state['held']), 'items': [self._public(row) for row in rows]}

    @staticmethod
    def _public(row):
        payload = json.loads(row['payload'])
        return {key: row[key] for key in ('sequence', 'command_id', 'delivery', 'target', 'state')} | {
            key: payload[key] for key in ('text', 'workspace', 'settings') if key in payload}

    def submitted(self, scope, command_id):
        with self.database.connect() as db:
            row = db.execute('SELECT payload FROM oscode_inbox WHERE scope=? AND command_id=?', (scope, command_id)).fetchone()
            return json.loads(row['payload']) if row else None

    def remove(self, scope, command_id, expected_revision):
        with self.database.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            self._revision(self._state(db, scope), expected_revision)
            row = db.execute("SELECT state FROM oscode_inbox WHERE scope=? AND command_id=?", (scope, command_id)).fetchone()
            if not row or row['state'] in ('removed', 'delivered'):
                return False
            if row['state'] == 'claimed':
                raise InboxConflict('INBOX_ALREADY_CLAIMED')
            db.execute("UPDATE oscode_inbox SET state='removed' WHERE scope=? AND command_id=?", (scope, command_id))
            self._advance(db, scope)
            return True

    def hold(self, scope, held, expected_revision):
        if not isinstance(held, bool):
            raise ValueError('INBOX_HOLD_INVALID')
        with self.database.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            self._revision(self._state(db, scope), expected_revision)
            db.execute('UPDATE oscode_inbox_state SET held=? WHERE scope=?', (int(held), scope))
            self._advance(db, scope)

    def claim(self, scope, *, owner, delivery, workspace, target=None):
        if not owner or delivery not in ('next-step', 'next-turn'):
            raise ValueError('INBOX_CLAIM_INVALID')
        with self.database.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if self._state(db, scope)['held']:
                return []
            if db.execute("SELECT 1 FROM oscode_inbox WHERE scope=? AND delivery=? AND state='claimed' LIMIT 1",
                          (scope, delivery)).fetchone():
                return []
            rows = db.execute("SELECT * FROM oscode_inbox WHERE scope=? AND state='queued' ORDER BY sequence", (scope,)).fetchall()
            claimed = []
            for row in rows:
                if row['delivery'] != delivery:
                    continue
                if row['target'] != target or json.loads(row['payload'])['workspace'] != workspace:
                    break  # Never skip an earlier incompatible input and reorder its lane.
                db.execute("UPDATE oscode_inbox SET state='claimed',claim_owner=? WHERE sequence=?", (owner, row['sequence']))
                claimed.append(self._public(row) | {'state': 'claimed'})
                if delivery == 'next-turn':
                    break
            if claimed:
                self._advance(db, scope)
            return claimed

    def acknowledge(self, scope, command_id, owner):
        """Only call after SDK journal admission has been durably confirmed."""
        with self.database.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            changed = db.execute("""UPDATE oscode_inbox SET state='delivered'
                WHERE scope=? AND command_id=? AND state='claimed' AND claim_owner=?""",
                (scope, command_id, owner)).rowcount
            if changed:
                self._advance(db, scope)
            return bool(changed)

    def finish(self, scope, owner, *, stopped):
        """Late guides become follow-up input; stopping holds all remaining work."""
        with self.database.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            self._state(db, scope)
            db.execute("""UPDATE oscode_inbox SET delivery='next-turn',target=NULL
                WHERE scope=? AND target=? AND state='queued'""", (scope, owner))
            if stopped:
                db.execute('UPDATE oscode_inbox_state SET held=1 WHERE scope=?', (scope,))
            self._advance(db, scope)

    def recover_owner(self, scope, owner):
        """Caller must prove this execution has stopped and reconcile SDK admissions first."""
        with self.database.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            self._state(db, scope)
            changed = db.execute("""UPDATE oscode_inbox SET state='queued',claim_owner=NULL,
                delivery='next-turn',target=NULL WHERE scope=? AND claim_owner=? AND state='claimed'""",
                (scope, owner)).rowcount
            # Stop also retains guides not yet claimed; they must not target a dead execution.
            changed += db.execute("""UPDATE oscode_inbox SET delivery='next-turn',target=NULL
                WHERE scope=? AND target=? AND state='queued'""", (scope, owner)).rowcount
            db.execute('UPDATE oscode_inbox_state SET held=1 WHERE scope=?', (scope,))
            self._advance(db, scope)
            return changed

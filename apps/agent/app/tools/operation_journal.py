"""Durable Chat-to-Hands identities alongside the existing SDK protocol journal."""
import hashlib
import json
import sqlite3
import time
from contextlib import contextmanager

from app.tools.contracts import ToolPayload


def wire(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


class OperationJournal:
    def __init__(self, path):
        self.path = path

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS oscode_operations (
                route TEXT NOT NULL, call_id TEXT NOT NULL, workspace TEXT NOT NULL,
                binding TEXT NOT NULL, tool TEXT NOT NULL, arguments TEXT NOT NULL,
                fingerprint TEXT NOT NULL, request_id TEXT NOT NULL,
                execution_id TEXT, outcome TEXT, journalized INTEGER NOT NULL DEFAULT 0,
                updated_at REAL NOT NULL, PRIMARY KEY(route, call_id))''')

    def begin(self, route, call_id, binding, tool, arguments, request_id):
        encoded = wire(arguments)
        fingerprint = hashlib.sha256(wire([binding, tool, arguments]).encode()).hexdigest()
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            existing = db.execute('SELECT * FROM oscode_operations WHERE route=? AND call_id=?',
                                  (route, call_id)).fetchone()
            if existing is not None:
                if existing['fingerprint'] != fingerprint:
                    raise ValueError('CHAT_OPERATION_CONFLICT')
                return dict(existing), False
            unresolved = db.execute('''SELECT * FROM oscode_operations
                WHERE route=? AND fingerprint=? AND outcome IS NULL AND call_id<>?
                ORDER BY updated_at LIMIT 1''', (route, fingerprint, call_id)).fetchone()
            if unresolved is not None:
                return dict(unresolved), False
            created = db.execute('''INSERT OR IGNORE INTO oscode_operations
                (route,call_id,workspace,binding,tool,arguments,fingerprint,request_id,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?)''',
                (route, call_id, binding['workspaceId'], wire(binding), tool, encoded,
                 fingerprint, request_id, time.time())).rowcount == 1
            row = db.execute('SELECT * FROM oscode_operations WHERE route=? AND call_id=?',
                             (route, call_id)).fetchone()
            if row['fingerprint'] != fingerprint:
                raise ValueError('CHAT_OPERATION_CONFLICT')
            return dict(row), created

    def admitted(self, route, call_id, execution_id):
        with self.connect() as db:
            db.execute('UPDATE oscode_operations SET execution_id=?,updated_at=? WHERE route=? AND call_id=?',
                       (execution_id, time.time(), route, call_id))

    def settle(self, route, call_id, payload):
        with self.connect() as db:
            db.execute('UPDATE oscode_operations SET outcome=?,updated_at=? WHERE route=? AND call_id=?',
                       (wire(payload.model_dump(mode='json')), time.time(), route, call_id))

    def pending(self, route):
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                'SELECT * FROM oscode_operations WHERE route=? AND journalized=0 ORDER BY updated_at,call_id',
                (route,))]

    def mark_journalized(self, route, call_id):
        with self.connect() as db:
            db.execute('UPDATE oscode_operations SET journalized=1 WHERE route=? AND call_id=?', (route, call_id))

    def owned_execution(self, route, workspace, execution_id):
        with self.connect() as db:
            row = db.execute('SELECT * FROM oscode_operations WHERE route=? AND workspace=? AND execution_id=?',
                             (route, workspace, execution_id)).fetchone()
            if row is None:
                raise ValueError('COMMAND_JOB_UNKNOWN')
            return dict(row)

    @staticmethod
    def payload(row):
        return ToolPayload.model_validate(json.loads(row['outcome'])) if row['outcome'] else None

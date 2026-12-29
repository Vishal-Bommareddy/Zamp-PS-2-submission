"""SQLite storage. One short transaction per action."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    uid TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL CHECK (role IN ('vendor', 'approver', 'admin')),
    password TEXT NOT NULL,
    must_change INTEGER NOT NULL DEFAULT 0,
    bad_tries INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,           -- hash of the cookie, never the cookie itself
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS setups (   -- every version is kept; the newest is in use
    id INTEGER PRIMARY KEY,
    data TEXT NOT NULL,
    changed_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cases (
    id INTEGER PRIMARY KEY,
    vendor_id INTEGER NOT NULL REFERENCES users(id),
    setup TEXT NOT NULL,              -- copied, so later setup changes don't touch this case
    form TEXT NOT NULL,
    status TEXT NOT NULL,
    decided_by TEXT,
    attempts TEXT NOT NULL DEFAULT '{}',
    open_issues TEXT NOT NULL DEFAULT '[]',
    asks TEXT NOT NULL DEFAULT '[]',
    instructions_in TEXT NOT NULL DEFAULT '[]',
    insisted TEXT NOT NULL DEFAULT '[]',      -- issues the vendor says are correct as they are
    form_scanned INTEGER NOT NULL DEFAULT 0,
    replies INTEGER NOT NULL DEFAULT 0,
    questions INTEGER NOT NULL DEFAULT 0,
    pending_reply TEXT,               -- message, changes, insist or extra, until the agent has handled it
    response TEXT NOT NULL DEFAULT '',  -- what the AI suggests saying to the last message
    approver_asked INTEGER NOT NULL DEFAULT 0,
    pan TEXT NOT NULL DEFAULT '',
    account TEXT NOT NULL DEFAULT '',
    ids TEXT NOT NULL DEFAULT '[]',
    linked TEXT NOT NULL DEFAULT '[]',
    waiting_since TEXT,
    message_seen INTEGER NOT NULL DEFAULT 0,  -- the newest message an approver has opened
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS uploads (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    batch INTEGER NOT NULL,           -- files sent together
    slot TEXT NOT NULL,               -- where the vendor put it, or 'combined'
    filename TEXT NOT NULL,
    path TEXT NOT NULL,
    docs TEXT,                        -- what the AI found inside; NULL until read
    read_twice INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS readings (  -- files read before Send, see readings.py. Kept for a day
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    sha TEXT NOT NULL,                -- of the file's contents. The file itself isn't kept
    custom TEXT NOT NULL,             -- the client's own documents the AI was told about
    docs TEXT,
    used INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS read_days (day TEXT PRIMARY KEY, reads INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    findings TEXT NOT NULL DEFAULT '[]',
    status TEXT,
    rule TEXT,
    reasons TEXT NOT NULL DEFAULT '[]',
    started_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS events (   -- the log; rows are only ever added
    id INTEGER PRIMARY KEY,
    case_id INTEGER REFERENCES cases(id) ON DELETE CASCADE,
    run_id INTEGER,
    actor TEXT NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    data TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    sender TEXT NOT NULL CHECK (sender IN ('vendor', 'agent', 'approver')),
    text TEXT NOT NULL,
    read_by_agent INTEGER NOT NULL DEFAULT 1,
    pressure INTEGER NOT NULL DEFAULT 0,      -- it tries to influence the decision
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS emails (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    milestone TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'waiting',   -- waiting, sending, sent, failed or not_set_up
    error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS spaces (   -- one private copy for each person who pressed "Try"
    id TEXT PRIMARY KEY,
    ticket TEXT NOT NULL UNIQUE,      -- what their browser remembers
    kept INTEGER NOT NULL DEFAULT 0,
    last_used TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS readings_file ON readings(user_id, sha);
CREATE INDEX IF NOT EXISTS events_case ON events(case_id, id);
CREATE INDEX IF NOT EXISTS uploads_case ON uploads(case_id);
CREATE INDEX IF NOT EXISTS messages_case ON messages(case_id);
"""


def now() -> datetime:
    return datetime.now(timezone.utc)


def stamp(moment: datetime | None = None) -> str:
    return (moment or now()).isoformat(timespec="milliseconds")


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        db = sqlite3.connect(self.path)
        try:
            db.execute("PRAGMA journal_mode = WAL")  # readers don't block the agent
            db.executescript(SCHEMA)
            for table, column, kind in (("cases", "message_seen", "INTEGER NOT NULL DEFAULT 0"),
                                        ("messages", "pressure", "INTEGER NOT NULL DEFAULT 0"),
                                        ("cases", "insisted", "TEXT NOT NULL DEFAULT '[]'"),
                                        # which details Arka filled in, and from which document
                                        ("cases", "filled", "TEXT NOT NULL DEFAULT '{}'"),
                                        # a message asking to be paid into an account they never entered
                                        ("cases", "other_account", "TEXT NOT NULL DEFAULT ''"),
                                        ("users", "space", "TEXT NOT NULL DEFAULT ''"),  # see copies.py
                                        ("cases", "space", "TEXT NOT NULL DEFAULT ''"),
                                        ("users", "demo", "INTEGER NOT NULL DEFAULT 0"),
                                        # only for accounts made by "Try": the data is made up, and the visitor needs to see it
                                        ("users", "shown_password", "TEXT NOT NULL DEFAULT ''")):
                if column not in {row[1] for row in db.execute(f"PRAGMA table_info({table})")}:
                    # a database made before this column existed
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
            db.commit()
        finally:
            db.close()

    @contextmanager
    def read(self):
        """For pages that only look. It takes no lock, so nobody waits, and refuses to write."""
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA query_only = ON")
            db.execute("BEGIN")  # everything read belongs to the same moment
            yield db
        finally:
            db.close()

    @contextmanager
    def open(self):
        """Reads and writes in one transaction. BEGIN IMMEDIATE makes writers take turns,
        so two vendors sharing a bank account can't both be approved at the same moment."""
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            if db.in_transaction:
                db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()


def insert(db, table: str, **values) -> int:
    columns = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    row = db.execute(f"INSERT INTO {table} ({columns}) VALUES ({marks})", [_plain(v) for v in values.values()])
    return row.lastrowid


def update(db, table: str, row_id: int, **values):
    pairs = ", ".join(f"{name} = ?" for name in values)
    db.execute(f"UPDATE {table} SET {pairs} WHERE id = ?", [_plain(v) for v in values.values()] + [row_id])


def _plain(value):
    return json.dumps(value) if isinstance(value, (dict, list)) else value


JSON_COLUMNS = {"setup", "form", "attempts", "open_issues", "asks", "instructions_in", "insisted", "ids", "linked",
                "docs", "findings", "reasons", "data", "filled"}


def as_dict(row) -> dict | None:
    if row is None:
        return None
    return {k: json.loads(row[k]) if k in JSON_COLUMNS and row[k] is not None else row[k]
            for k in row.keys()}

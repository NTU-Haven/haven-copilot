"""Local SQLite store for pipeline results, signed notes and an audit log.

The file is created with mode 0600 (this account only). With HAVEN_ENCRYPT=1
the session content in it (results, signed notes, addenda, cached verdicts) is
encrypted value by value (haven/crypto.py); ids, times, signer names, hashes
and the audit log stay readable so the chain can be checked without the key.
Without HAVEN_ENCRYPT, nothing is encrypted: use full-disk encryption.

The audit log is a hash chain: each row stores the hash of the row before it,
so changing or deleting a row in the middle is detected by ``verify_audit``.
It is not tamper-proof: someone who can write the file can rebuild the whole
chain, or cut rows off the end. Comparing the head hash with a copy kept
elsewhere detects that.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

from . import accounts, config, crypto

SCHEMA = """
CREATE TABLE IF NOT EXISTS results (session_id TEXT PRIMARY KEY, payload TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS signed_notes (session_id TEXT PRIMARY KEY, note TEXT NOT NULL, signed_by TEXT NOT NULL, signed_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL);
-- audit_rows() and the record-access log look rows up by action (idempotent: runs on every start).
CREATE INDEX IF NOT EXISTS audit_by_action ON audit_log (action, id);
CREATE TABLE IF NOT EXISTS addenda (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, text TEXT NOT NULL, author TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS verdicts (
    session_id TEXT NOT NULL, transcript_sha256 TEXT NOT NULL, verifier_version TEXT NOT NULL,
    text TEXT NOT NULL, evidence TEXT NOT NULL, verdict TEXT NOT NULL,
    PRIMARY KEY (session_id, transcript_sha256, verifier_version, text, evidence));
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, kind TEXT NOT NULL,
    status TEXT NOT NULL, attempt INTEGER NOT NULL DEFAULT 1, error_code TEXT, message_zh TEXT,
    stage TEXT, params TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
-- One active job per session and kind (haven/jobs.py relies on this to refuse a second one).
CREATE UNIQUE INDEX IF NOT EXISTS jobs_one_active ON jobs (session_id, kind) WHERE status IN ('queued', 'running');
CREATE INDEX IF NOT EXISTS jobs_by_session ON jobs (session_id);
-- Downloads of confirmed notes (haven/export.py). No clinical content.
CREATE TABLE IF NOT EXISTS exports (
    export_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, format TEXT NOT NULL, note_sha256 TEXT NOT NULL,
    exported_by TEXT NOT NULL, exported_at TEXT NOT NULL, status TEXT NOT NULL,
    archived_by TEXT, archived_at TEXT, archive_ref TEXT);
CREATE INDEX IF NOT EXISTS exports_by_session ON exports (session_id);
-- Original audio (haven/audio.py). storage_ref is a file name made by the server under data/audio/.
CREATE TABLE IF NOT EXISTS audio_assets (
    audio_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, storage_ref TEXT NOT NULL, mime TEXT NOT NULL,
    bytes INTEGER, duration_s REAL,
    status TEXT NOT NULL,  -- processing|available|failed|cleanup_failed|deleted
    created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
    cleanup_status TEXT NOT NULL DEFAULT 'none',  -- none|pending|done|failed
    cleanup_attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT,
    deleted_at TEXT, delete_reason TEXT, last_attempt_at TEXT);
CREATE INDEX IF NOT EXISTS audio_by_session ON audio_assets (session_id);
-- A session's display name (haven/session_title.py), sealed like the drafts.
CREATE TABLE IF NOT EXISTS session_titles (session_id TEXT PRIMARY KEY, title TEXT NOT NULL, updated_at TEXT NOT NULL);
-- Questionnaires (haven/assessments.py). One current row (superseded = 0) per session and instrument; older
-- revisions stay. data is JSON, sealed with HAVEN_ENCRYPT=1. instrument: BSRS5 | CLINICIAN6 (ticket 06).
CREATE TABLE IF NOT EXISTS assessments (
    id INTEGER PRIMARY KEY AUTOINCREMENT, client_id TEXT NOT NULL, session_id TEXT NOT NULL, instrument TEXT NOT NULL,
    revision INTEGER NOT NULL, data TEXT NOT NULL, created_by TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
    superseded INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS assessments_by_session ON assessments (session_id, instrument, superseded);
CREATE INDEX IF NOT EXISTS assessments_by_client ON assessments (client_id, instrument, superseded);
"""
# Columns added to signed_notes after the first release; older databases get them on first use.
_SIGNED_COLUMNS = ("transcript_sha256", "note_sha256", "verifier_version")
_AUDIT_COLUMNS = ("prev_hash", "hash")
GENESIS = "0" * 64


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def now() -> str:
    return _now()


class AlreadySignedError(Exception):
    pass


class NotSignedError(Exception):
    pass


@contextmanager
def connect():
    """One transaction on a fresh connection, closed afterwards (sqlite3's own
    context manager commits but leaves the connection open)."""
    _prepare()
    conn = sqlite3.connect(config.DB_FILE, timeout=30)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


_PREPARE_LOCK = threading.Lock()
_PREPARED: set[str] = set()


def _prepare() -> None:
    """Creates the tables once per database file. Doing it on every connection
    made several first requests at once fail with "database is locked": each
    tried to change the schema while another held the file."""
    key = str(config.DB_FILE)
    if key in _PREPARED and config.DB_FILE.exists():
        return
    with _PREPARE_LOCK:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(config.DB_FILE, timeout=30)
        try:
            # Readers do not wait for a writer (a job saving a transcript while a page loads).
            # Persistent: the database file stays in WAL mode.
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)
            have = {row[1] for row in conn.execute("PRAGMA table_info(signed_notes)")}
            for column in _SIGNED_COLUMNS:
                if column not in have:
                    conn.execute(f"ALTER TABLE signed_notes ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
            have = {row[1] for row in conn.execute("PRAGMA table_info(audit_log)")}
            for column in _AUDIT_COLUMNS:
                if column not in have:
                    conn.execute(f"ALTER TABLE audit_log ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
            # Rows written before the chain existed join it now, in order.
            prev = GENESIS
            for row_id, ts, action, detail, stored in conn.execute("SELECT id, ts, action, detail, hash FROM audit_log ORDER BY id").fetchall():
                if not stored:
                    stored = _row_hash(prev, ts, action, detail)
                    conn.execute("UPDATE audit_log SET prev_hash = ?, hash = ? WHERE id = ?", (prev, stored, row_id))
                prev = stored
            conn.commit()
        finally:
            conn.close()
        os.chmod(config.DB_FILE, 0o600)
        _PREPARED.add(key)


def _row_hash(prev: str, ts: str, action: str, detail: str) -> str:
    return hashlib.sha256(json.dumps([prev, ts, action, detail], ensure_ascii=False).encode()).hexdigest()


def _audit(c, action: str, detail: str) -> None:
    user = accounts.CURRENT.get()
    if user:  # who acted, once there are accounts
        detail = f"[{user['username']}] {detail}"
    if not c.in_transaction:
        # Take the write lock before reading the last hash, so two writers
        # cannot both chain onto the same row.
        c.execute("BEGIN IMMEDIATE")
    last = c.execute("SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    prev, ts = (last[0] if last else GENESIS), _now()
    c.execute("INSERT INTO audit_log (ts, action, detail, prev_hash, hash) VALUES (?, ?, ?, ?, ?)",
              (ts, action, detail, prev, _row_hash(prev, ts, action, detail)))


def verify_audit(db_file=None) -> dict:
    """Walks the chain. ``ok`` is False at the first row whose content no longer
    matches its hash, or whose link to the row before it is broken (a row was
    changed, inserted or deleted). ``head`` is the last hash: keep a copy
    outside this machine to detect a rebuilt chain or rows cut off the end.
    With ``db_file`` the chain of that file is checked (read-only; used on a restored copy)."""
    if db_file is None:
        with connect() as c:
            rows = c.execute("SELECT id, ts, action, detail, prev_hash, hash FROM audit_log ORDER BY id").fetchall()
    else:
        conn = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True, timeout=30)
        try:
            rows = conn.execute("SELECT id, ts, action, detail, prev_hash, hash FROM audit_log ORDER BY id").fetchall()
        finally:
            conn.close()
    prev, last_id = GENESIS, 0
    for row_id, ts, action, detail, prev_hash, stored in rows:
        if prev_hash != prev or stored != _row_hash(prev, ts, action, detail) or (last_id and row_id != last_id + 1):
            return {"ok": False, "rows": len(rows), "first_bad_id": row_id, "head": None}
        prev, last_id = stored, row_id
    return {"ok": True, "rows": len(rows), "first_bad_id": None, "head": prev if rows else None}


audit_in = _audit  # an audit row inside the caller's transaction (haven/assessments.py)


def audit(action: str, detail: str) -> None:
    with connect() as c:
        _audit(c, action, detail)


def save_result(session_id: str, payload: dict) -> None:
    with connect() as c:
        c.execute(
            "INSERT OR REPLACE INTO results VALUES (?, ?, ?)",
            (session_id, crypto.seal(json.dumps(payload, ensure_ascii=False)), _now()),
        )


def get_result(session_id: str) -> dict | None:
    with connect() as c:
        row = c.execute("SELECT payload FROM results WHERE session_id = ?", (session_id,)).fetchone()
    return json.loads(crypto.open_(row[0])) if row else None


def sign_note(session_id: str, note: dict, signed_by: str, confirmed: int = 0, *, transcript_sha256: str = "",
              note_sha256: str = "", verifier_version: str = "", audit_rows: list[tuple[str, str]] = ()) -> dict:
    """Files a signed note. A signed note is part of the clinical record and is
    never overwritten; corrections go in an addendum (add_addendum).

    The note and its audit rows are written in one transaction: either both are
    stored or neither is."""
    signed_at = _now()
    try:
        with connect() as c:
            c.execute(
                "INSERT INTO signed_notes (session_id, note, signed_by, signed_at, transcript_sha256, note_sha256, verifier_version)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (session_id, crypto.seal(json.dumps(note, ensure_ascii=False)), signed_by, signed_at, transcript_sha256, note_sha256, verifier_version),
            )
            _audit(c, "sign_note", f"{session_id} by {signed_by}; {confirmed} flagged sentence(s) kept by therapist; "
                                   f"note_sha256={note_sha256[:16]} transcript_sha256={transcript_sha256[:16]} verifier={verifier_version}")
            for action, detail in audit_rows:
                _audit(c, action, detail)
    except sqlite3.IntegrityError as e:
        if "signed_notes.session_id" not in str(e):
            raise  # not the "already signed" case: nothing was stored, and the caller must know
        raise AlreadySignedError(session_id) from None
    return get_signature(session_id)


def get_signed_note(session_id: str) -> dict | None:
    with connect() as c:
        row = c.execute("SELECT note FROM signed_notes WHERE session_id = ?", (session_id,)).fetchone()
    return json.loads(crypto.open_(row[0])) if row else None


def get_signature(session_id: str) -> dict | None:
    with connect() as c:
        row = c.execute(
            "SELECT signed_by, signed_at, transcript_sha256, note_sha256, verifier_version FROM signed_notes WHERE session_id = ?",
            (session_id,),
        ).fetchone()
    if not row:
        return None
    return {"session_id": session_id, "signed_by": row[0], "signed_at": row[1],
            "transcript_sha256": row[2], "note_sha256": row[3], "verifier_version": row[4]}


def add_addendum(session_id: str, text: str, author: str) -> list[dict]:
    """Appends a correction or later information to a signed note. Append-only:
    there is no update or delete."""
    with connect() as c:
        if not c.execute("SELECT 1 FROM signed_notes WHERE session_id = ?", (session_id,)).fetchone():
            raise NotSignedError(session_id)
        c.execute("INSERT INTO addenda (session_id, text, author, created_at) VALUES (?, ?, ?, ?)", (session_id, crypto.seal(text), author, _now()))
        _audit(c, "addendum", f"{session_id} by {author}; {len(text)} characters")
    return get_addenda(session_id)


def get_addenda(session_id: str) -> list[dict]:
    with connect() as c:
        rows = c.execute("SELECT text, author, created_at FROM addenda WHERE session_id = ? ORDER BY id", (session_id,)).fetchall()
    return [{"text": crypto.open_(r[0]), "author": r[1], "created_at": r[2]} for r in rows]


def save_verdicts(session_id: str, transcript_sha256: str, verifier_version: str, verdicts: dict[tuple[str, str], dict]) -> None:
    """Remembers what the server's own verifier said about a sentence (text + cited
    segments), so signing can rely on it instead of a status sent by the browser."""
    with connect() as c:
        c.executemany(
            "INSERT OR REPLACE INTO verdicts VALUES (?, ?, ?, ?, ?, ?)",
            [(session_id, transcript_sha256, verifier_version, *_verdict_row(text, evidence, v))
             for (text, evidence), v in verdicts.items()],
        )


def get_verdicts(session_id: str, transcript_sha256: str, verifier_version: str) -> dict[tuple[str, str], dict]:
    with connect() as c:
        rows = c.execute(
            "SELECT text, evidence, verdict FROM verdicts WHERE session_id = ? AND transcript_sha256 = ? AND verifier_version = ?",
            (session_id, transcript_sha256, verifier_version),
        ).fetchall()
    out = {}
    for text, evidence, verdict in rows:
        if crypto.is_sealed(verdict):
            # Encrypted row: the text column holds a keyed hash; the sentence is inside.
            text, v = json.loads(crypto.open_(verdict))
        else:
            v = json.loads(verdict)
        out[(text, evidence)] = v
    return out


def _verdict_row(text: str, evidence: str, v: dict) -> tuple[str, str, str]:
    if not crypto.enabled():
        return text, evidence, json.dumps(v, ensure_ascii=False)
    return crypto.lookup(text), evidence, crypto.seal(json.dumps([text, v], ensure_ascii=False))


def audit_rows(action: str, limit: int = 500) -> list[dict]:
    """The latest rows of one kind, newest first."""
    with connect() as c:
        rows = c.execute("SELECT ts, detail FROM audit_log WHERE action = ? ORDER BY id DESC LIMIT ?", (action, limit)).fetchall()
    return [{"ts": r[0], "detail": r[1]} for r in rows]


def record_access_rows(client_id: str, limit: int = 500) -> list[dict]:
    """record_access rows about one client, newest first. The detail starts with the
    client id, after the signed-in user's ``[name] `` when there is one; filtering in SQL
    keeps the page from reading every admin access of every client."""
    with connect() as c:
        rows = c.execute("SELECT ts, detail FROM audit_log WHERE action = 'record_access' "
                         "AND (detail LIKE ? OR detail LIKE ?) ORDER BY id DESC LIMIT ?",
                         (f"{client_id} reason=%", f"[%] {client_id} reason=%", limit)).fetchall()
    return [{"ts": r[0], "detail": r[1]} for r in rows]


def recent_audit(limit: int = 20) -> list[dict]:
    with connect() as c:
        rows = c.execute("SELECT ts, action, detail, id, hash FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [{"ts": r[0], "action": r[1], "detail": r[2], "id": r[3], "hash": r[4]} for r in rows]

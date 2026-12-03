"""Optional questionnaires the therapist copies from paper into a session (BSRS-5 now;
the clinician's six-item scale is ticket 06).

Stored in the ``assessments`` table, never in clients.json: one row per revision of
(session, instrument), older revisions kept with ``superseded = 1``, so exactly one row
per pair is current. A questionnaire belongs to a session, is not part of the signed
note or its exports, and may be filled in or changed after signing. The server
validates and computes everything (the total sent by a browser is ignored). With
HAVEN_ENCRYPT=1 the ``data`` column is sealed like the other clinical columns.

The audit row (``assessment_saved``) holds the session id, instrument, revision and
the numbers of the items that changed. Never a score.
"""

from __future__ import annotations

import json

from . import crypto, store
from .agents import outcome

BSRS5 = "BSRS5"
INSTRUMENTS = (BSRS5,)  # ticket 06 adds CLINICIAN6 here and a validator below

LEVELS = ["完全沒有", "輕微", "中等程度", "厲害", "非常厲害"]
BSRS5_ITEMS = [
    "感覺緊張不安",
    "覺得容易苦惱或動怒",
    "感覺憂鬱、心情低落",
    "覺得比不上別人",
    "睡眠困難，譬如難以入睡、易醒或早醒",
    "有自殺的想法",
]
BSRS5_SCORED = 5  # items 1-5 add up; item 6 (suicidal thoughts) is kept apart
BSRS5_MAX = 4


class BadAssessment(ValueError):
    def __init__(self, message: str, zh: str):
        super().__init__(message)
        self.zh = zh


class Conflict(Exception):
    def __init__(self, revision: int):
        super().__init__("the questionnaire was changed from another page after this one loaded")
        self.revision = revision


def definitions() -> dict:
    """What the page shows: questions, answer levels and instructions. Written here once."""
    return {BSRS5: {
        "id": BSRS5,
        "name": "BSRS-5 簡式健康量表",
        "instructions": "請心理師依個案填寫的紙本謄寫。每題 0–4 分，前 5 題由系統加總；第 6 題（自殺想法）分開記錄，不加進總分。",
        "levels": [{"score": i, "label": label} for i, label in enumerate(LEVELS)],
        "items": [{"no": i + 1, "text": text, "scored": i < BSRS5_SCORED} for i, text in enumerate(BSRS5_ITEMS)],
        "bands_note": "分級切點沿用既有設定（0–5 正常、6–9 輕度、10–14 中度、15 以上重度），待心理師確認。",
    }}


def _score(value, no: int) -> int:
    if value is None or value == "":
        raise BadAssessment(f"item {no} is missing", f"BSRS-5 第 {no} 題還沒有填。")
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= BSRS5_MAX:
        raise BadAssessment(f"item {no} must be an integer from 0 to {BSRS5_MAX}", f"BSRS-5 第 {no} 題的分數要是 0 到 {BSRS5_MAX} 的整數。")
    return value


def validate(instrument: str, data) -> dict:
    """The clean data to store. Raises BadAssessment (400) naming the item."""
    if instrument not in INSTRUMENTS:
        raise BadAssessment("unknown instrument", "沒有這份量表。")
    if not isinstance(data, dict):
        raise BadAssessment("data must be an object", "量表的內容格式不正確。")
    items = data.get("items")
    if not isinstance(items, list):
        raise BadAssessment("items must be a list", "量表的內容格式不正確。")
    if len(items) > BSRS5_SCORED:
        raise BadAssessment("too many items", f"前 {BSRS5_SCORED} 題以外的答案請放在 suicide_item。")
    scored = [_score(items[i] if i < len(items) else None, i + 1) for i in range(BSRS5_SCORED)]
    suicide = _score(data.get("suicide_item"), BSRS5_SCORED + 1)
    return {"items": scored, "suicide_item": suicide, "total": sum(scored)}  # the total is ours, not the browser's


def _public(row) -> dict:
    revision, data, created_by, created_at = row
    data = json.loads(crypto.open_(data))
    return {"instrument": BSRS5, "revision": revision, "data": data, "band": outcome.band("BSRS5", data["total"]),
            "created_by": created_by, "created_at": created_at}


def current(session_id: str) -> dict:
    """{instrument: current record or None} for one session."""
    with store.connect() as c:
        rows = {r[0]: r[1:] for r in c.execute(
            "SELECT instrument, revision, data, created_by, created_at FROM assessments "
            "WHERE session_id = ? AND superseded = 0", (session_id,))}
    return {name: (_public(rows[name]) if name in rows else None) for name in INSTRUMENTS}


def _changed(old: dict | None, new: dict) -> list[int]:
    flat = lambda d: [*d["items"], d["suicide_item"]]  # noqa: E731
    now = flat(new)
    before = flat(old) if old else [None] * len(now)
    return [i + 1 for i, (a, b) in enumerate(zip(before, now)) if a != b]


def save(client_id: str, session_id: str, instrument: str, data, base_revision, user: str) -> dict:
    """Adds a revision. ``base_revision`` (when sent) must be the current one, else Conflict."""
    clean = validate(instrument, data)
    if base_revision is not None and (isinstance(base_revision, bool) or not isinstance(base_revision, int)):
        raise BadAssessment("base_revision must be an integer", "送出的資料格式不正確。")
    with store.connect() as c:
        c.execute("BEGIN IMMEDIATE")  # two pages saving at once: the second waits, then sees the new revision
        row = c.execute("SELECT revision, data FROM assessments WHERE session_id = ? AND instrument = ? AND superseded = 0",
                        (session_id, instrument)).fetchone()
        have = row[0] if row else 0
        if base_revision is not None and base_revision != have:
            raise Conflict(have)
        old = json.loads(crypto.open_(row[1])) if row else None
        c.execute("UPDATE assessments SET superseded = 1 WHERE session_id = ? AND instrument = ? AND superseded = 0",
                  (session_id, instrument))
        c.execute("INSERT INTO assessments (client_id, session_id, instrument, revision, data, created_by, created_at, superseded)"
                  " VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
                  (client_id, session_id, instrument, have + 1, crypto.seal(json.dumps(clean)), user, store.now()))
        items = ",".join(str(n) for n in _changed(old, clean))
        store.audit_in(c, "assessment_saved", f"{session_id} {instrument} revision={have + 1} items={items}")
    return current(session_id)[instrument]

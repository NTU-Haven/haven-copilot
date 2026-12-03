"""De-identified research CSV (ticket 11): one row per current questionnaire.

The client code is an HMAC of the client id under a key kept in the data directory
(``research_key.json``), so the same client has the same code in every download and
the id cannot be recovered from the file. The file holds no name, no client id, no
item-3 "other" free text and no transcript text. An unrated clinician item is an
empty cell, never 0. Every download writes one ``exports`` row (format ``csv``) and
one ``research_export`` audit row whose detail is the row count only.
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import secrets
from dataclasses import dataclass

from . import assessments, config, crypto, files, store

KEY_FILE = "research_key.json"
CODE_LENGTH = 12
BSRS5_COLUMNS = [f"bsrs5_item{i}" for i in range(1, 6)] + ["bsrs5_suicide_item", "bsrs5_total"]
CLINICIAN_COLUMNS = [f"clinician_item{i}_{part}" for i in range(1, 7) for part in ("score", "basis", "involves")]
HEADER = ["client_code", "session_no", "date", "instrument"] + BSRS5_COLUMNS + CLINICIAN_COLUMNS


@dataclass
class Built:
    filename: str
    content_type: str
    body: bytes
    rows: int


def _key() -> bytes:
    path = config.DATA_DIR / KEY_FILE
    if path.exists():
        return bytes.fromhex(json.loads(files.read_private(path))["key"])
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    key = secrets.token_bytes(32)
    files.write_private(path, json.dumps({"key": key.hex()}))
    return key


def client_code(client_id: str, key: bytes | None = None) -> str:
    digest = hmac.new(key or _key(), client_id.encode("utf-8"), hashlib.sha256).hexdigest()
    return "R" + digest[:CODE_LENGTH].upper()


def _session_facts(sid: str) -> tuple[str, str]:
    try:
        t = json.loads(files.read_private(config.SESSIONS_DIR / f"{sid}.json"))
    except (FileNotFoundError, ValueError):
        return "", ""
    return str(t.get("session_no", "")), str(t.get("date", ""))


def _cells(instrument: str, data: dict) -> dict:
    if instrument == assessments.BSRS5:
        out = {f"bsrs5_item{i + 1}": v for i, v in enumerate(data["items"])}
        out.update(bsrs5_suicide_item=data.get("suicide_item"), bsrs5_total=data.get("total"))
        return out
    out = {}
    for i, item in enumerate(data["items"], start=1):
        out[f"clinician_item{i}_score"] = item.get("score")  # None (未評估) stays an empty cell
        out[f"clinician_item{i}_basis"] = item.get("basis")
        out[f"clinician_item{i}_involves"] = ";".join(item.get("involves") or [])  # ids only; the "other" text is never read
    return out


def _current_rows() -> list[tuple]:
    with store.connect() as c:
        return c.execute("SELECT client_id, session_id, instrument, data FROM assessments WHERE superseded = 0 "
                         "ORDER BY client_id, session_id, instrument").fetchall()


def build(by: str) -> Built:
    key = _key()
    out = io.StringIO(newline="")
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(HEADER)
    records = []
    for client_id, sid, instrument, raw in _current_rows():
        no, day = _session_facts(sid)
        cells = _cells(instrument, json.loads(crypto.open_(raw)))
        records.append((client_code(client_id, key), int(no) if no.isdigit() else 10**9, no, day, instrument,
                        ["" if cells.get(h) is None else cells[h] for h in HEADER[4:]]))
    for code, _, no, day, instrument, rest in sorted(records, key=lambda r: (r[0], r[1], r[4])):
        w.writerow([code, no, day, instrument] + rest)
    body = ("\ufeff" + out.getvalue()).encode("utf-8")  # BOM so Excel opens it as UTF-8
    export_id = "EX" + secrets.token_hex(6).upper()
    row = (export_id, "", "csv", hashlib.sha256(body).hexdigest(), by, store.now(), "downloaded", None, None, None)
    with store.connect() as c:
        c.execute("INSERT INTO exports (export_id, session_id, format, note_sha256, exported_by, exported_at, status, "
                  "archived_by, archived_at, archive_ref) VALUES (?,?,?,?,?,?,?,?,?,?)", row)
        store._audit(c, "research_export", f"rows={len(records)}")
    return Built("haven-research.csv", "text/csv; charset=utf-8", body, len(records))

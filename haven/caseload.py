"""個案量總覽 (ticket 09): one row per client the signed-in user may open, with the latest session
date, the latest BSRS-5 total and item 6, the latest CGI-S (CLINICIAN6 item 6) and the direction
against the previous scored session. Reads the current ``assessments`` rows only; a value that was
never entered is None (the page shows 「—」), never 0. The caller decides which clients to pass."""

import json

from . import crypto, store
from .assessments import BSRS5, CLINICIAN6
from .transcript import load_transcript

CGI_ITEM = 5  # CLINICIAN6 item 6, index 5


def direction(latest, previous):
    """'up' / 'down' / 'same' from the two most recent scored values; None with fewer than two."""
    if latest is None or previous is None:
        return None
    return "up" if latest > previous else "down" if latest < previous else "same"


def _current_rows(client_ids: list[str]) -> dict:
    """{(client_id, session_id, instrument): data} for current revisions."""
    if not client_ids:
        return {}
    marks = ",".join("?" * len(client_ids))
    with store.connect() as c:
        rows = c.execute(
            f"SELECT client_id, session_id, instrument, data FROM assessments WHERE superseded = 0 AND client_id IN ({marks})",
            client_ids).fetchall()
    return {(r[0], r[1], r[2]): json.loads(crypto.open_(r[3])) for r in rows}


def _date(session_id: str):
    try:
        return load_transcript(session_id).date
    except (OSError, KeyError, ValueError):
        return None


def _series(sessions, rows, client_id, pick):
    """The client's scored values in session order, as [(session_id, value)]."""
    out = []
    for sid in sessions:
        v = pick(rows, client_id, sid)
        if v is not None:
            out.append((sid, v))
    return out


def _bsrs_total(rows, cid, sid):
    d = rows.get((cid, sid, BSRS5))
    return None if d is None else d["total"]


def _cgi(rows, cid, sid):
    d = rows.get((cid, sid, CLINICIAN6))
    return None if d is None else d["items"][CGI_ITEM]["score"]


def build(clients: list[dict]) -> list[dict]:
    rows = _current_rows([c["id"] for c in clients])
    out = []
    for c in clients:
        cid, sessions = c["id"], c.get("sessions", [])
        bsrs = _series(sessions, rows, cid, _bsrs_total)
        cgi = _series(sessions, rows, cid, _cgi)
        last_bsrs = rows.get((cid, bsrs[-1][0], BSRS5)) if bsrs else None
        out.append({
            "client_id": cid,
            "alias": c.get("alias"),
            "last_session_date": _date(sessions[-1]) if sessions else None,
            "bsrs5_total": bsrs[-1][1] if bsrs else None,
            "bsrs5_item6": last_bsrs["suicide_item"] if last_bsrs else None,
            "bsrs5_direction": direction(bsrs[-1][1], bsrs[-2][1]) if len(bsrs) > 1 else None,
            "cgi_s": cgi[-1][1] if cgi else None,
            "cgi_s_direction": direction(cgi[-1][1], cgi[-2][1]) if len(cgi) > 1 else None,
        })
    # Default order: CGI-S high to low, clients with no CGI-S last, then by id.
    out.sort(key=lambda r: (r["cgi_s"] is None, -(r["cgi_s"] or 0), r["client_id"]))
    return out

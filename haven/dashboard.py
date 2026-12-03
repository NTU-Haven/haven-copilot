"""One client's long-term picture (ticket 07): the questionnaires of every session in a row.

Read from the ``assessments`` table (current rows only) and the stored transcripts, which
give each session its number and date. The X axis is the session number. Nothing is written.

Always present (the scales and this page are always open): the BSRS-5 total and its item 6 as
two series, and each of the six CLINICIAN6 items as its own series (未評估 is ``None``, a gap, never
0 or 1; the six are never added up). Only with HAVEN_CLINICAL_AIDS on are there ``alerts``, an
``outcome`` block, the clinical cut-off and the bands; with it off the response has none of those
keys and the page draws no colour and no threshold line.
"""

from __future__ import annotations

import json

from . import assessments, config, crypto, store
from .agents import outcome
from .transcript import load_transcript


def _rows(client_id: str) -> dict[str, list[tuple]]:
    with store.connect() as c:
        found = c.execute("SELECT instrument, session_id, revision, data FROM assessments "
                          "WHERE client_id = ? AND superseded = 0", (client_id,)).fetchall()
    out: dict[str, list] = {name: [] for name in assessments.INSTRUMENTS}
    for instrument, session_id, revision, data in found:
        try:
            t = load_transcript(session_id)
        except (FileNotFoundError, KeyError, ValueError):
            continue  # a scale whose session file is gone has no place on the axis
        out[instrument].append((t.session_no, t.date, session_id, revision, json.loads(crypto.open_(data))))
    for rows in out.values():
        rows.sort(key=lambda r: (r[0], r[2]))
    return out


def bsrs5_history(client_id: str) -> list[dict]:
    """The shape the outcome agent reads: [{session, date, score, suicide_item, session_id}]."""
    return [{"session": no, "date": date, "score": d["total"], "suicide_item": d["suicide_item"], "session_id": sid}
            for no, date, sid, _, d in _rows(client_id)[assessments.BSRS5]]


def _sessions(client: dict) -> list[dict]:
    out = []
    for sid in client.get("sessions", []):
        try:
            t = load_transcript(sid)
        except (FileNotFoundError, KeyError, ValueError):
            continue
        out.append({"session_id": sid, "session_no": t.session_no, "date": t.date, "signed": store.get_signature(sid) is not None})
    return sorted(out, key=lambda s: (s["session_no"], s["session_id"]))


def build(client: dict) -> dict:
    found = _rows(client["id"])
    spec = assessments.definitions()
    bsrs = [{"session_id": sid, "session_no": no, "date": date, "revision": rev,
             "total": d["total"], "suicide_item": d["suicide_item"]} for no, date, sid, rev, d in found[assessments.BSRS5]]
    items = []
    for i, item in enumerate(assessments.CLINICIAN_ITEMS):
        points = []
        for no, date, sid, rev, d in found[assessments.CLINICIAN6]:
            raw = d["items"][i]
            points.append({"session_id": sid, "session_no": no, "date": date, "revision": rev,
                           "score": raw["score"], "basis": raw["basis"], "involves": raw["involves"]})
        items.append({"no": item["no"], "title": item["title"], "involves": item["involves"], "points": points})
    out = {
        "client_id": client["id"],
        "alias": client.get("alias", ""),
        "clinical_aids": config.CLINICAL_AIDS,
        "sessions": _sessions(client),
        "bsrs5": {"name": spec[assessments.BSRS5]["name"], "max": outcome.MEASURES["BSRS5"]["max"],
                  "suicide_max": assessments.BSRS5_MAX, "points": bsrs},
        "clinician6": {"name": spec[assessments.CLINICIAN6]["name"], "min": 1, "max": 7,
                       "bases": assessments.CLINICIAN_BASES, "unrated_label": assessments.CLINICIAN_UNRATED, "items": items},
    }
    if config.CLINICAL_AIDS:
        report = outcome.OutcomeAgent().run(client)
        out["alerts"] = report["alerts"]
        out["outcome"] = report
        out["bsrs5"]["clinical_cutoff"] = outcome.MEASURES["BSRS5"]["clinical_cutoff"]
        out["bsrs5"]["bands"] = [{"from": floor, "label": label} for floor, label in outcome.MEASURES["BSRS5"]["bands"]]
        out["bsrs5"]["note"] = outcome.MEASURES["BSRS5"]["note"]
    return out

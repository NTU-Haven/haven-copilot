"""Keeps, in one step, the draft sentences whose only problem is a model-guessed speaker (UX round 1, ticket 02).

The verifier marks a sentence ``weak`` with ``SPEAKER_GUESSED`` when everything else
supports it but a cited line's speaker was guessed by the local model. A therapist who
has listened to the recording can keep all of those at once. Nothing else is kept this
way: unsupported sentences (來源不足 / 找不到來源), sentences flagged for any other reason,
sentences with no citation and server-made score lines stay one-by-one decisions. The
effect is the same as pressing 「保留此句」 on each: ``confirmed_by_therapist``; signing
checks every sentence again on the server as before.
"""

from __future__ import annotations

from . import human_fields
from .agents.verifier import SPEAKER_GUESSED


def eligible(sentence: dict) -> bool:
    return (sentence.get("status") == "weak"
            and sentence.get("reason") == SPEAKER_GUESSED
            and bool(sentence.get("evidence"))
            and not sentence.get("confirmed_by_therapist")
            and sentence.get("source") not in ("measure", human_fields.THERAPIST)
            and bool((sentence.get("text") or "").strip()))


def count(note: dict) -> int:
    return sum(1 for items in note.get("sections", {}).values() for s in items if eligible(s))


def keep_speaker_guessed(note: dict) -> int:
    """Marks the eligible sentences of a stored draft (a dict) as kept; returns how many."""
    kept = 0
    for items in note.get("sections", {}).values():
        for s in items:
            if eligible(s):
                s["confirmed_by_therapist"] = True
                kept += 1
    return kept

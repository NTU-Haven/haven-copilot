"""Saving the working draft without verifying it (ticket 09: sign-out must not
wait for the model).

The page sends the edited draft with ``verify: false``. The server keeps the
sentences, citations and confirmations (same rules as a verified save) and marks
the draft ``verifier_version = UNVERIFIED``. The next ``open`` sees a stale
version, so ``Orchestrator.refresh`` verifies it then. Signing never trusts a
saved verdict; it checks again itself.
"""

from __future__ import annotations

from . import signing, store
from .models import to_dict

UNVERIFIED = "unverified"


def wants_save_only(payload) -> bool:
    return isinstance(payload, dict) and payload.get("verify") is False


def save_unverified(sid: str, result: dict, payload: dict, measures: list[str]) -> None:
    """Replaces ``result["note"]`` with the browser's sentences, with no verifier
    and no model call, and marks the verification as out of date."""
    note, _ = signing.note_from_payload(sid, payload, result["note"]["template"], result["note"].get("engine", ""), measures)
    result.setdefault("ai_note", result["note"])
    result["note"] = to_dict(note)
    verification = dict(result.get("verification") or {})
    verification["verifier_version"] = UNVERIFIED
    result["verification"] = verification
    result["draft_saved_at"] = store.now()

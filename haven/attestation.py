"""The therapist's statement that a field was not discussed (Design A ticket 10, DESIGN.md §6.4).

A template field with ``attest_empty`` (QUAL 安全相關敘述) may be signed empty only when the
therapist has said so: 「心理師確認本次會談未談及安全相關內容」. The system never says it on its
own: an empty field is only empty until the therapist chooses 〔本次會談未談及〕 or writes in it.

The page sends the keys it states this for as ``not_discussed`` (a list) with each save and with
the sign request. The server keeps a statement only for a field that is empty in the note it
saves, and it records who and when itself; writing a sentence in the field drops it. Signing
checks again from the signed note and refuses while an ``attest_empty`` field is empty and not
stated. The statement goes into the signed note (``attestations``), the audit log (ids only)
and the export, which prints the sentence instead of （無）.
"""

from __future__ import annotations

from . import store, templates

STATEMENT = {"SAFETY": "心理師確認本次會談未談及安全相關內容"}
DEFAULT_STATEMENT = "心理師確認本次會談未談及此項內容"


def statement(key: str) -> str:
    return STATEMENT.get(key, DEFAULT_STATEMENT)


def fields(template_id) -> list[str]:
    """Keys of the fields whose emptiness the therapist must state."""
    tpl = templates.find(template_id)
    return [f.key for f in tpl.fields if f.attest_empty] if tpl else []


def empty(note: dict, key: str) -> bool:
    return not any((s.get("text") or "").strip() for s in (note.get("sections") or {}).get(key, []))


def requested(payload) -> set[str]:
    raw = payload.get("not_discussed") if isinstance(payload, dict) else None
    return {k for k in raw if isinstance(k, str)} if isinstance(raw, list) else set()


def update(result: dict, payload, by: str) -> list[str]:
    """Sets result["attestations"] from what the page asked, for the saved note. Keeps the time
    of a statement made earlier; returns the keys stated now for the first time (for the audit)."""
    note = result["note"]
    asked = requested(payload)
    before = result.get("attestations") or {}
    now: dict[str, dict] = {}
    new: list[str] = []
    for key in fields(note.get("template")):
        if key in asked and empty(note, key):
            now[key] = before.get(key) or {"by": by, "at": store.now()}
            if key not in before:
                new.append(key)
    result["attestations"] = now
    return new


def missing(note: dict, attestations: dict | None) -> list[str]:
    """attest_empty fields that are empty and not stated: each is one place to handle."""
    stated = attestations or {}
    return [k for k in fields(note.get("template")) if empty(note, k) and k not in stated]


def for_signing(note: dict, payload, draft: dict | None, signed_by: str) -> tuple[dict, list[str]]:
    """(the statements the signed note carries, the fields still missing one). Decided from the
    signed note's own sentences; a statement for a field with words in it is dropped."""
    asked = requested(payload)
    draft = draft or {}
    out: dict[str, dict] = {}
    left: list[str] = []
    for key in fields(note.get("template")):
        if not empty(note, key):
            continue
        if key in asked:
            earlier = draft.get(key) or {}
            out[key] = {"by": earlier.get("by") or signed_by, "at": earlier.get("at") or store.now(), "statement": statement(key)}
        else:
            left.append(key)
    return out, left

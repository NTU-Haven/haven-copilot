"""The signing gate, decided on the server from the server's own data.

The browser sends the note the therapist wants to sign: the sentence texts, the
segments each one cites, which flagged sentences the therapist confirmed, and
which risk cues the therapist chose to leave out (with a reason). Everything
else is worked out here: a ``status``, ``support``, ``source`` or
``must_confirm`` sent by the browser is ignored.
"""

from __future__ import annotations

import hashlib
import json

from . import attestation, bulk_keep, config, human_fields, store, templates
from .agents.verifier import VERIFIER_VERSION, Verifier
from .models import Note, NoteSentence, Transcript, to_dict

GATED_LEVELS = ("high", "critical")
MAX_TEXT = 2000
MAX_REASON = 500


class BadNote(ValueError):
    """The payload is not a note (wrong types); answered with 400. ``zh`` is the message the page shows, if specific."""

    def __init__(self, message, zh=None):
        super().__init__(message)
        self.zh = zh


def transcript_sha256(session_id: str) -> str:
    """Hash of the transcript's text, not of the file: the same whether the file
    is encrypted or not, so encrypting old data keeps old signatures valid."""
    from .files import read_private

    return hashlib.sha256(read_private(config.SESSIONS_DIR / f"{session_id}.json").encode("utf-8")).hexdigest()


def note_sha256(note: dict) -> str:
    return hashlib.sha256(json.dumps(note, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _key(text: str, evidence: list[int]) -> tuple[str, str]:
    return text, json.dumps(evidence)


def remember(session_id: str, note: Note, llm_failed: bool = False, by_model: bool = False) -> None:
    """Stores the server's verdict on each transcript sentence of ``note``.
    ``by_model``: a local model was there to rule on the sentences the rules
    could not settle. A verdict made without one is not reused by a check that
    has a model, so turning the model on later does change the result."""
    verdicts = {}
    for s in note.sentences():
        if s.source in ("measure", human_fields.THERAPIST) or s.status == "unchecked":
            continue
        if llm_failed and s.status != "supported":
            continue  # the model did not answer: ask again next time
        verdicts[_key(s.text, s.evidence)] = {"status": s.status, "support": s.support, "reason": s.reason,
                                              "model_rejected": s.model_rejected, "by_model": by_model and not llm_failed,
                                              "check": s.check, "rule": s.rule, "mismatch": s.mismatch}
    if verdicts:
        store.save_verdicts(session_id, transcript_sha256(session_id), VERIFIER_VERSION, verdicts)


MAX_ISSUES_ERROR = "an issue note has at most {n} issues"


def parse_issues(raw) -> list[dict]:
    """The issue list the browser sent (label, other_name): every label must be in the vocabulary,
    at most MAX_ISSUES besides 其他約定, which may appear once and only last. 其他約定 is always
    present in the result (the fixed last card)."""
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        raise BadNote("note.issues must be a list")
    out = []
    for i in raw:
        if not isinstance(i, dict) or not isinstance(i.get("label"), str):
            raise BadNote("each issue needs a label")
        label = i["label"].strip()
        if label not in templates.ISSUE_LABELS and label != templates.OTHER_AGREEMENTS:
            raise BadNote(f"issue label {label!r} is not in the vocabulary", f"議題「{label}」不在詞表內，請從清單選擇。")
        other = i.get("other_name", "")
        if other is None:
            other = ""
        if not isinstance(other, str) or len(other.strip()) > templates.MAX_OTHER_NAME:
            raise BadNote(f"other_name must be a short text (at most {templates.MAX_OTHER_NAME} characters)")
        entry = {"label": label}
        if other.strip() and label == templates.OTHER_LABEL:
            entry["other_name"] = other.strip()
        out.append(entry)
    agreements = [n for n, i in enumerate(out) if i["label"] == templates.OTHER_AGREEMENTS]
    if agreements and (len(agreements) > 1 or agreements[0] != len(out) - 1):
        raise BadNote("其他約定 must be the last issue, and appear once", "「其他約定」必須是最後一個議題，而且只能有一個。")
    if len(out) - len(agreements) > templates.MAX_ISSUES:
        raise BadNote(MAX_ISSUES_ERROR.format(n=templates.MAX_ISSUES), f"一次會談最多 {templates.MAX_ISSUES} 個議題，請合併或刪除一些。")
    if not agreements:
        out.append({"label": templates.OTHER_AGREEMENTS})
    return out


def check_issue_structure(note: Note) -> None:
    """The rule for signing an issue note: every issue besides 其他約定 has at least one P sentence.
    (Labels, the limit of six and the roles are already checked when the payload is read.)"""
    tpl = templates.find(note.template)
    if tpl is None or not tpl.issues_field:
        return
    for n, issue in enumerate(note.issues):
        if issue["label"] == templates.OTHER_AGREEMENTS:
            continue
        if not any(s.issue == n and s.pie == "P" for s in note.sections.get(tpl.issues_field, [])):
            name = issue.get("other_name") or issue["label"]
            raise BadNote(f"issue {name!r} has no P sentence", f"議題「{name}」沒有 P（個案陳述）的句子。請補寫，或刪除這個議題。")


def note_from_payload(session_id: str, payload, template: str, engine: str, measures: list[str], with_model: bool = False) -> tuple[Note, list[str]]:
    """Builds the note to check from what the browser sent. Returns the note and the
    texts sent as score lines that are not the server's score lines. With
    ``with_model``, a cached verdict the rules alone reached (other than
    "supported") is set aside so the model gets its turn."""
    if not isinstance(payload, dict) or not isinstance(payload.get("sections"), dict):
        raise BadNote("note.sections must be an object")
    if payload.get("template") is not None:
        template = payload["template"]  # an id that is not registered is a 400, never a silent fallback
    tpl = templates.get(template)
    template = tpl.id
    known = store.get_verdicts(session_id, transcript_sha256(session_id), VERIFIER_VERSION)
    sections: dict[str, list[NoteSentence]] = {k: [] for k in tpl.keys}
    issues = parse_issues(payload.get("issues")) if tpl.issues_field else []
    forged: list[str] = []
    for key, items in payload["sections"].items():
        if key not in sections:
            raise BadNote(f"section {key!r} is not part of a {template} note")
        if not isinstance(items, list):
            raise BadNote(f"section {key} must be a list")
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("text", ""), str):
                raise BadNote("each sentence must be an object with a text")
            text = item.get("text", "").strip()
            if not text:
                continue
            if len(text) > MAX_TEXT:
                raise BadNote("sentence too long")
            evidence = item.get("evidence", [])
            if not isinstance(evidence, list) or not all(isinstance(e, int) and not isinstance(e, bool) for e in evidence):
                raise BadNote("evidence must be a list of segment numbers")
            confirmed = item.get("confirmed_by_therapist") is True
            keep_reason = item.get("keep_reason", "")
            if not isinstance(keep_reason, str) or len(keep_reason) > MAX_REASON:
                raise BadNote("keep_reason must be a short text")
            pie, issue = "", None
            if key == tpl.issues_field:  # an issue sentence: its role and its issue are the browser's to set, within the rules
                pie, issue = item.get("pie"), item.get("issue")
                if pie not in templates.PIE_ROLES:
                    raise BadNote("pie must be P, I or E", "議題句子的角色必須是 P、I 或 E。")
                if not isinstance(issue, int) or isinstance(issue, bool) or not 0 <= issue < len(issues):
                    raise BadNote("each issue sentence needs the index of its issue")
                if issues[issue]["label"] == templates.OTHER_AGREEMENTS and pie != "I":
                    raise BadNote("其他約定 holds only I sentences", "「其他約定」只能放 I（心理師處遇）的句子。")
            if text in measures and not evidence:
                sections[key].append(NoteSentence(text, [], source="measure"))
                continue
            if item.get("source") == "measure":
                forged.append(text)
            s = NoteSentence(text, evidence, confirmed_by_therapist=confirmed,
                             keep_reason=keep_reason.strip() if confirmed and not evidence else "", pie=pie, issue=issue)
            seen = known.get(_key(text, evidence))
            if seen and pie and seen.get("rule") == "speaker_mismatch":
                seen = None  # that verdict depends on the role this sentence had then
            if seen and with_model and not seen.get("by_model") and seen["status"] != "supported":
                seen = None
            if item.get("source") == "measure":
                s.source = "measure"  # the verifier turns it into an unsupported claim
            elif seen:
                s.status, s.support, s.reason, s.model_rejected = seen["status"], seen["support"], seen["reason"], bool(seen.get("model_rejected"))
                s.check, s.rule, s.mismatch = seen.get("check", ""), seen.get("rule", ""), seen.get("mismatch") or {}
            sections[key].append(s)
    note = Note(template, sections, engine, issues=issues)
    human_fields.mark_therapist_authored(note)
    return note, forged


def uncovered_risk(risk: dict, note: Note | dict, dismissals: list[dict] = ()) -> list[dict]:
    """High-level risk cues that no note sentence cites and the therapist has not
    left out with a reason. A note that leaves a disclosure out can read as if
    the therapist never heard it, so these block signing. No report (the clinical
    aids are off) means nothing to cover."""
    if not risk:
        return []
    if isinstance(note, Note):
        cited = {e for s in note.sentences() for e in s.evidence}
    else:
        cited = {e for items in note.get("sections", {}).values() for s in items for e in s.get("evidence", [])}
    left_out = {d["segment_id"] for d in dismissals}
    out, seen = [], set()
    for f in risk.get("flags", []):
        seg = f["segment_id"]
        if f["level"] in GATED_LEVELS and seg not in cited and seg not in left_out and seg not in seen:
            seen.add(seg)
            out.append({"segment_id": seg, "category": f["category"], "level": f["level"], "quote": f["quote"]})
    return out


def parse_dismissals(raw) -> list[dict]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise BadNote("risk_dismissals must be a list")
    out = []
    for d in raw:
        if not isinstance(d, dict) or not isinstance(d.get("segment_id"), int) or isinstance(d.get("segment_id"), bool):
            raise BadNote("each risk dismissal needs a segment_id")
        reason = d.get("reason")
        if not isinstance(reason, str) or len(reason.strip()) < 2 or len(reason) > 500:
            raise BadNote("each risk dismissal needs a written reason")
        out.append({"segment_id": d["segment_id"], "reason": reason.strip()})
    return out


def needs_therapist(status: str, must_confirm: bool, confirmed: bool) -> bool:
    """The one rule for a sentence that stops signing (web/app.js isBlocking is its copy):
    unchecked, unsupported, or held for confirmation, unless the therapist kept it."""
    return status not in ("supported", "weak", "unsupported") or ((status == "unsupported" or must_confirm) and not confirmed)


def blocking_sentences(note: Note) -> list[NoteSentence]:
    """Sentences that stop signing: unchecked, unsupported, or held for
    confirmation, unless the therapist confirmed that exact sentence. A kept
    sentence with no citation may carry the therapist's basis (``keep_reason``);
    since the third feedback round it is optional (developer feedback, 2026-11-29)."""
    return [s for s in note.sentences() if needs_therapist(s.status, s.must_confirm, s.confirmed_by_therapist)]


def pending(note: dict, review_status: str, risk_uncovered: list | None = None, attestations: dict | None = None) -> dict:
    """What needs the therapist before signing, counted once (DESIGN.md §7, Design A ticket 06):
    each sentence that stops signing (the 待心理師填寫 placeholders among them), the transcript
    when it was corrected after the last review, each high-level risk cue not yet in the note
    (only with the clinical aids on), and the guessed speakers as one place (ticket 09,
    DESIGN.md §6.3): the sentences held only because a cited line's speaker was guessed
    (bulk_keep.eligible) are not counted one by one. The page counts the same on what it shows
    (web/app.js pendingItems), plus sentences edited there since the last check, which only
    the browser has; tests/test_priority_parity.py holds the two together. An empty field the
    therapist must state was not discussed (QUAL 安全相關敘述, ticket 10) is one more place each."""
    items = [s for v in (note.get("sections") or {}).values() for s in v]
    held = [s for s in items if bulk_keep.eligible(s)]
    sentences = sum(1 for s in items
                    if s.get("source") != "measure" and (s.get("text") or "").strip() and not bulk_keep.eligible(s)
                    and needs_therapist(s.get("status", "unchecked"), bool(s.get("must_confirm")), bool(s.get("confirmed_by_therapist"))))
    speakers = 1 if held else 0
    review = 1 if review_status == "needs_review" else 0
    risk = len(risk_uncovered or [])
    attest = len(attestation.missing(note, attestations))
    return {"count": sentences + speakers + review + risk + attest, "sentences": sentences, "speakers": speakers,
            "speaker_sentences": len(held), "review": review, "risk": risk, "attest": attest}


def exceptions(note: dict) -> dict:
    """What the therapist answers for at signing (DESIGN.md §6.5, Design A ticket 11): the
    flagged sentences kept anyway (來源不足, 說話者待確認, 找不到來源) and, of those, the ones kept
    with no basis written. The page's sign-off summary counts the same (web/app.js keptFlagged)."""
    kept = [s for v in (note.get("sections") or {}).values() for s in v
            if s.get("source") not in ("measure", human_fields.THERAPIST) and (s.get("text") or "").strip()
            and s.get("status") in ("weak", "unsupported") and s.get("confirmed_by_therapist")]
    return {"kept": len(kept), "kept_no_basis": sum(1 for s in kept if not (s.get("keep_reason") or "").strip())}


def pending_of_draft(result: dict, review_status: str) -> dict:
    """pending() for a stored working draft, with the risk cues the page would show."""
    cues = uncovered_risk(result.get("risk"), result["note"], result.get("draft_dismissals") or []) if config.CLINICAL_AIDS and result.get("risk") else []
    return pending(result["note"], review_status, cues, result.get("attestations"))


def summarize(note: dict) -> dict:
    """Verification summary of a stored (signed) note."""
    claims = [s for items in note["sections"].values() for s in items if s.get("source") not in ("measure", human_fields.THERAPIST)]
    counts = {k: sum(1 for s in claims if s.get("status") == k) for k in ("supported", "weak", "unsupported")}
    n = len(claims)
    return {"total": n, **counts, "supported_ratio": round(counts["supported"] / n, 3) if n else 0.0,
            "verifier_version": VERIFIER_VERSION}


def check(session_id: str, transcript: Transcript, payload, template: str, engine: str, measures: list[str], verifier: Verifier) -> tuple[Note, dict, list[str]]:
    """Re-verifies what the browser sent. Sentences the server has already judged
    (same text, same citations, same transcript, same rules) keep that verdict;
    the rest go through ``verifier``."""
    note, forged = note_from_payload(session_id, payload, template, engine, measures, with_model=verifier.llm is not None)
    verification = verifier.run(note, transcript, measures)
    return note, verification, forged


def signed_form(note: Note, dismissals: list[dict]) -> dict:
    out = to_dict(note)
    out["risk_dismissals"] = dismissals
    return out

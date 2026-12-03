"""Orchestrator agent: runs the specialist agents for one session and assembles the result."""

from __future__ import annotations

import json
import time

from . import config, export, files, human_fields, recap, session_title, signing, store, templates, transcript_edit
from .agents.memory import CaseMemory
from .agents.outcome import OutcomeAgent
from .agents.risk import RiskAgent
from .agents.speakers import SpeakerAgent
from .agents.verifier import VERIFIER_VERSION, Verifier
from .agents.writer import NoteWriter
from .llm import get_llm
from .models import Note, NoteSentence, to_dict
from . import metrics
from .timing import OFF
from .transcript import load_transcript


# Fewer characters than this is a few sentences, not a session: the result carries a warning.
SHORT_TRANSCRIPT = 60


def load_clients() -> list[dict]:
    return json.loads(files.read_private(config.CLIENTS_FILE))


def get_client(client_id: str) -> dict:
    for c in load_clients():
        if c["id"] == client_id:
            return c
    raise KeyError(client_id)


class Orchestrator:
    def __init__(self, llm=None, use_llm: bool = True):
        self.llm = llm if llm is not None else (get_llm() if use_llm else None)
        self.writer = NoteWriter(self.llm)
        self.verifier = Verifier(self.llm)
        self.risk = RiskAgent()
        self.outcome = OutcomeAgent()
        self.memory = CaseMemory(self.llm)
        self.speakers = SpeakerAgent(self.llm)

    @property
    def engine(self) -> str:
        return self.llm.label if self.llm else "rule-based demo"

    def measure_sentences(self, client: dict, session_no: int) -> list[str]:
        """The score lines for one session, built from the questionnaire data. These
        are the only sentences accepted as source="measure". None with the clinical aids off."""
        if not config.CLINICAL_AIDS:
            return []
        return self.outcome.note_sentences(client, session_no)

    def scan_risk(self, transcript) -> dict | None:
        """The risk-cue report for a transcript, or None with the clinical aids off."""
        return to_dict(self.risk.run(transcript)) if config.CLINICAL_AIDS else None

    def outcome_report(self, client: dict) -> dict | None:
        """Outcome alerts and charts from the questionnaire data, or None with the clinical aids off."""
        return self.outcome.run(client) if config.CLINICAL_AIDS else None

    def process_session(self, session_id: str, template: str | None = None) -> dict:
        # A signed note is the record. Nothing that could replace what the
        # therapist sees for that session runs after signing.
        if store.get_signature(session_id):
            raise store.AlreadySignedError(session_id)
        # A recap (haven/recap.py) is drafted as QUAL unless the request names a template.
        template = template or (recap.default_template() if recap.mode_of(session_id) == recap.RECAP else templates.default_id())
        tpl = templates.require_enabled(template)  # UnknownTemplate / TemplateNotEnabled before anything runs
        timings: dict[str, float] = {}

        def timed(name, fn, *args):
            t0 = time.perf_counter()
            out = fn(*args)
            timings[name] = round((time.perf_counter() - t0) * 1000, 1)
            return out

        transcript = timed("asr", load_transcript, session_id)
        client = get_client(transcript.client_id)
        transcript.client_age = client.get("age")
        with metrics.agent("writer"):
            note = timed("writer", self.writer.run, transcript, tpl.id)
        # Scores go into the template's measures field from the questionnaire data
        # itself, so the model never restates (and never misstates) a number.
        measures = self.measure_sentences(client, transcript.session_no)
        if tpl.measures_field and measures:
            scores = [NoteSentence(text, [], source="measure") for text in measures]
            note.sections[tpl.measures_field] = scores + note.sections.get(tpl.measures_field, [])
        with metrics.agent("verifier"):
            verification = timed("verifier", self.verifier.run, note, transcript, measures)
        # With the clinical aids off these do not run and the result holds None.
        risk = timed("risk", self.scan_risk, transcript) if config.CLINICAL_AIDS else None
        outcome = timed("outcome", self.outcome_report, client) if config.CLINICAL_AIDS else None

        spoken = sum(len(s.text) for s in transcript.segments)
        short = [f"逐字稿很短（{len(transcript.segments)} 段、{spoken} 字），請確認這是完整的會談錄音。"] if spoken < SHORT_TRANSCRIPT else []
        result = {
            "session_id": session_id,
            "client_id": client["id"],
            "session_no": transcript.session_no,
            "date": transcript.date,
            "simulated": transcript.simulated,
            # Which template definition the draft was written from (the note itself carries the id too).
            "template_id": tpl.id,
            "template_version": tpl.version,
            # What actually wrote this draft: the model's name, or the rule engine when the model did not answer.
            "engine": note.engine,
            "warnings": short + note.warnings + verification.get("warnings", []),
            "transcript": [to_dict(s) for s in transcript.segments],
            "note": to_dict(note),
            "verification": verification,
            "risk": risk,
            # High-level risk cues no note sentence cites yet; signing waits for them.
            "risk_uncovered": signing.uncovered_risk(risk, note),
            "outcome": outcome,
            "timings_ms": timings,
        }
        transcript_edit.start_draft(result, session_id)  # generated_from / reviewed_against transcript_revision
        store.save_result(session_id, result)
        signing.remember(session_id, note, verification.get("llm_failed", False), by_model=self.verifier.llm is not None)
        store.audit("process_session", f"{session_id} engine={note.engine}" + (f" configured={self.engine}" if note.engine != self.engine else "")
                    + ("; verifier: local model did not answer" if verification.get("llm_failed") else ""))
        return result

    def refresh(self, result: dict) -> dict:
        """Re-checks a stored draft written under older verifier rules: the note
        text is kept, every sentence is verified again and the risk cues are
        scanned again."""
        session_id = result["session_id"]
        transcript = load_transcript(session_id)
        client = get_client(transcript.client_id)
        transcript.client_age = client.get("age")
        measures = self.measure_sentences(client, transcript.session_no)
        stored = result["note"]
        note = Note(stored["template"], {
            k: [NoteSentence(s["text"], list(s.get("evidence", [])), source="measure" if s["text"] in measures and not s.get("evidence") else "transcript",
                             # The therapist's own confirmations in a saved working draft survive a re-check.
                             confirmed_by_therapist=s.get("confirmed_by_therapist") is True,
                             keep_reason=s.get("keep_reason", "") if isinstance(s.get("keep_reason"), str) else "",
                             origin=s.get("origin") if s.get("origin") in ("ai", "ai_edited", "human") else "ai",
                             pie=s.get("pie", ""), issue=s.get("issue"))
                for s in items]
            for k, items in stored["sections"].items()
        }, stored.get("engine", ""), stored.get("warnings", []), issues=stored.get("issues", []))
        human_fields.mark_therapist_authored(note)
        result["verification"] = self.verifier.run(note, transcript, measures)
        result["note"] = to_dict(note)
        result["risk"] = self.scan_risk(transcript)
        result["risk_uncovered"] = signing.uncovered_risk(result["risk"], note)
        result["warnings"] = stored.get("warnings", []) + result["verification"].get("warnings", [])
        store.save_result(session_id, result)
        signing.remember(session_id, note, result["verification"].get("llm_failed", False), by_model=self.verifier.llm is not None)
        store.audit("reverify_stored_draft", f"{session_id} verifier={VERIFIER_VERSION}")
        return result

    def sessions_meta(self, client: dict, timings=OFF) -> list[dict]:
        """One line per session for the client page: when it was, whether it is
        simulated, and how far its note has got. Read from files and the store only."""
        out = []
        for session_id in client.get("sessions", []):
            try:
                with timings.step("transcripts"):
                    t = load_transcript(session_id)
            except (OSError, ValueError, KeyError, TypeError):
                out.append({"session_id": session_id, "missing": True})
                continue
            with timings.step("results"):
                result = store.get_result(session_id)
                signature = store.get_signature(session_id)
                signed = signature is not None
                export_status = export.status(session_id)
                title = session_title.get(session_id)
                # The same count as the session page's status line (Design A ticket 06).
                pending = None
                if result is not None and not signed:
                    pending = signing.pending_of_draft(result, transcript_edit.review_status(result, transcript_edit.revision(session_id), False))["count"]
            out.append({
                "session_id": session_id, "session_no": t.session_no, "date": t.date, "simulated": t.simulated,
                "title": title,
                "processed": result is not None, "signed": signed, "pending": pending,
                # 「已由○○簽核 11/30」 on the client page (Design A ticket 13)
                "signed_by": signature["signed_by"] if signature else None,
                "signed_at": signature["signed_at"] if signature else None,
                "export_status": export_status,
                "risk_level": (result.get("risk") or {}).get("level") if result and config.CLINICAL_AIDS else None,
            })
        return out

    def last_signed_plan(self, client: dict) -> dict | None:
        """The plan section of the client's most recent signed note, for the client page's
        「上次計畫」 (DESIGN.md §4.3). Signed notes only: a draft's plan is not quoted. None when
        the client has no signed note, so the page shows no heading at all."""
        for session_id in reversed(client.get("sessions", [])):
            signature = store.get_signature(session_id)
            if not signature:
                continue
            note = store.get_signed_note(session_id) or {}
            field = templates.plan_field(note.get("template") or "")
            items = (note.get("sections") or {}).get(field.key, []) if field else []
            result = store.get_result(session_id) or {}
            return {"session_id": session_id, "session_no": result.get("session_no"), "date": result.get("date"),
                    "signed_by": signature["signed_by"], "signed_at": signature["signed_at"],
                    "label": field.label if field else "計畫",
                    "sentences": [s["text"] for s in items if (s.get("text") or "").strip()]}
        return None

    def brief(self, client_id: str, client: dict | None = None, timings=OFF) -> dict:
        """Pre-session brief: last plan, last risk picture, outcome alerts.
        ``client`` is the record the caller already loaded: clients.json is read and
        decrypted once per request."""
        if client is None:
            with timings.step("clients_json"):
                client = get_client(client_id)
        # Uses stored results only, so opening a client never waits on the model.
        # The newest session may not have a note yet (just uploaded, never opened):
        # the brief then comes from the most recent session that has one, and says so.
        last, not_processed = None, []
        for session_id in reversed(client.get("sessions", [])):
            with timings.step("results"):
                last = store.get_result(session_id)
            if last:
                break
            not_processed.insert(0, session_id)
        plan = []
        if last:
            # Prefer the signed note; otherwise show only sentences the verifier backed.
            with timings.step("results"):
                signed = store.get_signed_note(last["session_id"])
            sections = (signed or last["note"])["sections"]
            plan = [s["text"] for s in sections.get("P", []) if signed or s.get("status") == "supported"]
        sessions_meta = self.sessions_meta(client, timings)
        with timings.step("results"):
            last_plan = self.last_signed_plan(client)
        with timings.step("outcome"):
            outcome = self.outcome.run(client)
        return {
            "client": client,
            "last_session": last and {
                "session_id": last["session_id"],
                "session_no": last["session_no"],
                "date": last["date"],
                "risk_level": (last.get("risk") or {}).get("level") if config.CLINICAL_AIDS else None,
            },
            "plan": plan,
            "last_plan": last_plan,
            "sessions_meta": sessions_meta,
            # Sessions after ``last_session`` with no note yet; the brief does not cover them.
            "not_processed": not_processed,
            "outcome": self.outcome_report(client),
        }

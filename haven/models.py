"""Shared data structures passed between Haven agents."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class Segment:
    id: int
    start: float
    end: float
    speaker: str  # "therapist" | "client" | "unknown"
    text: str
    # Four values:
    #   "script":    from a prepared transcript; the label is known.
    #   "confirmed": uploaded audio; the therapist checked the label against the recording.
    #   "model":     guessed by the local LLM from the words, for uploaded audio.
    #   "none":      uploaded audio the speaker agent did not label (no model, or no
    #                usable answer); ``speaker`` is then "unknown".
    #   "recap":     a post-session recap (haven/recap.py): the therapist alone speaks,
    #                so every line is "therapist" without any guess. Not in CONFIRMED:
    #                the risk scan still reads these lines as what was said about the client.
    # Agents treat only CONFIRMED sources as known.
    speaker_source: str = "script"
    # Set by the first correction of the words (haven/transcript_edit.py): what the
    # ASR heard, never changed afterwards. None for a line never corrected.
    asr_text: str | None = None
    # Who last corrected this line's words or speaker, and when.
    edited_by: str = ""
    edited_at: str = ""
    # Only with HAVEN_ASR_REFINE (haven/asr_refine.py): which engine's words the text is
    # ("whisper", or the Qwen3-ASR model name), and Whisper's own words when they were
    # replaced. None otherwise, and then left out of the saved and served transcript.
    asr_engine: str | None = None
    whisper_text: str | None = None


# Segment fields that exist only for some transcripts; to_dict leaves them out when unset.
_OPTIONAL_SEGMENT_FIELDS = ("asr_engine", "whisper_text")

CONFIRMED = ("script", "confirmed")


@dataclass
class Transcript:
    session_id: str
    client_id: str
    session_no: int
    date: str
    segments: list[Segment]
    simulated: bool = True
    # From the client file, when known. The risk agent uses it for cues that
    # matter differently for a minor (substance use, abuse).
    client_age: int | None = None
    # "session" (a recording of the whole session) or "recap" (the therapist dictating
    # after the session). A transcript file without the key is a session.
    input_mode: str = "session"
    # True when the ASR server gave no timestamps and Haven spread the time by text length
    # (transcript._sentences). Playback shows "time positions are estimates" (ticket 09).
    timestamps_estimated: bool = False

    def by_id(self) -> dict[int, Segment]:
        return {s.id: s for s in self.segments}


@dataclass
class NoteSentence:
    text: str
    evidence: list[int]
    # Filled in by the verifier agent.
    status: str = "unchecked"  # supported | weak | unsupported
    support: float = 0.0
    reason: str = ""
    # "transcript": evidence is segment ids. "measure": the sentence is filled
    # in from questionnaire scores, so there is no transcript line to cite.
    # "therapist": written by the therapist in a human_only field with no citation
    # (the server sets it from the template; the browser cannot claim it).
    source: str = "transcript"
    # A weak sentence that is about risk, or that the local model rejected:
    # signing waits until the therapist confirms it.
    must_confirm: bool = False
    # The local model was asked and said the cited lines do not support the sentence.
    model_rejected: bool = False
    # How the verifier reached a flag (Design A ticket 07, DESIGN.md §6.2): "rule" (a word the
    # cited lines do not have: a time, a number, a pronoun, a negation, or a citation that
    # cannot hold), "similarity" (the words overlap too little, or the model or the speakers
    # leave it open) or "" (passed). ``rule`` names the case; ``mismatch`` holds the words that
    # do not agree: {"sentence": [...], "source": [...]}, for marking them in the quote.
    check: str = ""
    rule: str = ""
    mismatch: dict = field(default_factory=dict)
    # The therapist read a flagged sentence against the transcript and kept it as written.
    confirmed_by_therapist: bool = False
    # A kept sentence that cites no transcript line: what the therapist based it on.
    keep_reason: str = ""
    # Who wrote the sentence: "ai" (as the AI wrote it), "ai_edited" (the therapist
    # changed an AI sentence) or "human". The server sets it on save by comparing
    # with the AI's own draft (haven/regenerate.py); a value sent by a browser is ignored.
    origin: str = "ai"
    # Only for a sentence of an issue field (PIE3 ISSUES): its role "P" | "I" | "E" and the index of
    # its issue in ``Note.issues``. "" and None for every other sentence (left out of the saved dict).
    pie: str = ""
    issue: int | None = None


@dataclass
class Note:
    template: str
    sections: dict[str, list[NoteSentence]]
    engine: str
    # Things the therapist must know about how the draft was made, such as the
    # local model not answering and the rule engine writing it instead.
    warnings: list[str] = field(default_factory=list)
    # The issues of an issue-based note (PIE3): [{"label", "other_name"?}] in note order, 其他約定 last.
    # Empty for every other template (left out of the saved dict).
    issues: list[dict] = field(default_factory=list)

    def sentences(self) -> list[NoteSentence]:
        return [s for items in self.sections.values() for s in items]


@dataclass
class RiskFlag:
    category: str
    level: str  # critical | high | review | info
    segment_id: int
    quote: str
    cue: str
    negated: bool = False
    # True when the line's speaker was guessed by the model, not confirmed.
    speaker_unconfirmed: bool = False
    # What the therapist should consider for this cue, e.g. the reporting duty to assess.
    note: str = ""
    # An unconfirmed speaker's question with "你": likely the therapist asking, so kept at review.
    maybe_therapist: bool = False
    # A known therapist line restating what the client disclosed.
    therapist_reflection: bool = False


@dataclass
class RiskReport:
    level: str
    flags: list[RiskFlag] = field(default_factory=list)
    protective: list[RiskFlag] = field(default_factory=list)
    screening_asked: list[int] = field(default_factory=list)
    safety_actions: list[int] = field(default_factory=list)
    # Filled only when suicide or self-harm cues are present.
    checklist: list[dict] = field(default_factory=list)
    # False for uploaded audio with no confirmed therapist lines: whether the
    # therapist asked about suicide cannot be told from the transcript.
    speakers_confirmed: bool = True


def to_dict(obj) -> dict:
    out = asdict(obj)
    if isinstance(obj, Segment):
        for k in _OPTIONAL_SEGMENT_FIELDS:
            if out[k] is None:
                del out[k]
    elif isinstance(obj, Note):
        if not out["issues"]:
            del out["issues"]
        for items in out["sections"].values():
            for s in items:
                if not s["pie"]:
                    del s["pie"]
                if s["issue"] is None:
                    del s["issue"]
    return out

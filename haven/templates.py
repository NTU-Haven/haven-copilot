"""Template Registry: the note templates as data.

A template is an id, a version, a name and its fields. Each field has a key
(the section key in a note), a label shown in the UI, an ``ai_mode`` and the
instructions the writer sends to the model for it. Adding a template is adding
one definition here (or calling ``register``); the writer, the signing gate and
the server read everything they need about a template from this registry.

``ai_mode``:
  "generate":   the model (or, without one, the rule engine) drafts the field.
  "human_only": the field is never sent to the model. The writer starts it with the
                placeholder sentence 「待心理師填寫」 (haven/human_fields.py), which
                blocks signing until the therapist rewrites or deletes it.

Template-level settings:
  measures_field: where the server puts the questionnaire score lines (None: no scores).
  risk_field:     where a high-level risk line that no sentence cites is added as a
                  quote (None: not added; the signing gate still blocks on it).

``Field.fallback`` names what the rule engine (no model, or a part the model did
not answer) fills the field with: "subjective" (what the client said about
feelings and measures), "assessment" and "plan" (therapist lines), "therapist"
(both of those), "risk" (risk and protective lines), "interview" (one line per exchange: what
the client said, then what the therapist did with it, citing both). None: the rule engine leaves the field empty.
"""

from __future__ import annotations

from dataclasses import dataclass, field

GENERATE = "generate"
HUMAN_ONLY = "human_only"
AI_MODES = (GENERATE, HUMAN_ONLY)
FALLBACKS = ("subjective", "assessment", "plan", "therapist", "risk", "interview", "issues")
DEFAULT = "SOAP"  # the template of the original demo data; the product default is default_id()


def plan_field(template_id: str):
    """The field that holds the plan (SOAP/DAP P, QUAL 後續計畫), or None. The client page
    quotes it from the latest signed note (Design A ticket 13, DESIGN.md §4.3)."""
    try:
        t = get(template_id)
    except UnknownTemplate:
        return None
    return next((f for f in t.fields if f.key == "NEXT" or f.fallback == "plan"), None)


def default_id() -> str:
    """The template a draft uses when the request names none: config.DEFAULT_TEMPLATE
    (HAVEN_DEFAULT_TEMPLATE, PIE unless set)."""
    from . import config
    return config.DEFAULT_TEMPLATE


class TemplateNotEnabled(ValueError):
    """A registered template that HAVEN_TEMPLATES does not open for new drafts; answered with 400."""

    def __init__(self, template_id):
        super().__init__(f"template {template_id!r} is not enabled")
        self.template_id = template_id


def enabled_ids() -> tuple[str, ...]:
    from . import config
    return tuple(config.ENABLED_TEMPLATES)


def enabled_templates() -> list["Template"]:
    """The templates a new draft may use, in HAVEN_TEMPLATES order. Reading an existing
    draft or signed note uses get(), which knows every registered template."""
    return [_REGISTRY[i] for i in enabled_ids() if i in _REGISTRY]


def require_enabled(template_id) -> "Template":
    """get() for a NEW draft: unknown id -> UnknownTemplate, not enabled -> TemplateNotEnabled."""
    t = get(template_id)
    if t.id not in enabled_ids():
        raise TemplateNotEnabled(t.id)
    return t


def config_problems() -> list[str]:
    """What is wrong with HAVEN_TEMPLATES / HAVEN_DEFAULT_TEMPLATE; empty when fine."""
    from . import config
    problems = []
    ids = tuple(config.ENABLED_TEMPLATES)
    if not ids:
        problems.append("HAVEN_TEMPLATES is empty: list at least one template id")
    for i in ids:
        if i not in _REGISTRY:
            problems.append(f"HAVEN_TEMPLATES names an unknown template {i!r} (registered: {', '.join(_REGISTRY)})")
    if config.DEFAULT_TEMPLATE not in ids:
        problems.append(f"the default template {config.DEFAULT_TEMPLATE!r} is not in HAVEN_TEMPLATES ({', '.join(ids)}); "
                        "remove a stale HAVEN_DEFAULT_TEMPLATE or add it to HAVEN_TEMPLATES")
    return problems


class UnknownTemplate(ValueError):
    """No template with this id; answered with 400."""

    def __init__(self, template_id):
        super().__init__(f"unknown template {template_id!r}")
        self.template_id = template_id


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    instructions: str
    ai_mode: str = GENERATE
    fallback: str | None = None
    # Shown under the section title in the UI: what the draft cannot contain.
    hint: str = ""
    # What the page shows for an empty optional human field (QUAL 心理師評估與概念化: 未填寫). An
    # empty generated field shows the usual "no sentences" line, never 未提及 (DESIGN.md §5.4).
    empty: str | None = None
    # A human_only field the therapist may leave empty: it starts with no placeholder and
    # nothing in it blocks signing (developer feedback, 2026-11-29).
    optional: bool = False
    # A generated field that may be signed empty only once the therapist has stated it was not
    # discussed (Design A ticket 10, DESIGN.md §6.4; haven/attestation.py). QUAL 安全相關敘述.
    attest_empty: bool = False
    # An issue field (PIE3 ISSUES): the field is a list of issues, each with P, I and E sentences,
    # kept as one flat sentence list (``pie`` and ``issue`` on each sentence) plus ``Note.issues``.
    issues: bool = False


@dataclass(frozen=True)
class Template:
    id: str
    version: int
    name: str
    fields: tuple[Field, ...]
    measures_field: str | None = None
    risk_field: str | None = None

    @property
    def keys(self) -> tuple[str, ...]:
        return tuple(f.key for f in self.fields)

    @property
    def generated(self) -> tuple[Field, ...]:
        return tuple(f for f in self.fields if f.ai_mode == GENERATE)

    @property
    def issues_field(self) -> str | None:
        """The key of the issue field, or None for a template with flat sentence fields."""
        return next((f.key for f in self.fields if f.issues), None)

    def public(self) -> dict:
        """What the browser needs: ids, labels and hints, not the model instructions."""
        out = {"id": self.id, "version": self.version, "name": self.name,
               "fields": [{"key": f.key, "label": f.label, "ai_mode": f.ai_mode, "hint": f.hint, "empty": f.empty,
                           "optional": f.optional, "attest_empty": f.attest_empty, "issues": f.issues} for f in self.fields]}
        if self.issues_field:
            out.update(issue_labels=list(ISSUE_LABELS), other_label=OTHER_LABEL, other_agreements=OTHER_AGREEMENTS,
                       max_issues=MAX_ISSUES, max_per_cell=MAX_PER_CELL, pie_roles=list(PIE_ROLES))
        return out


_REGISTRY: dict[str, Template] = {}

# --- issue vocabulary (PIE3) -------------------------------------------------------
ISSUE_LABELS = ("工作", "學業", "家庭", "伴侶", "人際", "睡眠", "情緒", "身體健康", "自我認同", "其他")
OTHER_LABEL = "其他"  # a label outside the list becomes this one, the original text kept as other_name
OTHER_AGREEMENTS = "其他約定"  # the fixed last card: referrals, next appointment; its sentences are all I
MAX_ISSUES = 6  # per note, 其他約定 not counted
MAX_PER_CELL = 3  # sentences in one P, I or E cell (constrains the model's reply only)
MAX_OTHER_NAME = 20
PIE_ROLES = ("P", "I", "E")


def register(template: Template, replace: bool = False) -> Template:
    keys = template.keys
    if not template.id or not keys or len(set(keys)) != len(keys) or not all(keys):
        raise ValueError(f"template {template.id!r}: needs an id and distinct, non-empty field keys")
    if template.id in _REGISTRY and not replace:
        raise ValueError(f"template {template.id!r} is already registered")
    for f in template.fields:
        if f.ai_mode not in AI_MODES:
            raise ValueError(f"template {template.id!r} field {f.key!r}: ai_mode must be one of {AI_MODES}")
        if f.fallback is not None and (f.fallback not in FALLBACKS or f.ai_mode != GENERATE):
            raise ValueError(f"template {template.id!r} field {f.key!r}: bad fallback {f.fallback!r}")
    for name in ("measures_field", "risk_field"):
        key = getattr(template, name)
        if key is not None and (key not in keys or next(f for f in template.fields if f.key == key).ai_mode != GENERATE):
            raise ValueError(f"template {template.id!r}: {name} {key!r} must be a generated field")
    _REGISTRY[template.id] = template
    return template


def unregister(template_id: str) -> None:
    _REGISTRY.pop(template_id, None)


def get(template_id) -> Template:
    if not isinstance(template_id, str) or template_id not in _REGISTRY:
        raise UnknownTemplate(template_id)
    return _REGISTRY[template_id]


def find(template_id) -> Template | None:
    return _REGISTRY.get(template_id) if isinstance(template_id, str) else None


def all_templates() -> list[Template]:
    return list(_REGISTRY.values())


# --- SOAP and DAP -------------------------------------------------------------
# The instruction texts are sent to the model as written; tests pin them.

_A = "評估（只寫心理師在會談中說出口的觀察、概念化與介入重點，並引用心理師說的段落；心理師沒說出口的評估不要寫，寧可少寫）"
_P = ("計畫（會談中談定的作業、下次會談安排、轉介、安全措施；個案自己提出的計畫寫「個案計畫…」，心理師提出的才寫「心理師建議…」；"
      "心理師只是提議、逐字稿中沒有完成的事寫「心理師提議…」）")
_R = ("風險與安全（逐字稿中凡是提到自殺、自傷、傷害他人、受暴或受虐、物質使用，都必須寫在這一欄，不受句數限制；"
      "保留否定語、時間和主詞：他人的事寫明是誰，過去的事寫明時間；也寫保護因子與談到的安全措施；沒有這類內容就留空陣列）")
_R_HINT = "逐字稿中的風險線索、保護因子與安全措施；不受句數限制。提議而未完成的安全計畫會寫成「心理師提議」。"

ASSESSMENT = Field("A", "A 評估", _A, fallback="assessment")
PLAN = Field("P", "P 計畫", _P, fallback="plan")
RISK = Field("R", "R 風險與安全", _R, fallback="risk", hint=_R_HINT)

SOAP = register(Template(
    id="SOAP", version=1, name="SOAP 會談紀錄",
    fields=(
        Field("S", "S 主觀資料", "主觀資料（個案自述的困擾、感受、症狀、睡眠、體重、作業完成情形）", fallback="subjective"),
        # SOAP's O is what the clinician observes. The transcript is all the model has, so
        # each observation still cites the lines it shows in; the rest the therapist adds.
        # Batch 9: with 「語速」 as an example, Qwen3-32B wrote up to 35 lines like
        # 「語氣中透露出成就感」「表現出思索的神情」 per 50-minute note; a transcript
        # shows neither, and the verifier rightly held them all.
        Field("O", "O 客觀資料",
              ("客觀資料（只寫逐字稿文字本身看得到的行為：逐字稿標註的哭泣、沉默、笑，或心理師說出口的觀察，"
               "例如心理師說「我注意到你講到這裡停了很久」；語氣、語速、表情、神情、肢體動作，"
               "以及從說話內容推測的情緒（例如「語氣中透露出…」）一律不要寫，這些由心理師自己補；"
               "每句都要引用那個段落；量表分數由系統自動填入，不要寫；沒有就留空陣列，寧可少寫）"),
              hint="量表分數由系統填入。精神狀態觀察（外觀、情感、思考、定向、風險行為）逐字稿看不出來，請心理師自行補寫。"),
        ASSESSMENT, PLAN, RISK,
    ),
    measures_field="O", risk_field="R",
))

DAP = register(Template(
    id="DAP", version=1, name="DAP 會談紀錄",
    fields=(
        Field("D", "D 資料",
              ("資料（個案自述，以及逐字稿文字本身看得到的行為：逐字稿標註的哭泣、沉默，或心理師說出口的觀察；"
               "語氣、語速、表情、神情與推測的情緒不要寫；量表分數由系統自動填入，不要寫）"),
              fallback="subjective"),
        ASSESSMENT, PLAN, RISK,
    ),
    measures_field="D", risk_field="R",
))


# --- QUAL: single-session qualitative record ---------------------------------------
# Spec §8.6. Only what was said and done in the room, nothing inferred. The two
# fields where clinical judgement lives are human_only: the model never sees them.

_Q_COMMON = "只整理逐字稿裡實際說出口的內容；不做診斷、不評估風險等級、不推測量表分數、不做任何臨床推論；每句都要引用逐字稿段落；"
QUAL = register(Template(
    id="QUAL", version=1, name="單次晤談質化紀錄",
    fields=(
        Field("TOPIC", "晤談主題與個案陳述重點",
              "晤談主題與個案陳述重點（" + _Q_COMMON + "寫個案說了什麼，以「個案表示…」開頭並保留否定語、時間和主詞；沒有就留空陣列）",
              fallback="subjective"),
        Field("INTERACTION", "晤談中的互動與處遇",
              "晤談中的互動與處遇（" + _Q_COMMON + "寫心理師在會談中說了或做了什麼，例如提問、反映、練習、回饋、約定；以「心理師…」開頭，引用的段落必須是心理師說的；沒有就留空陣列）",
              fallback="therapist"),
        Field("SAFETY", "安全相關敘述（僅原文整理，不評估）",
              "安全相關敘述（逐字稿中提到自殺、自傷、傷害他人、受暴或受虐、物質使用，以及保護因子與安全措施，" + _Q_COMMON
              + "只整理說了什麼，保留否定語、時間和主詞；不要評估嚴重程度；沒有提到就留空陣列）",
              fallback="risk", attest_empty=True,
              hint="只整理逐字稿裡說到的安全相關內容，不是風險評估。"),
        Field("FORMULATION", "心理師評估與概念化", "", ai_mode=HUMAN_ONLY, optional=True, empty="未填寫",
              hint="可由心理師自行撰寫，也可以留空；不會送給模型。"),
        Field("NEXT", "後續計畫", "", ai_mode=HUMAN_ONLY, hint="由心理師自行撰寫；不會送給模型。"),
    ),
))


# --- PIE v2: 單次晤談質化紀錄 v2 ---------------------------------------------------
# 晤談內容 is one sentence per issue (client statement -> therapist handling -> client
# response), 作業與約定 holds what was agreed, the safety field restates what was said.
# 心理師觀察, 評估與概念化 (optional) and 後續計畫 (required) are the therapist's own and never
# reach the model. No risk or measures field. The key SAFETY keeps the attestation text.

PIE = register(Template(
    id="PIE", version=2, name="單次晤談質化紀錄 v2",
    fields=(
        Field("CONTENT", "晤談內容",
              "晤談內容（" + _Q_COMMON + "依議題分段，每個議題只寫一句，順序是：個案陳述 → 心理師處遇 → 個案回應，"
              "例如「個案表示…；心理師…；個案回應…」；同一個議題的多次問答合寫成這一句，不要一問一答各寫一句；"
              "每句同時引用該議題中個案說的段落和心理師說的段落，至少各一段；"
              "人一律寫成「個案」「心理師」，句中任何位置都不用他、她、你、我，原話的第一、二人稱改寫成第三人稱，不要整句照抄原話；"
              "保留否定語、時間和主詞；只寫心理師說了或做了什麼，不要替介入命名，也不要歸類為任何治療技術或學派；"
              "已寫在作業與約定的作業、轉介、下次時間不要在這裡重複；沒有就留空陣列）",
              fallback="interview",
              hint="每個議題一句：個案陳述、心理師處遇、個案回應。"),
        Field("HOMEWORK", "作業與約定",
              "作業與約定（" + _Q_COMMON + "只寫會談中已經談定的新作業、練習、轉介、安全計畫與求助資源、下次會談時間，"
              "連同個案的回應（同意、猶豫或拒絕）；心理師只是提議、逐字稿中沒有談定的事，寫「心理師提議…」並附個案的回應；"
              "個案沒有說出口的回應不要寫，也不要推測（例如不要寫「無異議」）；人一律寫成「個案」「心理師」，不用他、她、你、我；"
              "不要寫沒有說出口的安排；沒有就留空陣列）",
              fallback="plan",
              hint="只寫會談中談定的作業、轉介、下次時間；提議而未談定的寫成「心理師提議」。"),
        Field("SAFETY", "安全相關敘述（僅原文整理，不評估）",
              "安全相關敘述（逐字稿中提到自殺、自傷、傷害他人、受暴或受虐、物質使用，以及保護因子與安全措施，" + _Q_COMMON
              + "只整理說了什麼，保留否定語、時間和主詞；不要評估嚴重程度；沒有提到就留空陣列）",
              fallback="risk", attest_empty=True,
              hint="只整理逐字稿裡說到的安全相關內容，不是風險評估。"),
        Field("OBSERVATION", "心理師觀察", "", ai_mode=HUMAN_ONLY, optional=True, empty="未填寫",
              hint="外觀、情緒表現、非語言行為、語速等觀察；可由心理師自行撰寫，也可以留空；不會送給模型。"),
        Field("FORMULATION", "評估與概念化", "", ai_mode=HUMAN_ONLY, optional=True, empty="未填寫",
              hint="可由心理師自行撰寫，也可以留空；不會送給模型。"),
        Field("NEXT", "後續計畫", "", ai_mode=HUMAN_ONLY, hint="由心理師自行撰寫；不會送給模型。"),
    ),
))


# --- PIE3: 議題式會談紀錄 ----------------------------------------------------------
# Issue-based PIE. A new id, not PIE version 3: the registry, the open-template list and the
# closed-draft check all go by id, and the drafts and signed notes already stored as "PIE"
# must keep resolving to the v2 definition. PIE (v2) stays registered for them but is no
# longer in HAVEN_TEMPLATES. The ISSUES field holds the issues (label from ISSUE_LABELS, each
# with P client statement, I therapist handling incl. advice and homework, E client response);
# 其他約定 is the last, fixed issue. SAFETY, OBSERVATION, FORMULATION and NEXT are as in v2.

_ISSUES_INSTRUCTIONS = (
    "議題（" + _Q_COMMON + "先找出這次會談談到的議題，依第一次出現的順序排列，最多 " + str(MAX_ISSUES) + " 個；"
    "每個議題的 label 必須是下列之一：" + "、".join(ISSUE_LABELS) + "；label 是「其他」時可以用 other_name 寫一個短名稱（例如「搬家」）；"
    "每個議題分三格：P（個案陳述：個案說了什麼狀況，引用個案說的段落）、I（心理師處遇：心理師說了或做了什麼，含建議與已談定的作業，引用心理師說的段落）、"
    "E（個案回應：個案對處遇的回應，引用個案說的段落）；每格 0 到 " + str(MAX_PER_CELL) + " 句，每個議題的 P 至少一句，個案沒有回應時 E 留空陣列，不要替個案編回應；"
    "作業寫在它所屬議題的 I；心理師只是提議、逐字稿中沒有談定的作業，寫「心理師提議…」並在 E 附個案的回應；"
    "轉介、下次會談時間這類不屬於任何議題的事，放進 label 為「" + OTHER_AGREEMENTS + "」的議題，只用 I 格；"
    "人一律寫成「個案」「心理師」，句中任何位置都不用他、她、你、我，原話的第一、二人稱改寫成第三人稱，不要整句照抄原話；"
    "保留否定語、時間和主詞；I 只寫心理師說了或做了什麼，不要替介入命名，也不要歸類為任何治療技術或學派；沒有就留空陣列）"
)

PIE3 = register(Template(
    id="PIE3", version=3, name="議題式會談紀錄",
    fields=(
        Field("ISSUES", "會談議題", _ISSUES_INSTRUCTIONS, fallback="issues", issues=True,
              hint="依議題分段：P 個案陳述、I 心理師處遇（含建議與作業）、E 個案回應；每句都引用逐字稿。"),
        Field("SAFETY", "安全相關敘述（僅原文整理，不評估）",
              "安全相關敘述（逐字稿中提到自殺、自傷、傷害他人、受暴或受虐、物質使用，以及保護因子與安全措施，" + _Q_COMMON
              + "只整理說了什麼，保留否定語、時間和主詞；不要評估嚴重程度；沒有提到就留空陣列）",
              fallback="risk", attest_empty=True,
              hint="只整理逐字稿裡說到的安全相關內容，不是風險評估。"),
        Field("OBSERVATION", "心理師觀察", "", ai_mode=HUMAN_ONLY, optional=True, empty="未填寫",
              hint="外觀、情緒表現、非語言行為、語速等觀察；可由心理師自行撰寫，也可以留空；不會送給模型。"),
        Field("FORMULATION", "評估與概念化", "", ai_mode=HUMAN_ONLY, optional=True, empty="未填寫",
              hint="可由心理師自行撰寫，也可以留空；不會送給模型。"),
        Field("NEXT", "後續計畫", "", ai_mode=HUMAN_ONLY, hint="由心理師自行撰寫；不會送給模型。"),
    ),
))


# --- SAFE_SOAP: SOAP where only S and O are drafted --------------------------------
# Spec §8.6. S and O hold only what the transcript supports, each sentence cited. A and P
# are where clinical judgement lives, so they are human_only: the model never sees them.
# No risk or measures field: nothing is added to the note beyond the cited sentences.

_SS_COMMON = "只整理逐字稿裡實際說出口的內容；不做診斷、不評估風險等級、不推測量表分數、不做任何臨床推論；每句都要引用逐字稿段落；"
SAFE_SOAP = register(Template(
    id="SAFE_SOAP", version=1, name="安全版 SOAP",
    fields=(
        Field("S", "S 主觀資料",
              "主觀資料（" + _SS_COMMON + "寫個案自述的內容，以「個案表示…」開頭並保留否定語、時間和主詞；沒有就留空陣列）",
              fallback="subjective"),
        Field("O", "O 客觀資料",
              "客觀資料（" + _SS_COMMON + "只寫逐字稿文字本身看得到的行為，例如逐字稿標註的哭泣、沉默，或心理師說出口的觀察；"
              "語氣、語速、表情、神情與推測的情緒不要寫；沒有就留空陣列，寧可少寫）",
              fallback="assessment"),
        Field("A", "A 評估", "", ai_mode=HUMAN_ONLY, hint="由心理師自行撰寫；不會送給模型。"),
        Field("P", "P 計畫", "", ai_mode=HUMAN_ONLY, hint="由心理師自行撰寫；不會送給模型。"),
    ),
))

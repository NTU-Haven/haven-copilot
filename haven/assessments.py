"""Optional scales kept per session: the BSRS-5 the therapist copies from paper (ticket 05)
and the clinician's six-item rating scale CLINICIAN6 (ticket 06).

Stored in the ``assessments`` table, never in clients.json: one row per revision of
(session, instrument), older revisions kept with ``superseded = 1``, so exactly one row
per pair is current. A questionnaire belongs to a session, is not part of the signed
note or its exports, and may be filled in or changed after signing. The server
validates and computes everything (the total sent by a browser is ignored). With
HAVEN_ENCRYPT=1 the ``data`` column is sealed like the other clinical columns.

The audit row (``assessment_saved``) holds the session id, instrument, revision and
the numbers of the items that changed. Never a score, a basis or free text.

CLINICIAN6 data: ``{"items": [{"score": 1-7 | None, "basis": "stated"|"inferred"|"denied"|None,
"involves": [ids], "other": str?}] x 6}``. ``score`` None means 未評估 (not asked / cannot tell),
which is not the same as 1 (asked, no problem). The questions, level texts, involves options and
instructions are defined once, below, and served by definitions().
"""

from __future__ import annotations

import json

from . import crypto, store
from .agents import outcome

BSRS5 = "BSRS5"
CLINICIAN6 = "CLINICIAN6"
INSTRUMENTS = (BSRS5, CLINICIAN6)

LEVELS = ["完全沒有", "輕微", "中等程度", "厲害", "非常厲害"]
BSRS5_ITEMS = [
    "感覺緊張不安",
    "覺得容易苦惱或動怒",
    "感覺憂鬱、心情低落",
    "覺得比不上別人",
    "睡眠困難，譬如難以入睡、易醒或早醒",
    "有自殺的想法",
]
BSRS5_SCORED = 5  # items 1-5 add up; item 6 (suicidal thoughts) is kept apart
BSRS5_MAX = 4

CLINICIAN_BASES = [
    {"id": "stated", "label": "明確陳述", "hint": "個案親口說的"},
    {"id": "inferred", "label": "臨床推論", "hint": "心理師從觀察判斷"},
    {"id": "denied", "label": "已詢問，個案否認", "hint": "問過，個案說沒有"},
]
CLINICIAN_UNRATED = "未評估"
CLINICIAN_OTHER_MAX = 40  # characters of the free text on item 3 (其他)
CLINICIAN_INSTRUCTIONS = [
    "評估期間：過去一週，或上次評估以來。",
    "同一題有多個涉及的項目時，依最嚴重的一項給分。",
    "分數 1–7，數字越高越嚴重；介於兩級之間時，取較接近的一級。",
    "沒有問到或無法判斷時，請選「未評估」，不要填 1：1 代表問過、確定沒有問題。",
    "有分數的題目，請選擇依據：明確陳述（個案親口說）、臨床推論（心理師從觀察判斷）、已詢問，個案否認。",
    "只評現在的狀況，不預測；六題分開看，不加總。",
]


def _inv(*pairs):
    return [{"id": i, "label": label} for i, label in pairs]


def _levels(*texts):
    return [{"score": i + 1, "text": t} for i, t in enumerate(texts)]


# Level texts for items 1-5 are a first draft for the therapist to check against the source
# scale (the file with the original wording was not available when this was written).
CLINICIAN_ITEMS = [
    {"no": 1, "title": "自傷與自殺", "involves": _inv(("selfharm", "自傷"), ("suicide", "自殺")),
     "levels": _levels("沒有自傷或自殺的想法或行為",
                       "偶爾閃過念頭，沒有計畫，也不太困擾",
                       "有消極念頭（例如覺得活著沒有意義），沒有具體想法",
                       "有自傷或自殺的想法，但沒有計畫或意圖",
                       "想法反覆出現，或有模糊的計畫，或近期有自傷行為",
                       "有具體的計畫或意圖，或近期有自殺嘗試",
                       "正在嘗試，或有迫切的危險，需要立即保護")},
    {"no": 2, "title": "傷人", "involves": [],
     "levels": _levels("沒有傷害他人的想法或行為",
                       "偶有憤怒的念頭，沒有要付諸行動",
                       "對特定的人有傷害的想法，沒有意圖",
                       "反覆想傷害他人，或曾有威脅的言語",
                       "有計畫或意圖，或近期有推打等輕度攻擊",
                       "近期有造成傷害的攻擊行為，或有具體的計畫與手段",
                       "正在傷害他人，或有迫切的危險")},
    {"no": 3, "title": "症狀",
     "involves": _inv(("mood", "情緒低落"), ("anxiety", "焦慮"), ("sleep", "睡眠"), ("appetite", "飲食"), ("other", "其他")),
     "other": True,
     "levels": _levels("沒有症狀",
                       "輕微，偶爾出現，不影響生活",
                       "輕度，有些困擾，多數時間能應付",
                       "中度，經常出現，明顯困擾",
                       "明顯，大部分時間都有，難以應付",
                       "嚴重，幾乎持續出現，十分痛苦",
                       "極為嚴重，例如妄想主導行為，或完全無法運作")},
    {"no": 4, "title": "功能（含身體疾病或認知問題的影響）",
     "involves": _inv(("daily", "日常生活與自理"), ("work_school", "學業或工作"), ("body", "身體"), ("cognition", "認知（注意力、記憶）")),
     "levels": _levels("功能完全正常",
                       "輕微受影響，仍能照常進行",
                       "部分受影響，需要多花力氣",
                       "中度受影響，有些事做不到",
                       "明顯受損，多數事情需要協助",
                       "嚴重受損，只能維持基本的自理",
                       "完全無法自理，需要全天照顧")},
    {"no": 5, "title": "人際與支持",
     "involves": _inv(("family", "家人"), ("partner", "伴侶"), ("peers", "朋友或同學同事"), ("living", "居住或生活環境")),
     "levels": _levels("關係良好，支持充足",
                       "偶有摩擦，支持大致足夠",
                       "有些困難，支持不太穩定",
                       "中度困難，支持有限",
                       "明顯困難，關係衝突或疏離，缺乏支持",
                       "嚴重困難，幾乎孤立，或處在衝突的環境",
                       "完全孤立，或身處有危險的關係或環境")},
    {"no": 6, "title": "整體嚴重度（CGI-S）", "involves": [],
     "note": "改寫自 CGI-S（原題為精神疾病嚴重程度）",
     "levels": [{"score": 1, "text": "正常"}, {"score": 2, "text": "邊緣"}, {"score": 3, "text": "輕度"},
                {"score": 4, "text": "中度"}, {"score": 5, "text": "明顯"}, {"score": 6, "text": "嚴重"},
                {"score": 7, "text": "屬於最嚴重的一群"}]},
]
CLINICIAN_BASIS_IDS = [b["id"] for b in CLINICIAN_BASES]


class BadAssessment(ValueError):
    def __init__(self, message: str, zh: str):
        super().__init__(message)
        self.zh = zh


class Conflict(Exception):
    def __init__(self, revision: int):
        super().__init__("the questionnaire was changed from another page after this one loaded")
        self.revision = revision


def definitions() -> dict:
    """What the page shows: questions, answer levels and instructions. Written here once."""
    return {CLINICIAN6: {
        "id": CLINICIAN6,
        "name": "心理師評估量表",
        "instructions": CLINICIAN_INSTRUCTIONS,
        "unrated_label": CLINICIAN_UNRATED,
        "other_max": CLINICIAN_OTHER_MAX,
        "bases": CLINICIAN_BASES,
        "items": CLINICIAN_ITEMS,
    }, BSRS5: {
        "id": BSRS5,
        "name": "BSRS-5 簡式健康量表",
        "instructions": "請心理師依個案填寫的紙本謄寫。每題 0–4 分，前 5 題由系統加總；第 6 題（自殺想法）分開記錄，不加進總分。",
        "levels": [{"score": i, "label": label} for i, label in enumerate(LEVELS)],
        "items": [{"no": i + 1, "text": text, "scored": i < BSRS5_SCORED} for i, text in enumerate(BSRS5_ITEMS)],
        "bands_note": "分級切點沿用既有設定（0–5 正常、6–9 輕度、10–14 中度、15 以上重度），待心理師確認。",
    }}


def _score(value, no: int) -> int:
    if value is None or value == "":
        raise BadAssessment(f"item {no} is missing", f"BSRS-5 第 {no} 題還沒有填。")
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= BSRS5_MAX:
        raise BadAssessment(f"item {no} must be an integer from 0 to {BSRS5_MAX}", f"BSRS-5 第 {no} 題的分數要是 0 到 {BSRS5_MAX} 的整數。")
    return value


def _too_many():
    raise BadAssessment("too many items", f"心理師評估量表只有 {len(CLINICIAN_ITEMS)} 題。")


def _empty(value) -> bool:
    return value is None or value == "" or value == []


def _clinician_item(raw, i: int) -> dict:
    no, spec = i + 1, CLINICIAN_ITEMS[i]
    where = f"心理師評估第 {no} 題"
    if not isinstance(raw, dict) or "score" not in raw:
        raise BadAssessment(f"item {no} is missing", f"{where}還沒有回答（請選 1–7 分，或選「{CLINICIAN_UNRATED}」）。")
    score, basis, involves, other = raw.get("score"), raw.get("basis"), raw.get("involves"), raw.get("other")
    if score is not None and (isinstance(score, bool) or not isinstance(score, int) or not 1 <= score <= 7):
        raise BadAssessment(f"item {no} score must be 1-7 or null", f"{where}的分數要是 1 到 7 的整數，或選「{CLINICIAN_UNRATED}」。")
    if involves is not None and not isinstance(involves, list):
        raise BadAssessment(f"item {no} involves must be a list", f"{where}的「涉及」格式不正確。")
    if other is not None and not isinstance(other, str):
        raise BadAssessment(f"item {no} other must be text", f"{where}的「其他」要是文字。")
    if score is None:
        if not (_empty(basis) and _empty(involves) and _empty(other)):
            raise BadAssessment(f"item {no} is unrated but has basis/involves/other",
                                f"{where}選了「{CLINICIAN_UNRATED}」，依據、涉及和其他都要留空。")
        return {"score": None, "basis": None, "involves": []}
    if basis not in CLINICIAN_BASIS_IDS:
        raise BadAssessment(f"item {no} needs a basis", f"{where}有分數，請選擇依據（明確陳述、臨床推論或已詢問，個案否認）。")
    allowed = [o["id"] for o in spec["involves"]]
    if any(not isinstance(v, str) or v not in allowed for v in involves or []):
        raise BadAssessment(f"item {no} involves outside the list", f"{where}的「涉及」有不在選項裡的項目。")
    chosen = [v for v in allowed if v in (involves or [])]  # list order, no duplicates
    text = (other or "").strip()
    if text and not spec.get("other"):
        raise BadAssessment(f"item {no} has no free text", f"{where}不能填「其他」的文字，只有第 3 題可以。")
    if text and "other" not in chosen:
        raise BadAssessment(f"item {no} other text without other", f"{where}填了「其他」的文字，但沒有勾選「其他」。")
    if len(text) > CLINICIAN_OTHER_MAX:
        raise BadAssessment(f"item {no} other too long", f"{where}的「其他」最多 {CLINICIAN_OTHER_MAX} 個字。")
    clean = {"score": score, "basis": basis, "involves": chosen}
    if text:
        clean["other"] = text
    return clean


def validate(instrument: str, data) -> dict:
    """The clean data to store. Raises BadAssessment (400) naming the item."""
    if instrument not in INSTRUMENTS:
        raise BadAssessment("unknown instrument", "沒有這份量表。")
    if not isinstance(data, dict):
        raise BadAssessment("data must be an object", "量表的內容格式不正確。")
    items = data.get("items")
    if not isinstance(items, list):
        raise BadAssessment("items must be a list", "量表的內容格式不正確。")
    if instrument == CLINICIAN6:
        return {"items": [_clinician_item(items[i] if i < len(items) else None, i) for i in range(len(CLINICIAN_ITEMS))]
                if len(items) <= len(CLINICIAN_ITEMS) else _too_many()}
    if len(items) > BSRS5_SCORED:
        raise BadAssessment("too many items", f"前 {BSRS5_SCORED} 題以外的答案請放在 suicide_item。")
    scored = [_score(items[i] if i < len(items) else None, i + 1) for i in range(BSRS5_SCORED)]
    suicide = _score(data.get("suicide_item"), BSRS5_SCORED + 1)
    return {"items": scored, "suicide_item": suicide, "total": sum(scored)}  # the total is ours, not the browser's


def _public(instrument: str, row) -> dict:
    revision, data, created_by, created_at = row
    data = json.loads(crypto.open_(data))
    out = {"instrument": instrument, "revision": revision, "data": data, "created_by": created_by, "created_at": created_at}
    if instrument == BSRS5:
        out["band"] = outcome.band("BSRS5", data["total"])
    return out


def current(session_id: str) -> dict:
    """{instrument: current record or None} for one session."""
    with store.connect() as c:
        rows = {r[0]: r[1:] for r in c.execute(
            "SELECT instrument, revision, data, created_by, created_at FROM assessments "
            "WHERE session_id = ? AND superseded = 0", (session_id,))}
    return {name: (_public(name, rows[name]) if name in rows else None) for name in INSTRUMENTS}


def _changed(old: dict | None, new: dict) -> list[int]:
    flat = lambda d: [*d["items"], d["suicide_item"]] if "suicide_item" in d else list(d["items"])  # noqa: E731
    now = flat(new)
    before = flat(old) if old else [None] * len(now)
    return [i + 1 for i, (a, b) in enumerate(zip(before, now)) if a != b]


def save(client_id: str, session_id: str, instrument: str, data, base_revision, user: str) -> dict:
    """Adds a revision. ``base_revision`` (when sent) must be the current one, else Conflict."""
    clean = validate(instrument, data)
    if base_revision is not None and (isinstance(base_revision, bool) or not isinstance(base_revision, int)):
        raise BadAssessment("base_revision must be an integer", "送出的資料格式不正確。")
    with store.connect() as c:
        c.execute("BEGIN IMMEDIATE")  # two pages saving at once: the second waits, then sees the new revision
        row = c.execute("SELECT revision, data FROM assessments WHERE session_id = ? AND instrument = ? AND superseded = 0",
                        (session_id, instrument)).fetchone()
        have = row[0] if row else 0
        if base_revision is not None and base_revision != have:
            raise Conflict(have)
        old = json.loads(crypto.open_(row[1])) if row else None
        c.execute("UPDATE assessments SET superseded = 1 WHERE session_id = ? AND instrument = ? AND superseded = 0",
                  (session_id, instrument))
        c.execute("INSERT INTO assessments (client_id, session_id, instrument, revision, data, created_by, created_at, superseded)"
                  " VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
                  (client_id, session_id, instrument, have + 1, crypto.seal(json.dumps(clean)), user, store.now()))
        items = ",".join(str(n) for n in _changed(old, clean))
        store.audit_in(c, "assessment_saved", f"{session_id} {instrument} revision={have + 1} items={items}")
    return current(session_id)[instrument]

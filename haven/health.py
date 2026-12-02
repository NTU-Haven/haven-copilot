"""Health checks (clinic security ticket 02): what is wrong with this machine, in words
clinic staff can act on, with no outside monitoring.

Adding a check is one function and one decorator:

    @health.check("backup_age")                 # ttl=60 seconds unless given
    def backup_age():
        return health.result("warn", "備份已超過 2 天沒有更新。", {"hours": 50})

A check returns ``health.result(level, message_zh, value)`` (level: ok / warn / critical),
or ``None`` to be left out (a check that does not apply here). One that raises becomes a
warning. Each check's answer is cached for its own ``ttl`` (60 s; ``audit_chain`` 6 h,
because walking the chain is costly). ``GET /api/health`` serves these.
"""

from __future__ import annotations

import shutil
import threading
import time
from datetime import datetime, timedelta
from typing import Callable

from . import config, llm, store

LEVELS = ("ok", "warn", "critical")
DEFAULT_TTL = 60.0
AUDIT_TTL = 6 * 3600.0

CHECKS: dict[str, tuple[Callable, float]] = {}  # id -> (function, ttl seconds)
_CACHE: dict[str, tuple[float, dict | None]] = {}
_LOCK = threading.RLock()

# Seams for tests: the clock the cache runs on, and where the disk figures come from.
clock = time.monotonic
disk_usage = shutil.disk_usage


def result(level: str, message_zh: str, value=None) -> dict:
    if level not in LEVELS:
        raise ValueError(f"level must be one of {LEVELS}, not {level!r}")
    return {"level": level, "message_zh": message_zh, "value": value}


def check(check_id: str, ttl: float = DEFAULT_TTL):
    """Registers the decorated function as the check ``check_id``."""
    def register(fn: Callable) -> Callable:
        CHECKS[check_id] = (fn, ttl)
        return fn
    return register


def reset() -> None:
    """Forget every cached answer (tests; a deliberate re-check)."""
    with _LOCK:
        _CACHE.clear()


def invalidate(check_id: str) -> None:
    with _LOCK:
        _CACHE.pop(check_id, None)


def seed(check_id: str, answer: dict | None) -> None:
    """Puts an answer in the cache as if the check had just run (start-up already walked the chain)."""
    with _LOCK:
        _CACHE[check_id] = (clock(), answer)


def _run_one(check_id: str, fn: Callable) -> dict | None:
    try:
        return fn()
    except Exception:  # noqa: BLE001 - a broken check must not take the page down, and must not look healthy
        return result("warn", "這一項檢查本身出了問題，無法確認狀態，請聯絡維護人員。")


def run() -> list[dict]:
    """Every check's answer: ``{"id", "level", "message_zh", "value"}``, cached per check."""
    out = []
    with _LOCK:
        for check_id, (fn, ttl) in list(CHECKS.items()):
            cached = _CACHE.get(check_id)
            if cached is None or clock() - cached[0] >= ttl:
                cached = (clock(), _run_one(check_id, fn))
                _CACHE[check_id] = cached
            if cached[1] is not None:
                out.append(dict(cached[1], id=check_id))
    return out


def overall(results: list[dict]) -> str:
    return max((r["level"] for r in results), key=LEVELS.index, default="ok")


def view(results: list[dict], *, signed_in: bool, admin: bool, locked: bool = False) -> dict:
    """What a caller may see. Anonymous: the overall level only. Signed in: each check without
    its figures. Admin: the figures too."""
    out = {"level": overall(results), "locked": locked, "support_contact": config.SUPPORT_CONTACT}
    if signed_in:
        keys = ("id", "level", "message_zh") + (("value",) if admin else ())
        out["checks"] = [{k: r[k] for k in keys} for r in results]
    return out


# ---------- built-in checks ----------

@check("disk_free")
def disk_free():
    u = disk_usage(str(config.DATA_DIR))
    pct = round(100 * u.free / u.total, 1) if u.total else 0.0
    value = {"free_pct": pct, "free_gb": round(u.free / 1024 ** 3, 1)}
    if pct < 5:
        return result("critical", f"主機的硬碟幾乎滿了（剩 {pct}%），新的錄音和紀錄可能存不進去。", value)
    if pct < 15:
        return result("warn", f"主機的硬碟空間偏少（剩 {pct}%），請盡快清出空間。", value)
    return result("ok", f"硬碟空間充足（剩 {pct}%）。", value)


@check("llm_reachable")
def llm_reachable():
    from . import server  # late: server imports this module

    model = getattr(server.ORCH, "llm", None) if server.ORCH else None
    if model is None:
        return result("ok", "目前用內建的示範引擎，沒有使用模型伺服器。", {"reachable": None})
    try:
        up = bool(model.available())
    except Exception:  # noqa: BLE001 - a refused endpoint is also "not reachable"
        up = False
    if not up:
        return result("critical", "連不上 AI 模型伺服器，現在無法產生紀錄草稿。", {"reachable": False})
    return result("ok", "AI 模型伺服器正常。", {"reachable": True})


@check("asr_reachable")
def asr_reachable():
    if config.ASR_BACKEND != "openai":
        return None  # Whisper runs inside Haven itself
    if not llm.reachable(config.ASR_URL):
        return result("critical", "連不上語音轉文字伺服器，現在無法轉寫錄音。", {"reachable": False})
    return result("ok", "語音轉文字伺服器正常。", {"reachable": True})


def _parse(text: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(text) if text else None
    except ValueError:
        return None


@check("jobs_failed_1h")
def jobs_failed_1h():
    cutoff = datetime.now().astimezone() - timedelta(hours=1)
    with store.connect() as c:
        rows = c.execute("SELECT updated_at FROM jobs WHERE status = 'failed'").fetchall()
    n = sum(1 for (t,) in rows if (p := _parse(t)) is not None and p >= cutoff)
    if n >= 3:
        return result("warn", f"最近 1 小時有 {n} 件背景處理失敗，請看各會談頁的訊息或聯絡維護人員。", {"failed": n})
    return result("ok", "最近 1 小時的背景處理沒有明顯問題。", {"failed": n})


def audit_result(chain: dict) -> dict:
    if chain.get("ok"):
        return result("ok", "稽核紀錄的完整性檢查通過。", {"rows": chain.get("rows"), "first_bad_id": None})
    return result("critical", "稽核紀錄的完整性檢查沒有通過：有紀錄被改動或刪除過。請立刻聯絡維護人員，並先不要關機。",
                  {"rows": chain.get("rows"), "first_bad_id": chain.get("first_bad_id")})


@check("audit_chain", ttl=AUDIT_TTL)
def audit_chain():
    return audit_result(store.verify_audit())


@check("audio_cleanup_failed")
def audio_cleanup_failed():
    cutoff = datetime.now().astimezone() - timedelta(hours=1)
    with store.connect() as c:
        rows = c.execute("SELECT COALESCE(last_attempt_at, created_at) FROM audio_assets WHERE status = 'cleanup_failed'").fetchall()
    n = sum(1 for (t,) in rows if (p := _parse(t)) is not None and p < cutoff)
    if n:
        return result("warn", f"有 {n} 份原始錄音刪不掉（已超過 1 小時），請聯絡維護人員檢查主機上的檔案。", {"stuck": n})
    return result("ok", "原始錄音的清除正常。", {"stuck": 0})


@check("backup_age")
def backup_age():
    """Warn after 2 days without a successful backup, critical after 7 (or if there never was one).
    Not applicable (left out) on a single-user local install: no accounts and not listening on the network."""
    from . import backup  # late: keeps this module importable without the backup code's dependencies

    if not backup.needs_backup():
        return None
    st = backup.read_status()
    when = _parse(st.get("last_success_at"))
    failed = st.get("last_failure_code")
    hint = "（最近一次備份失敗，原因：沒有插上備份硬碟）" if failed == "no_drive" else ("（最近一次備份失敗）" if failed else "")
    if when is None:
        return result("critical", f"這台主機還沒有成功備份過，資料沒有保障。請插上備份硬碟並聯絡維護人員。{hint}",
                      {"hours": None, "last_failure_code": failed})
    hours = (datetime.now().astimezone() - when).total_seconds() / 3600
    value = {"hours": round(hours, 1), "drive": st.get("last_success_drive"), "last_failure_code": failed}
    if hours > 7 * 24:
        return result("critical", f"已經超過 7 天沒有備份成功，請立刻檢查備份硬碟是否插好。{hint}", value)
    if hours > 2 * 24:
        return result("warn", f"已經超過 2 天沒有備份成功，請檢查備份硬碟是否插好。{hint}", value)
    return result("ok", "備份正常。", value)

"""Access log: one JSON line per answered request, written to data/logs/access-YYYY-MM-DD.log.

A line holds the time, method, route template, status, duration (ms), source IP and
response bytes. Never the query string, the body, the username or an id: an id in a
path (session, client, job, recording, ticket) is replaced by a placeholder, and a
path nobody recognises is ``other``. Not encrypted (it holds nothing clinical), mode
0600. ``purge`` removes files older than ``KEEP_DAYS``; the audio sweeper calls it.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import date, datetime, timedelta
from urllib.parse import urlparse

from . import config, files

KEEP_DAYS = 30
PREFIX, SUFFIX = "access-", ".log"
_LOCK = threading.Lock()

# Every route the handler answers, with ":id" for an id segment. Keep in step with
# Handler._get / Handler._post / _admin_post in server.py (a test walks this table).
ROUTES: dict[str, tuple[str, ...]] = {
    "GET": (
        "/metrics", "/api/me", "/api/health", "/api/status", "/api/templates", "/api/clients",
        "/api/clients/:id/brief", "/api/clients/:id/dashboard", "/api/caseload",
        "/api/sessions/:id", "/api/sessions/:id/export", "/api/sessions/:id/versions",
        "/api/jobs/:id", "/api/assessments/instruments", "/api/research/export.csv", "/api/sessions/:id/assessments",
        "/api/admin", "/api/admin/clients/:id/records",
        "/api/audit", "/api/audit/verify",
        "/media/audio/:ticket",
    ),
    "POST": (
        "/api/unlock", "/api/login", "/api/logout", "/api/clients", "/api/upload", "/api/recordings",
        "/api/recordings/:id/chunk", "/api/recordings/:id/finish", "/api/recordings/:id/cancel",
        "/api/sessions/:id/open", "/api/sessions/:id/process", "/api/sessions/:id/verify",
        "/api/sessions/:id/keep-speaker-guessed", "/api/sessions/:id/title", "/api/sessions/:id/restore",
        "/api/sessions/:id/speakers", "/api/sessions/:id/transcript", "/api/sessions/:id/reviewed",
        "/api/sessions/:id/sign", "/api/sessions/:id/addendum", "/api/sessions/:id/assessments",
        "/api/sessions/:id/exports/:id/archived", "/api/sessions/:id/exports/:id/unarchive",
        "/api/sessions/:id/audio/delete", "/api/sessions/:id/audio/ticket",
        "/api/clients/:id/ask", "/api/jobs/:id/retry",
        "/api/admin/users", "/api/admin/users/:id/remove",
        "/api/admin/clients", "/api/admin/clients/:id/assign",
        "/api/admin/clients/:id/access", "/api/admin/clients/:id/access/end",
    ),
}
_SPLIT = {m: [(t, t.split("/")[1:]) for t in ts] for m, ts in ROUTES.items()}


def route_template(method: str, path: str) -> str:
    """The route template for a request ("/api/sessions/:id/verify"), "static" for the
    web page's own files, "other" for anything else. ``path`` may carry a query string;
    it is dropped. Ticket 10 (/metrics) uses this too."""
    parts = urlparse(path).path.split("/")[1:]
    parts = [p for p in parts if p] if parts != [""] else []
    for template, shape in _SPLIT.get(method.upper() if method.upper() != "HEAD" else "GET", ()):
        if len(shape) == len(parts) and all(s == ":id" or s == ":ticket" or s == p for s, p in zip(shape, parts)):
            return template
    if method.upper() == "GET" and (not parts or parts[0] not in ("api", "media")):
        return "static" if _is_static(parts) else "other"
    return "other"


def _is_static(parts: list[str]) -> bool:
    if not parts:
        return True
    try:
        file = (config.WEB_DIR / "/".join(parts)).resolve()
        return config.WEB_DIR.resolve() in file.parents and file.is_file()
    except (OSError, ValueError):
        return False


def log_dir():
    path = config.DATA_DIR / "logs"
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, files.PRIVATE_DIR)
    return path


def record(method: str, path: str, status: int, started: float, now: float, ip: str, size: int) -> None:
    """Appends one line. Never raises: a full disk must not break a request."""
    try:
        when = datetime.now().astimezone()
        line = json.dumps({"time": when.isoformat(timespec="seconds"), "method": method,
                           "route": route_template(method, path), "status": int(status),
                           "ms": round((now - started) * 1000), "ip": ip, "bytes": int(size)},
                          ensure_ascii=False)
        file = log_dir() / f"{PREFIX}{when.date().isoformat()}{SUFFIX}"
        with _LOCK:
            fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_APPEND, files.PRIVATE_FILE)
            with os.fdopen(fd, "a", encoding="utf-8") as f:
                f.write(line + "\n")
    except Exception:  # noqa: BLE001
        pass


def purge(today: date | None = None) -> int:
    """Deletes log files whose date is more than KEEP_DAYS old. Returns how many."""
    cutoff = (today or date.today()) - timedelta(days=KEEP_DAYS)
    removed = 0
    directory = config.DATA_DIR / "logs"
    if not directory.is_dir():
        return 0
    for f in directory.glob(f"{PREFIX}*{SUFFIX}"):
        try:
            day = date.fromisoformat(f.name[len(PREFIX):-len(SUFFIX)])
        except ValueError:
            continue
        if day < cutoff:
            try:
                f.unlink()
                removed += 1
            except OSError:
                pass
    return removed

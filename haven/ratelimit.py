"""In-memory limits so one runaway device cannot take the whole server down.

Token buckets per source for POSTs (an ordinary bucket, and a separate one for uploads and
recording chunks so recording never starves) and a count of open connections. Everything
lives in memory and resets on restart. Limits are read from ``haven.config`` at call time.
``refusals()`` gives the blocked counts by kind (connections / post / upload) for /metrics.
"""
from __future__ import annotations

import threading
import time

from . import config

KINDS = ("connections", "post", "upload")
_LOCK = threading.Lock()
_BUCKETS: dict[tuple[str, str], list[float]] = {}  # (kind, source) -> [tokens, last refill time]
_REFUSED = {k: 0 for k in KINDS}
_ACTIVE = 0
_MAX_BUCKETS = 4096
clock = time.monotonic  # tests replace this


def reset() -> None:
    global _ACTIVE
    with _LOCK:
        _BUCKETS.clear()
        _ACTIVE = 0
        for k in KINDS:
            _REFUSED[k] = 0


def refusals() -> dict[str, int]:
    with _LOCK:
        return dict(_REFUSED)


def post_kind(path: str) -> str:
    """"upload" for /api/upload and a recording's chunk/finish, else "post"."""
    parts = [p for p in path.split("?")[0].split("/") if p]
    if parts == ["api", "upload"]:
        return "upload"
    if len(parts) == 4 and parts[:2] == ["api", "recordings"] and parts[3] in ("chunk", "finish"):
        return "upload"
    return "post"


def take(kind: str, source: str) -> float | None:
    """Spends one token. None when allowed, else the seconds until one is available."""
    per_minute = config.UPLOAD_PER_MINUTE if kind == "upload" else config.POST_PER_MINUTE
    if per_minute <= 0:
        return None  # 0 switches the limit off
    rate = per_minute / 60.0
    now = clock()
    with _LOCK:
        if len(_BUCKETS) > _MAX_BUCKETS:  # a full bucket carries no information; drop the idle ones
            for key in [k for k, (t, last) in _BUCKETS.items() if t + (now - last) * rate >= per_minute]:
                del _BUCKETS[key]
        tokens, last = _BUCKETS.get((kind, source), (float(per_minute), now))
        tokens = min(float(per_minute), tokens + max(0.0, now - last) * rate)
        if tokens >= 1:
            _BUCKETS[(kind, source)] = [tokens - 1, now]
            return None
        _BUCKETS[(kind, source)] = [tokens, now]
        _REFUSED[kind] += 1
        return (1 - tokens) / rate


def connection_open() -> bool:
    """Counts a new connection. False (and counted as refused) when over HAVEN_MAX_CONNECTIONS."""
    global _ACTIVE
    with _LOCK:
        if config.MAX_CONNECTIONS > 0 and _ACTIVE >= config.MAX_CONNECTIONS:
            _REFUSED["connections"] += 1
            return False
        _ACTIVE += 1
        return True


def connection_close() -> None:
    global _ACTIVE
    with _LOCK:
        _ACTIVE = max(0, _ACTIVE - 1)

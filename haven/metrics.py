"""A small in-memory metrics registry and the Prometheus text exposition for ``GET /metrics``.

Standard library only. Label values come from fixed sets (route templates, job kinds and
statuses, check ids, agent names, refusal kinds, HTTP status codes), never an id of a
session, client or job and nothing clinical. Counters and histograms live in memory and
reset on a restart; gauges that mirror state elsewhere (jobs table, health checks, rate
limits, disk) are read when the page is scraped. ``render()`` never raises: a source that
cannot be read (the database while Haven is locked, say) is left out of that scrape.
"""
from __future__ import annotations

import shutil
import threading
from contextlib import contextmanager
import time

from . import config

BUCKETS = (0.005, 0.025, 0.1, 0.5, 1, 2.5, 10, 30, 120, 600)  # seconds
AGENTS = ("asr", "speaker", "writer", "verifier")
JOB_STATUSES = ("queued", "running", "succeeded", "failed", "interrupted")
_LOCK = threading.Lock()
_COUNTERS: dict[str, dict[tuple, float]] = {}
_HISTOGRAMS: dict[str, dict[tuple, list]] = {}  # name -> labels -> [bucket counts..., sum, count]
_HELP: dict[str, tuple[str, str]] = {}  # name -> (type, help)


def _declare(name: str, kind: str, text: str) -> None:
    _HELP[name] = (kind, text)


_declare("haven_http_requests_total", "counter", "Requests answered, by route template and status code.")
_declare("haven_http_request_duration_seconds", "histogram", "Request duration, by route template.")
_declare("haven_jobs", "gauge", "Background jobs in the jobs table, by kind and status.")
_declare("haven_job_queue_length", "gauge", "Jobs waiting to start (status queued).")
_declare("haven_agent_duration_seconds", "histogram", "Time one pipeline agent took, by agent.")
_declare("haven_health_check_level", "gauge", "Health check level: 0 ok, 1 warn, 2 critical.")
_declare("haven_ratelimit_refusals_total", "counter", "Requests or connections the rate limits refused, by kind.")
_declare("haven_refused_outbound_connections_total", "counter", "Outbound connections refused because the address was not local.")
_declare("haven_disk_free_bytes", "gauge", "Free bytes on the disk that holds the data directory.")


def reset() -> None:
    with _LOCK:
        _COUNTERS.clear()
        _HISTOGRAMS.clear()


def inc(name: str, labels: tuple = (), amount: float = 1) -> None:
    with _LOCK:
        d = _COUNTERS.setdefault(name, {})
        d[labels] = d.get(labels, 0) + amount


def observe(name: str, labels: tuple, seconds: float) -> None:
    with _LOCK:
        row = _HISTOGRAMS.setdefault(name, {}).setdefault(labels, [0] * len(BUCKETS) + [0.0, 0])
        for i, bound in enumerate(BUCKETS):
            if seconds <= bound:
                row[i] += 1
        row[-2] += seconds
        row[-1] += 1


def request(route: str, status: int, seconds: float) -> None:
    inc("haven_http_requests_total", (("route", route), ("status", str(int(status)))))
    observe("haven_http_request_duration_seconds", (("route", route),), seconds)


@contextmanager
def agent(name: str):
    """Times the block as one run of ``name`` (asr, speaker, writer or verifier); counts it even when it raises."""
    if name not in AGENTS:
        raise ValueError(name)
    t = time.perf_counter()
    try:
        yield
    finally:
        observe("haven_agent_duration_seconds", (("agent", name),), time.perf_counter() - t)


def _esc(value: str) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _fmt(labels: tuple) -> str:
    return "{" + ",".join(f'{k}="{_esc(v)}"' for k, v in labels) + "}" if labels else ""


def _num(v) -> str:
    return repr(float(v)) if not float(v).is_integer() else str(int(v))


def _live() -> dict[str, list[tuple[tuple, float]]]:
    """Values read from the rest of Haven at scrape time. Each source may fail on its own."""
    from . import health, jobs, llm, ratelimit, store
    out: dict[str, list] = {}
    try:
        counts = {(k, s): 0 for k in sorted(jobs._HANDLERS) for s in JOB_STATUSES}
        with store.connect() as c:
            for kind, status, n in c.execute("SELECT kind, status, COUNT(*) FROM jobs GROUP BY kind, status"):
                if (kind, status) in counts:
                    counts[(kind, status)] = n
        out["haven_jobs"] = [((("kind", k), ("status", s)), n) for (k, s), n in counts.items()]
        out["haven_job_queue_length"] = [((), sum(n for (k, s), n in counts.items() if s == "queued"))]
    except Exception:  # noqa: BLE001 - locked or no database yet
        pass
    try:
        out["haven_health_check_level"] = [((("check", r["id"]),), health.LEVELS.index(r["level"])) for r in health.run()]
    except Exception:  # noqa: BLE001
        pass
    out["haven_ratelimit_refusals_total"] = [((("kind", k),), n) for k, n in ratelimit.refusals().items()]
    out["haven_refused_outbound_connections_total"] = [((), len(llm.REFUSED))]
    try:
        path = config.DATA_DIR if config.DATA_DIR.exists() else config.DATA_DIR.parent
        out["haven_disk_free_bytes"] = [((), shutil.disk_usage(path).free)]
    except OSError:
        pass
    return out


def render() -> str:
    with _LOCK:
        counters = {n: dict(v) for n, v in _COUNTERS.items()}
        hists = {n: {k: list(r) for k, r in v.items()} for n, v in _HISTOGRAMS.items()}
    live = _live()
    lines: list[str] = []
    for name, (kind, text) in _HELP.items():
        lines += [f"# HELP {name} {text}", f"# TYPE {name} {kind}"]
        if kind == "histogram":
            for labels, row in sorted(hists.get(name, {}).items()):
                for bound, n in zip(BUCKETS, row):
                    lines.append(f"{name}_bucket{_fmt(labels + (('le', _num(bound)),))} {n}")
                lines.append(f"{name}_bucket{_fmt(labels + (('le', '+Inf'),))} {row[-1]}")
                lines.append(f"{name}_sum{_fmt(labels)} {_num(row[-2])}")
                lines.append(f"{name}_count{_fmt(labels)} {row[-1]}")
            continue
        samples = list(counters.get(name, {}).items()) if kind == "counter" and name not in live else live.get(name, [])
        for labels, value in sorted(samples):
            lines.append(f"{name}{_fmt(labels)} {_num(value)}")
    return "\n".join(lines) + "\n"

"""Per-step timings of one request, for finding out where a slow page spends its time.

The numbers are milliseconds per named step, added up when a step runs more than
once (one transcript read per session). They go in the response's ``timings_ms``
field and nowhere else: never in audit rows, which hold ids and counts only."""

import time
from contextlib import contextmanager


class Timings:
    def __init__(self):
        self.ms: dict[str, float] = {}
        self._start = time.perf_counter()

    @contextmanager
    def step(self, name: str):
        t = time.perf_counter()
        try:
            yield
        finally:
            self.ms[name] = self.ms.get(name, 0.0) + (time.perf_counter() - t) * 1000

    def public(self) -> dict[str, float]:
        out = {k: round(v, 2) for k, v in self.ms.items()}
        out["total"] = round((time.perf_counter() - self._start) * 1000, 2)
        return out


class _Off:
    """Stands in when nobody asked for timings, so callers need no ``if``."""

    @contextmanager
    def step(self, name: str):
        yield


OFF = _Off()

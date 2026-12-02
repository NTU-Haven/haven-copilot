"""Locked mode (clinic security ticket 06): Haven started with HAVEN_ENCRYPT=1 but nobody to
type the passphrase (a power cut, systemd, no tty). It serves the page, GET /api/health and
POST /api/unlock; everything else answers 503 ``locked`` until the passphrase is entered on
the main PC. There is no way back to locked except a restart.

Only ``serve()`` calls ``enter_locked``. ``attempt`` is the one place a passphrase is tried:
5 wrong ones in a row refuse every attempt for 5 minutes, and each attempt is audited with
its outcome only, never the passphrase.
"""

from __future__ import annotations

import threading
import time
from typing import Callable

from . import crypto, store

MAX_FAILS = 5
PAUSE_SECONDS = 300.0

clock = time.monotonic  # seam for tests

_LOCK = threading.Lock()
_locked = False
_fails = 0
_paused_until = 0.0


class Throttled(Exception):
    """Too many wrong passphrases; try again after the pause."""


def is_locked() -> bool:
    return _locked


def enter_locked() -> None:
    global _locked
    _locked = True


def reset() -> None:
    """Back to the ordinary state (tests; never reachable by a request)."""
    global _locked, _fails, _paused_until
    with _LOCK:
        _locked, _fails, _paused_until = False, 0, 0.0


def attempt(passphrase: str, then_unlocked: Callable[[], None]) -> bool:
    """Tries the passphrase. True: the key is loaded and ``then_unlocked`` (the start-up steps
    that need it) has run. False: wrong. Raises Throttled during the pause. Audited either way."""
    global _locked, _fails, _paused_until
    with _LOCK:
        if not _locked:
            return True
        if clock() < _paused_until:
            store.audit("unlock_refused", "paused after repeated failures")
            raise Throttled()
        try:
            crypto.unlock(passphrase)
        except crypto.WrongPassphrase:
            _fails += 1
            if _fails >= MAX_FAILS:
                _paused_until, _fails = clock() + PAUSE_SECONDS, 0
            store.audit("unlock_failed", "")
            return False
        _fails = 0
        store.audit("unlock_ok", "")
        # Unlocked before the steps run: they read encrypted data. Held under the lock so that
        # two requests cannot run them twice.
        _locked = False
        then_unlocked()
        return True

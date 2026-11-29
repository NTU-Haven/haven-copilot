"""A session's display name (UX round 1, ticket 07): 「第 8 次」 is hard to tell apart, so the
therapist may name a session. Without a name the page shows 「MM/DD 第 N 次」.

The name lives in its own table (``session_titles``), sealed like the drafts
(``crypto.seal``, so ``HAVEN_ENCRYPT`` covers it), and not in the transcript file: the
transcript's SHA-256 is recorded when a note is confirmed and keys the verifier's cache, and
a rename must change neither. It is not part of the confirmed note either, so a confirmed
session can be renamed. Audit rows name the session only, never the title (it may hold
clinical words).
"""

from __future__ import annotations

from . import crypto, store

MAX_LENGTH = 40


class BadTitle(ValueError):
    pass


def clean(title) -> str:
    """The title as stored: trimmed; "" clears it. Raises BadTitle."""
    if title is None:
        return ""
    if not isinstance(title, str):
        raise BadTitle("title must be text")
    title = " ".join(title.split())  # no line breaks or runs of spaces in a one-line name
    if len(title) > MAX_LENGTH:
        raise BadTitle(f"title is at most {MAX_LENGTH} characters")
    return title


def get(session_id: str) -> str:
    with store.connect() as c:
        row = c.execute("SELECT title FROM session_titles WHERE session_id = ?", (session_id,)).fetchone()
    return crypto.open_(row[0]) if row else ""


def set_title(session_id: str, title: str) -> str:
    """Stores (or, with "", clears) the name and writes one audit row with the session id."""
    with store.connect() as c:
        if title:
            c.execute("INSERT OR REPLACE INTO session_titles VALUES (?, ?, ?)", (session_id, crypto.seal(title), store.now()))
        else:
            c.execute("DELETE FROM session_titles WHERE session_id = ?", (session_id,))
        store._audit(c, "session_renamed", f"{session_id}{'' if title else ' (cleared)'}")
    return title

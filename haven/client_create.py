"""Creating a client record, shared by the admin page and a therapist's own client list
(UX round 1, ticket 06).

A therapist's new client always belongs to that therapist: the owner comes from the
signed-in account, never from the request. The admin page may assign any account. The
checks are the same for both: the id is a letter followed by letters or digits (upper-cased),
unique; the alias is required; age, if given, is a whole number. Errors carry a Traditional
Chinese reason for the page. The audit row (written by the caller) holds the id only.
"""

from __future__ import annotations

import re

CLIENT_ID = re.compile(r"^[A-Z][A-Z0-9]{1,15}$")


class InvalidClient(ValueError):
    """400: the request cannot make a client. ``zh`` says why, for the page."""

    def __init__(self, message: str, zh: str):
        super().__init__(message)
        self.zh = zh


class DuplicateClient(Exception):
    """409: the id is taken."""


def _text(p: dict, key: str, limit: int, zh_name: str, required: bool = True) -> str:
    v = p.get(key)
    if v is None and not required:
        return ""
    if not isinstance(v, str) or (required and not v.strip()) or len(v) > limit:
        raise InvalidClient(f"{key} is required (at most {limit} characters)",
                            f"請填寫{zh_name}（最多 {limit} 個字）。" if required else f"{zh_name}最多 {limit} 個字。")
    return v.strip()


def build(p: dict, existing: list[dict], *, therapist_user: str = "", therapist_name: str = "") -> dict:
    """The new client record, checked against ``existing``. Raises InvalidClient or DuplicateClient."""
    if not isinstance(p.get("id"), str):
        raise InvalidClient("id is required", "請填寫個案編號。")
    client_id = p["id"].strip().upper()
    if not CLIENT_ID.match(client_id):
        raise InvalidClient("id must be a letter followed by letters or digits",
                            "個案編號要以英文字母開頭，後面接英文字母或數字，共 2 到 16 個字（例如 C010）。")
    alias = _text(p, "alias", 40, "化名")
    concern = _text(p, "presenting_concern", 200, "主訴", required=False)
    age = p.get("age")
    if age in ("", None):
        age = None
    elif not isinstance(age, int) or isinstance(age, bool) or not 0 < age < 120:
        raise InvalidClient("age must be a whole number", "年齡請填 1 到 119 的整數，或留空。")
    if any(c["id"] == client_id for c in existing):
        raise DuplicateClient(client_id)
    client = {"id": client_id, "alias": alias, "age": age, "presenting_concern": concern,
              "therapist": therapist_name, "consent": {"recording": False}, "scores": {}, "sessions": []}
    if therapist_user:
        client["therapist_user"] = therapist_user
    return client

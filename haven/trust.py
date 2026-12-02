"""One answer to "is this connection really from this machine?".

Behind a reverse proxy on the same host (the B70's jupyter-server-proxy) every request's TCP
source is 127.0.0.1, so the source address alone proves nothing. A connection is trusted as
local only when HAVEN_TRUST_LOOPBACK is not 0, the request carries no proxy header, and the
source is a loopback address. Admin gating, the unlock page and /metrics all call this.
"""
from __future__ import annotations

import ipaddress
import os

PROXY_HEADERS = ("Forwarded", "X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto", "X-Real-IP")


def is_loopback_address(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(str(address).split("%")[0])
    except ValueError:
        return False
    return (getattr(ip, "ipv4_mapped", None) or ip).is_loopback


def has_proxy_headers(headers) -> bool:
    return any(headers.get(h) is not None for h in PROXY_HEADERS)


def trusted_loopback(address: str, headers) -> bool:
    """HAVEN_TRUST_LOOPBACK (default 1) is read at call time."""
    if os.environ.get("HAVEN_TRUST_LOOPBACK", "1").strip() == "0":
        return False
    return not has_proxy_headers(headers) and is_loopback_address(address)


def address_is_meaningful(address: str, headers) -> bool:
    """False only for a loopback source that is really a proxy (a proxy header, or
    HAVEN_TRUST_LOOPBACK=0): then every client shares one address, so per-address limits
    such as the sign-in lockout must not use it. A LAN address always means that device."""
    if not is_loopback_address(address):
        return True
    return not (has_proxy_headers(headers) or os.environ.get("HAVEN_TRUST_LOOPBACK", "1").strip() == "0")

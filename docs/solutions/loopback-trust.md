# "From this machine" checks: why unlock or admin answers 404/403 on a real host

Several features trust only a request that comes from the Haven machine itself: `POST /api/unlock` (404 otherwise), the admin pages (403 unless `HAVEN_ADMIN_FROM_NETWORK=1`), `/metrics`, and `/api/health`'s `local` flag. All of them go through `haven/trust.py` `trusted_loopback(address, headers)`, which is true only when **all** of these hold:

1. `HAVEN_TRUST_LOOPBACK` is not `0`;
2. the request has **no proxy headers** (`X-Forwarded-*`, `Forwarded`, … — `has_proxy_headers`);
3. the TCP source address is loopback.

When one of these pages "works in tests but not on the box", check which condition fails before changing code. Three cases have already happened:

| Symptom | Root cause | Fix that was chosen |
|---|---|---|
| Clinic host with `HAVEN_HOST=192.168.x.y`: unlock 404 and admin 403 even on the main PC | The main PC opening its **own LAN address** connects from that LAN address, not 127.0.0.1; and `localhost` did not connect at all because nothing listened there | `server.make_servers` also listens on 127.0.0.1 at the same port when `HAVEN_HOST` is a LAN address (`needs_loopback_listener`; not for loopback or wildcard hosts). Operators open `https://localhost:<port>`; `scripts/make_cert.py` always puts `localhost` and `127.0.0.1` in the certificate. Tests: `tests/test_loopback_listener.py`. |
| B70 reached through JupyterLab (`/proxy/8765/`): admin 403 | jupyter-server-proxy connects from 127.0.0.1 **but adds `X-Forwarded-*`**, so rule 2 fails. This is intended (clinic security ticket 01): a local proxy must not make every remote browser "local" | Do not weaken `trusted_loopback`. `scripts/b70-haven.sh` sets `HAVEN_ADMIN_FROM_NETWORK=1` (simulated data only). Unlock and `/metrics` stay unreachable through the proxy. See `docs/deploy/b70.md` §3b. |
| B70: red "never backed up" / yellow disk-encryption banner on every page | Not a trust problem: the test box has no backup drive or LUKS | `HAVEN_HEALTH_SKIP` (only ids in `health.SKIPPABLE`, only with a loopback `HAVEN_HOST`). A clinic host must not set it (hand-over checklist). |

## Rules of thumb

- Never "fix" a 404/403 here by trusting `X-Forwarded-For`, a LAN subnet, or the `Host` header. Add a real loopback path (listener, SSH tunnel) or an explicit, documented env opt-in instead.
- A LAN address is never loopback, even when it is the machine's own address.
- Per-address limits (sign-in lockout) use `address_is_meaningful`, not `trusted_loopback`: behind a proxy every client shares 127.0.0.1.
- A new loopback-only endpoint should call `trust.trusted_loopback`, and the operator docs must say to open it at `https://localhost:<port>` on the main PC.

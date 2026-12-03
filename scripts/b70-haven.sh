#!/bin/bash
# Starts Haven on the B70 machine against the three model servers of scripts/b70-deploy.sh,
# reachable from a laptop through JupyterLab's jupyter-server-proxy (the machine takes no SSH).
# Run from the repository root in a JupyterLab terminal:
#
#   bash scripts/b70-haven.sh                 # start Haven (logs to docs/release-gate/haven-<time>.log)
#   bash scripts/b70-haven.sh probe           # find the Host header the proxy sends (see below)
#
# Then open in Chrome:   https://<JupyterLab host>/<JupyterLab base>/proxy/8765/
#   on 2026-11-28:       https://cloud-146-152-205-48.eglb.intel.com/2/proxy/8765/
# (take the JupyterLab tab's address and replace "/lab..." by "/proxy/8765/"; keep the final "/").
#
# Why HAVEN_HOSTNAMES: Haven refuses requests whose Host header it does not know (DNS-rebinding
# guard). jupyter-server-proxy forwards with Host = Jupyter's own internal address, measured
# 2026-11-28 as 192.168.2.2:8888 (X-Forwarded-Host carried the public name). That value may
# change when JupyterLab restarts: if the page shows {"error": "unexpected Host header"}, run
# `bash scripts/b70-haven.sh probe`, open .../proxy/8766/ in Chrome, and start again with
# HAVEN_HOSTNAMES=<the Host it prints>. Haven still listens on 127.0.0.1 only.
#
# m4a and browser-recorded webm are converted to WAV by the vLLM container's ffmpeg
# (HAVEN_CONVERT_CMD, scripts/ffmpeg-in-container.sh): vLLM itself refused an .m4a on 2026-11-28.
#
# Settings (environment): HAVEN_HOSTNAMES (default 192.168.2.2:8888), HAVEN_ASR_REFINE (default 1),
# HAVEN_PORT (default 8765), HAVEN_ADMIN_FROM_NETWORK (default 1),
# HAVEN_HEALTH_SKIP (default disk_encryption,backup_age,restore_verify_age; set it to "" to run them).
# Accounts: create them first with scripts/add_user.py.
#
# Why HAVEN_HEALTH_SKIP: the B70's disk has no LUKS and it has no backup drive, so with accounts the
# health checks put a red 「這台主機還沒有成功備份過」 banner (and a yellow 磁碟加密 one) on every page,
# the therapist's home page included. Both are true and irrelevant for simulated data. 系統狀態 →
# 目前設定 lists what is skipped. Haven refuses this setting on a non-loopback HAVEN_HOST.
#
# Why HAVEN_ADMIN_FROM_NETWORK=1: every request reaches Haven through the proxy, and since clinic
# security ticket 01 a request carrying proxy headers (X-Forwarded-*) is never "from this machine".
# Without the flag the admin page (accounts, client assignments, 系統狀態) refuses everything with
# 「帳號與個案指派只能在主機上操作」, and the B70 has no other browser. With it, the admin page needs
# an admin sign-in only. The B70 holds simulated data only; a clinic host never sets this.
# Unlock (locked mode) and /metrics still refuse proxied requests; neither is used here.
set -u
cd "$(dirname "$0")/.."

if [ "${1:-}" = "probe" ]; then
  echo "Open https://<JupyterLab host>/<base>/proxy/8766/ in Chrome; the Host it sends is printed here. Ctrl+C to stop."
  exec python3 -c "
from http.server import BaseHTTPRequestHandler, HTTPServer
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != '/metrics':  # the host's monitoring polls /metrics; ignore it
            print('Host =', repr(self.headers.get('Host')), '| X-Forwarded-Host =', repr(self.headers.get('X-Forwarded-Host')), flush=True)
        self.send_response(200); self.end_headers(); self.wfile.write(b'ok')
    def log_message(self, *a): pass
HTTPServer(('127.0.0.1', 8766), H).serve_forever()
"
fi

PORT="${HAVEN_PORT:-8765}"
if ss -ltn 2>/dev/null | grep -q "127.0.0.1:$PORT "; then
  echo "port $PORT is already in use (an earlier Haven?):" >&2
  ss -ltnp 2>/dev/null | grep ":$PORT " >&2
  echo "stop it first: kill <pid>" >&2
  exit 1
fi
for p in 8000 8001 8002; do
  curl -s "127.0.0.1:$p/v1/models" >/dev/null || echo "warning: no model server answers on :$p (start them with scripts/b70-deploy.sh)" >&2
done

mkdir -p docs/release-gate
LOG="docs/release-gate/haven-$(date +%Y%m%d-%H%M).log"
echo "log: $LOG"
HAVEN_HOSTNAMES="${HAVEN_HOSTNAMES:-192.168.2.2:8888}" \
HAVEN_ADMIN_FROM_NETWORK="${HAVEN_ADMIN_FROM_NETWORK:-1}" \
HAVEN_HEALTH_SKIP="${HAVEN_HEALTH_SKIP-disk_encryption,backup_age,restore_verify_age}" \
HAVEN_LLM=openai HAVEN_LLM_URL=http://127.0.0.1:8000 HAVEN_MODEL=qwen3-32b-awq \
HAVEN_ASR=openai HAVEN_ASR_URL=http://127.0.0.1:8001 HAVEN_ASR_MODEL=whisper \
HAVEN_ASR_REFINE="${HAVEN_ASR_REFINE:-1}" HAVEN_PORT="$PORT" \
HAVEN_CONVERT_CMD="${HAVEN_CONVERT_CMD:-bash scripts/ffmpeg-in-container.sh}" \
python3 -m haven 2>&1 | tee "$LOG"

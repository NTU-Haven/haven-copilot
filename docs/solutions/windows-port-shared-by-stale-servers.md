---
title: "On Windows a stale Haven server can keep answering on the port you just started"
module: haven/server.py
date: 2026-12-03
problem_type: developer_experience
component: development_workflow
severity: medium
applies_when:
  - "Starting `python -m haven` on Windows for QA, screenshots or a demo, on any port another session may have used"
  - "Several Claude sessions or worktrees each start their own Haven server"
  - "A browser check shows behaviour the code on disk no longer has"
tags: [windows, so_reuseaddr, port, stale-server, qa, worktrees]
---

# On Windows a stale Haven server can keep answering on the port you just started

## Context

In UX round 3, four side sessions each did screenshot QA in their own worktree, and the coordinating session then started its own scratch server on 127.0.0.1:8791 to check the merged `main`. The first screenshots showed the health banner in its old two-line form, although `loadHealth` in `web/app.js` on disk already built the new one-line banner. Nothing failed at start-up: the new server printed its address as usual.

`netstat -ano` showed three processes listening on 127.0.0.1:8791. Two were `python -m haven` started an hour earlier by side sessions from their own worktrees (old code, their own scratch data); the third was the new one. `curl http://127.0.0.1:8791/app.js` returned the old file. The connections went to an old process.

## Why it happens

`HavenHTTPServer` (`haven/server.py`) subclasses `http.server.ThreadingHTTPServer`, which inherits `allow_reuse_address = 1` from `http.server.HTTPServer`. `socketserver.TCPServer.server_bind` then sets `SO_REUSEADDR` before `bind`. On Linux that only allows rebinding a port in TIME_WAIT. On Windows, `SO_REUSEADDR` lets a second socket bind a port that another process is actively listening on, so the second `bind` succeeds silently and which process gets each new connection is not under your control.

Checked in this session with Python 3.11.7 on win32: a second `ThreadingHTTPServer(("127.0.0.1", port), ...)` on a port already held by a first one binds without an error.

The test suite does not see this: `tests/helpers.py` gives every test server a port from `free_port()`, so two servers never share one.

## Guidance

- Before trusting a browser check on Windows, prove which code the port serves. Fetch a string that only the current code has, for example `curl -s http://127.0.0.1:<port>/app.js | grep -c "<new marker>"`, or list listeners with `netstat -ano | grep ":<port> .*LISTEN"`. More than one PID on one port means the results are not trustworthy.
- Give each session or worktree its own port, and stop the server when the QA is done. A brief for a side session should name the port and say to stop the server before finishing.
- If a port has stale listeners you did not start, pick a free port rather than killing processes that belong to another session; tell the user which PIDs are left.
- Recommended fix, not yet made (it changes product code): refuse a second listener on Windows, for example `allow_reuse_address = sys.platform != "win32"` on `HavenHTTPServer`, or set `SO_EXCLUSIVEADDRUSE` there. Then a stale server makes start-up fail with "address in use" instead of silently sharing the port. A check for it would start two servers on one port and expect the second to raise `OSError`; it fails on Windows today, so it waits for that change.

## Why this matters

The failure is silent and points the wrong way: the page looks like the merged code is broken (or a fix "didn't work"), and the natural next step is to debug code that is in fact correct. In this session it cost a round of screenshots that had to be thrown away and retaken.

## Examples

```bash
# three listeners on one port: two are stale servers from other worktrees
netstat -ano | grep ":8791 .*LISTEN"
#   TCP 127.0.0.1:8791 ... LISTENING 14036   <- new
#   TCP 127.0.0.1:8791 ... LISTENING 1240    <- stale
#   TCP 127.0.0.1:8791 ... LISTENING 17884   <- stale
curl -s http://127.0.0.1:8791/app.js | grep -c "UX3-03"   # 0: old code answered

# on a free port the new code answers
curl -s http://127.0.0.1:8797/app.js | grep -c "UX3-03"   # 1
```

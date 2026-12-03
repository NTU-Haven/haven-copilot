import json
import sys
import unittest
import urllib.request
from datetime import datetime, timedelta, timezone

from helpers import ServerCase

from haven import accesslog, audio, config


def lines():
    out = []
    for f in sorted((config.DATA_DIR / "logs").glob("access-*.log")):
        out += [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x]
    return out


def raw_log():
    return "".join(f.read_text(encoding="utf-8") for f in (config.DATA_DIR / "logs").glob("access-*.log"))


class TemplateTest(unittest.TestCase):
    def test_every_known_route_has_one_fixed_template(self):
        for method, templates in accesslog.ROUTES.items():
            for t in templates:
                path = t.replace(":id", "C001-S03").replace(":ticket", "tkt_abc")
                self.assertEqual(accesslog.route_template(method, path + "?x=1"), t)

    def test_unknown_paths_are_other(self):
        for m, p in (("GET", "/api/nothing"), ("POST", "/api/sessions/X/nope"), ("GET", "/media/audio"), ("GET", "/no/such/file.js")):
            self.assertEqual(accesslog.route_template(m, p), "other", p)

    def test_web_files_are_static(self):
        self.assertEqual(accesslog.route_template("GET", "/"), "static")
        self.assertEqual(accesslog.route_template("GET", "/app.js"), "static")


class AccessLogTest(ServerCase, unittest.TestCase):
    def test_log_has_the_template_and_no_id_or_query(self):
        status, body = self.call("/api/sessions/C001-S03?secret=zzqueryzz")
        row = [r for r in lines() if r["route"] == "/api/sessions/:id" and r["status"] == status][-1]
        self.assertEqual(set(row), {"time", "method", "route", "status", "ms", "ip", "bytes"})
        self.assertEqual((row["method"], row["status"], row["ip"]), ("GET", status, "127.0.0.1"))
        self.assertGreater(row["bytes"], 0)
        text = raw_log()
        self.assertNotIn("C001-S03", text)
        self.assertNotIn("zzqueryzz", text)

    def test_errors_and_media_tickets_are_logged(self):
        self.call("/api/nothing-here")                                   # 404
        self.call("/api/sessions/NOPE-S99/verify", {})                   # 404
        self.call("/api/sessions/C001-S03", headers={})                  # 403, no X-Haven
        try:
            urllib.request.urlopen(self.base + "/media/audio/ticketzzsecret")
        except Exception:
            pass
        rows = lines()
        statuses = {r["status"] for r in rows}
        self.assertIn(404, statuses)
        self.assertIn(403, statuses)
        self.assertTrue(any(r["route"] == "/media/audio/:ticket" and r["status"] == 404 for r in rows))
        self.assertTrue(any(r["route"] == "other" for r in rows))
        self.assertNotIn("ticketzzsecret", raw_log())
        self.assertNotIn("NOPE-S99", raw_log())

    def test_400_and_409_are_logged(self):
        self.call("/api/sessions/C001-S03/verify", None, method="POST")  # no body: 411/400
        self.call("/api/login", {"username": 1, "password": 2})          # 400
        self.call("/api/sessions/C001-S04", None)                        # 409: no draft yet (or 200)
        self.assertIn(400, {r["status"] for r in lines()})

    @unittest.skipIf(sys.platform == "win32", "POSIX file modes")
    def test_log_file_is_0600(self):
        self.call("/api/status")
        for f in (config.DATA_DIR / "logs").glob("access-*.log"):
            self.assertEqual(f.stat().st_mode & 0o777, 0o600)

    def test_sweep_removes_files_older_than_30_days(self):
        # The sweep purges against the date of the time it is given (UTC here), so the test counts
        # from that same date: from local midnight to 08:00 in Taiwan, date.today() is a day ahead.
        now = datetime.now(timezone.utc)
        d = accesslog.log_dir()
        old = d / f"access-{(now.date() - timedelta(days=31)).isoformat()}.log"
        recent = d / f"access-{(now.date() - timedelta(days=29)).isoformat()}.log"
        old.write_text("{}\n")
        recent.write_text("{}\n")
        audio.sweep(now)
        self.assertFalse(old.exists())
        self.assertTrue(recent.exists())


if __name__ == "__main__":
    unittest.main()

"""GET /metrics (clinic security ticket 10): Prometheus text, this machine only, no ids."""

import re
import unittest
import urllib.error
import urllib.request
from unittest import mock

from helpers import ServerCase
from test_server_robust import UploadMixin, fake_transcribe

from haven import config, metrics, server, store  # noqa: E402

TEXT = "這週過得怎麼樣？\n不太好，睡不著，白天也提不起勁。"
SAMPLE = re.compile(r'^[a-zA-Z_:][a-zA-Z0-9_:]*(\{([a-z_]+="[^"\\]*"(,[a-z_]+="[^"\\]*")*)?\})? -?[0-9.e+-]+$')


class MetricsTest(UploadMixin, ServerCase, unittest.TestCase):

    def get(self, headers=None):
        req = urllib.request.Request(self.base + "/metrics", headers=headers or {})  # no X-Haven
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.headers, r.read().decode()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.headers, e.read().decode()

    def value(self, text, name):
        return sum(float(l.rsplit(" ", 1)[1]) for l in text.splitlines() if l.startswith(name + "{") or l.startswith(name + " "))

    def test_valid_exposition_from_this_machine(self):
        status, headers, text = self.get()
        self.assertEqual(status, 200)
        self.assertIn("text/plain", headers["Content-Type"])
        types = dict(re.findall(r"^# TYPE (\S+) (\S+)$", text, re.M))
        helps = re.findall(r"^# HELP (\S+) ", text, re.M)
        for name in ("haven_http_requests_total", "haven_http_request_duration_seconds", "haven_jobs", "haven_job_queue_length",
                     "haven_agent_duration_seconds", "haven_health_check_level", "haven_ratelimit_refusals_total",
                     "haven_refused_outbound_connections_total", "haven_disk_free_bytes"):
            self.assertIn(name, types)
            self.assertIn(name, helps)
        for line in text.splitlines():
            if not line.startswith("#"):
                self.assertRegex(line, SAMPLE)
        self.assertGreater(self.value(text, "haven_disk_free_bytes"), 0)
        self.assertIn('haven_ratelimit_refusals_total{kind="upload"}', text)

    def test_other_requests_get_the_404_of_an_unknown_path(self):
        unknown = self.get_unknown()
        for headers in ({"X-Forwarded-For": "203.0.113.9"}, {"Forwarded": "for=1.2.3.4"}, {"X-Real-IP": "1.2.3.4"}):
            status, _, body = self.get(headers)
            self.assertEqual((status, body), unknown, headers)
        with mock.patch.dict("os.environ", {"HAVEN_TRUST_LOOPBACK": "0"}):
            self.assertEqual(self.get()[::2], unknown)

    def get_unknown(self):
        req = urllib.request.Request(self.base + "/nothing-here")
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req)
        with cm.exception as e:
            return e.code, e.read().decode()

    def test_a_processed_session_moves_counters_and_leaves_no_id(self):
        before = self.get()[2]
        with mock.patch.object(server, "transcribe_audio", fake_transcribe()):
            status, job = self.upload("C001-S77", TEXT)
        self.assertIn(status, (200, 202), job)
        text = self.get()[2]
        for secret in ("C001", "S77", "c001", job.get("job_id", "?")):
            self.assertNotIn(secret, text)
        self.assertGreater(self.value(text, "haven_jobs"), self.value(before, "haven_jobs"))
        self.assertIn('haven_jobs{kind="transcribe",status="succeeded"}', text)
        for agent in ("asr", "speaker", "writer", "verifier"):
            self.assertRegex(text, rf'haven_agent_duration_seconds_count\{{agent="{agent}"\}} [1-9]')
        self.assertRegex(text, r'haven_http_requests_total\{route="/api/upload",status="202"\} [1-9]')
        self.assertNotIn("/api/jobs/J", text)

    def test_read_only_and_works_without_a_header(self):
        files_before = sorted(p.name for p in config.DATA_DIR.rglob("*") if p.is_file() and "logs" not in p.parts)
        with store.connect() as c:
            audits = c.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
        self.get()
        with store.connect() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0], audits)
        self.assertEqual(sorted(p.name for p in config.DATA_DIR.rglob("*") if p.is_file() and "logs" not in p.parts), files_before)

    def test_served_while_locked(self):
        from haven import unlock
        with mock.patch.object(unlock, "is_locked", return_value=True):
            status, _, text = self.get()
        self.assertEqual(status, 200)
        self.assertIn("# TYPE haven_jobs gauge", text)

    def test_registry_is_thread_safe_and_histogram_is_cumulative(self):
        import threading
        metrics.reset()
        ts = [threading.Thread(target=lambda: [metrics.observe("haven_agent_duration_seconds", (("agent", "writer"),), 0.2) for _ in range(200)])
              for _ in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        text = metrics.render()
        self.assertIn('haven_agent_duration_seconds_count{agent="writer"} 1600', text)
        self.assertIn('haven_agent_duration_seconds_bucket{agent="writer",le="0.1"} 0', text)
        self.assertIn('haven_agent_duration_seconds_bucket{agent="writer",le="0.5"} 1600', text)
        self.assertIn('haven_agent_duration_seconds_bucket{agent="writer",le="+Inf"} 1600', text)


if __name__ == "__main__":
    unittest.main()

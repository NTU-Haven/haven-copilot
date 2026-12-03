"""Ticket 02 (clinic security): the health checks, GET /api/health and who sees what."""

import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

from helpers import ServerCase

from haven import accounts, config, health, llm, server, store  # noqa: E402
from test_accounts import PASSWORD, AccountCase  # noqa: E402


def usage(free_pct: float):
    total = 1000 * 1024 ** 3
    return SimpleNamespace(total=total, free=int(total * free_pct / 100), used=int(total * (100 - free_pct) / 100))


def iso(delta: timedelta) -> str:
    return (datetime.now(timezone.utc).astimezone() - delta).isoformat(timespec="seconds")


def put_failed_job(n: int, age: timedelta = timedelta(minutes=5)) -> None:
    with store.connect() as c:
        for i in range(n):
            c.execute("INSERT INTO jobs (job_id, session_id, kind, status, created_at, updated_at) VALUES (?, ?, 'transcribe', 'failed', ?, ?)",
                      (f"jobfail{age.seconds}{i:04d}x", f"C001-S9{i}", iso(age), iso(age)))


def put_cleanup_failed(age: timedelta) -> None:
    with store.connect() as c:
        c.execute("INSERT INTO audio_assets (audio_id, session_id, storage_ref, mime, status, created_at, expires_at, cleanup_status,"
                  " cleanup_attempts, last_attempt_at) VALUES (?, 'C001-S04', 'x.wav', 'audio/wav', 'cleanup_failed', ?, ?, 'failed', 1, ?)",
                  (f"a{age.seconds}", iso(age), iso(age), iso(age)))


class FakeLLM:
    url = "http://127.0.0.1:8000"
    reachable = True

    def available(self):
        return self.reachable


class HealthCase(ServerCase):
    def setUp(self):
        health.reset()
        with store.connect() as c:
            c.execute("DELETE FROM jobs")
            c.execute("DELETE FROM audio_assets")
        self.addCleanup(health.reset)

    def levels(self, **patches):
        with mock.patch.object(health, "disk_usage", patches.get("disk", lambda p: usage(50))):
            health.reset()
            status, body = self.call("/api/health")
        self.assertEqual(status, 200, body)
        return {c["id"]: c for c in body["checks"]}, body


class CheckLevelsTest(HealthCase, unittest.TestCase):
    def test_everything_fine_is_ok(self):
        checks, body = self.levels()
        self.assertEqual(body["level"], "ok")
        self.assertTrue(all(c["level"] == "ok" for c in checks.values()), checks)
        self.assertTrue({"disk_free", "llm_reachable", "jobs_failed_1h", "audit_chain", "audio_cleanup_failed"} <= set(checks))

    def test_disk_free_warn_and_critical(self):
        checks, body = self.levels(disk=lambda p: usage(14))
        self.assertEqual((checks["disk_free"]["level"], body["level"]), ("warn", "warn"))
        checks, body = self.levels(disk=lambda p: usage(4))
        self.assertEqual((checks["disk_free"]["level"], body["level"]), ("critical", "critical"))
        self.assertTrue(checks["disk_free"]["message_zh"])
        checks, _ = self.levels(disk=lambda p: usage(15))
        self.assertEqual(checks["disk_free"]["level"], "ok")

    def test_failed_jobs_in_the_last_hour(self):
        put_failed_job(2)
        self.assertEqual(self.levels()[0]["jobs_failed_1h"]["level"], "ok")
        put_failed_job(1, age=timedelta(minutes=6))
        self.assertEqual(self.levels()[0]["jobs_failed_1h"]["level"], "warn")

    def test_old_failed_jobs_do_not_count(self):
        put_failed_job(5, age=timedelta(hours=2))
        self.assertEqual(self.levels()[0]["jobs_failed_1h"]["level"], "ok")

    def test_cleanup_failed_audio_older_than_an_hour_warns(self):
        put_cleanup_failed(timedelta(minutes=30))
        self.assertEqual(self.levels()[0]["audio_cleanup_failed"]["level"], "ok")
        put_cleanup_failed(timedelta(hours=2))
        self.assertEqual(self.levels()[0]["audio_cleanup_failed"]["level"], "warn")

    def test_llm_unreachable_is_critical(self):
        fake = FakeLLM()
        with mock.patch.object(server.ORCH, "llm", fake, create=True):
            self.assertEqual(self.levels()[0]["llm_reachable"]["level"], "ok")
            fake.reachable = False
            checks, body = self.levels()
        self.assertEqual((checks["llm_reachable"]["level"], body["level"]), ("critical", "critical"))

    def test_asr_is_skipped_in_process_and_critical_when_the_server_is_down(self):
        self.assertNotIn("asr_reachable", self.levels()[0])  # faster-whisper runs inside Haven
        with mock.patch.object(config, "ASR_BACKEND", "openai"), mock.patch.object(llm, "reachable", return_value=False):
            checks, _ = self.levels()
        self.assertEqual(checks["asr_reachable"]["level"], "critical")
        with mock.patch.object(config, "ASR_BACKEND", "openai"), mock.patch.object(llm, "reachable", return_value=True):
            self.assertEqual(self.levels()[0]["asr_reachable"]["level"], "ok")

    def test_a_check_that_raises_is_a_warning_not_a_500(self):
        with mock.patch.object(health, "disk_usage", side_effect=OSError("gone")):
            health.reset()
            status, body = self.call("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual({c["id"]: c for c in body["checks"]}["disk_free"]["level"], "warn")


class AuditChainTest(HealthCase, unittest.TestCase):
    def test_tampering_makes_the_chain_critical(self):
        store.audit("x", "one")
        store.audit("x", "two")
        self.assertEqual(self.levels()[0]["audit_chain"]["level"], "ok")
        conn = sqlite3.connect(config.DB_FILE)
        conn.execute("UPDATE audit_log SET detail = 'changed' WHERE id = (SELECT MIN(id) FROM audit_log)")
        conn.commit()
        conn.close()
        checks, body = self.levels()
        self.assertEqual((checks["audit_chain"]["level"], body["level"]), ("critical", "critical"))

    def test_the_chain_is_not_verified_again_within_six_hours(self):
        with mock.patch.object(store, "verify_audit", wraps=store.verify_audit) as verify:
            health.reset()
            for _ in range(3):
                self.call("/api/health")
            self.assertEqual(verify.call_count, 1)
            health.invalidate("disk_free")  # other checks expire on their own
            self.call("/api/health")
            self.assertEqual(verify.call_count, 1)

    def test_it_is_verified_again_after_six_hours(self):
        now = [1000.0]
        with mock.patch.object(health, "clock", lambda: now[0]), mock.patch.object(store, "verify_audit", wraps=store.verify_audit) as verify:
            health.reset()
            self.call("/api/health")
            now[0] += 5 * 3600
            self.call("/api/health")
            self.assertEqual(verify.call_count, 1)
            now[0] += 2 * 3600
            self.call("/api/health")
            self.assertEqual(verify.call_count, 2)


class CacheTest(HealthCase, unittest.TestCase):
    def test_checks_run_once_a_minute(self):
        calls = []
        now = [500.0]

        def disk(path):
            calls.append(path)
            return usage(50)

        with mock.patch.object(health, "clock", lambda: now[0]), mock.patch.object(health, "disk_usage", disk):
            health.reset()
            for _ in range(4):
                self.call("/api/health")
            self.assertEqual(len(calls), 1)
            now[0] += 59
            self.call("/api/health")
            self.assertEqual(len(calls), 1)
            now[0] += 2
            self.call("/api/health")
            self.assertEqual(len(calls), 2)


class RegistryTest(unittest.TestCase):
    def setUp(self):
        self.saved = dict(health.CHECKS)
        health.reset()

    def tearDown(self):
        health.CHECKS.clear()
        health.CHECKS.update(self.saved)
        health.reset()

    def test_a_new_check_is_one_function_and_a_decorator(self):
        @health.check("backup_age")
        def backup_age():
            return health.result("warn", "備份已超過 2 天沒有更新。", {"hours": 50})

        got = {r["id"]: r for r in health.run()}
        self.assertEqual(got["backup_age"], {"id": "backup_age", "level": "warn", "message_zh": "備份已超過 2 天沒有更新。", "value": {"hours": 50}})
        self.assertEqual(health.overall(list(got.values())), "warn")

    def test_a_check_may_return_none_to_be_skipped(self):
        health.check("nothing")(lambda: None)
        self.assertNotIn("nothing", {r["id"] for r in health.run()})

    def test_a_bad_level_is_refused(self):
        with self.assertRaises(ValueError):
            health.result("fine", "x")


class HealthSkipTest(HealthCase, unittest.TestCase):
    """HAVEN_HEALTH_SKIP: a test machine (the B70, simulated data) leaves out host checks it cannot pass."""

    def setUp(self):
        super().setUp()
        self.addCleanup(health.CHECKS.update, dict(health.CHECKS))
        health.check("backup_age")(lambda: health.result("critical", "這台主機還沒有成功備份過。"))
        health.check("disk_encryption")(lambda: health.result("warn", "沒有加密。", {"encrypted": False}))

    def test_skipped_checks_are_left_out_and_do_not_raise_the_level(self):
        checks, body = self.levels()
        self.assertEqual((checks["backup_age"]["level"], body["level"]), ("critical", "critical"))
        with mock.patch.object(config, "HEALTH_SKIP", ["backup_age", "disk_encryption"]):
            checks, body = self.levels()
            self.assertNotIn("backup_age", checks)
            self.assertNotIn("disk_encryption", checks)
            self.assertEqual(body["level"], "ok")
            self.assertIn("disk_free", checks)  # checks about Haven itself still run

    def test_only_host_checks_can_be_skipped(self):
        for kept in ("llm_reachable", "audit_chain", "disk_free", "jobs_failed_1h", "audio_cleanup_failed"):
            self.assertNotIn(kept, health.SKIPPABLE)
        with mock.patch.object(config, "HEALTH_SKIP", ["backup_age", "audit_chain"]):
            self.assertEqual(health.skipped(), ["backup_age"])
            self.assertIn("audit_chain", self.levels()[0])
            problems = health.skip_problems()
        self.assertEqual(len(problems), 1)
        self.assertIn("audit_chain", problems[0])

    def test_refused_on_the_clinic_network(self):
        with mock.patch.object(config, "HEALTH_SKIP", ["backup_age"]):
            self.assertEqual(health.skip_problems(), [])
            with mock.patch.object(config, "HOST", "192.168.1.20"):
                self.assertTrue(any("not loopback" in p for p in health.skip_problems()))
        with mock.patch.object(config, "HOST", "192.168.1.20"):
            self.assertEqual(health.skip_problems(), [])

    def test_status_names_what_is_skipped(self):
        status, body = self.call("/api/status")
        self.assertEqual((status, body["health_skipped"]), (200, []))
        with mock.patch.object(config, "HEALTH_SKIP", ["backup_age", "restore_verify_age"]):
            self.assertEqual(self.call("/api/status")[1]["health_skipped"], ["backup_age", "restore_verify_age"])


class WhoSeesWhatTest(AccountCase, unittest.TestCase):
    def setUp(self):
        health.reset()
        self.addCleanup(health.reset)

    def get(self, cookie=None, headers=None):
        return self.req("/api/health", cookie=cookie, headers=headers)

    def test_anonymous_gets_only_the_overall_level(self):
        with mock.patch.object(health, "disk_usage", lambda p: usage(3)):
            status, body, _ = self.get()
        self.assertEqual(status, 200)
        self.assertEqual(set(body), {"level", "locked", "support_contact"})
        self.assertEqual((body["level"], body["locked"]), ("critical", False))

    def test_therapist_sees_each_check_without_values(self):
        with mock.patch.object(health, "disk_usage", lambda p: usage(3)):
            status, body, _ = self.get(self.login("wang"))
        self.assertEqual(status, 200)
        self.assertEqual(set(body), {"level", "locked", "support_contact", "checks"})
        for c in body["checks"]:
            self.assertEqual(set(c), {"id", "level", "message_zh"})
        self.assertIn("critical", [c["level"] for c in body["checks"]])

    def test_admin_also_sees_the_values(self):
        status, body, _ = self.get(self.login("boss"))
        self.assertEqual(status, 200)
        by_id = {c["id"]: c for c in body["checks"]}
        self.assertTrue(all("value" in c for c in body["checks"]))
        self.assertIn("free_pct", by_id["disk_free"]["value"])

    def test_the_header_is_required_and_nothing_is_written(self):
        status, body, _ = self.req("/api/health", headers={"X-Haven": ""})
        self.assertEqual(status, 403)
        token = self.login("boss")
        before = len(store.recent_audit(10 ** 6))
        for cookie in (None, token):
            self.get(cookie)
        after = len(store.recent_audit(10 ** 6))
        self.assertEqual(before, after)

    def test_support_contact_is_configured(self):
        with mock.patch.object(config, "SUPPORT_CONTACT", "王小明 02-1234-5678"):
            self.assertEqual(self.get()[1]["support_contact"], "王小明 02-1234-5678")


if __name__ == "__main__":
    unittest.main()

"""Ticket 06 (clinic security): locked mode. HAVEN_ENCRYPT=1 with no passphrase and no tty
starts Haven locked; the passphrase is typed on the main PC and nowhere else."""

import importlib.util
import os
import sys
import unittest
from unittest import mock

from helpers import H, IsolatedData, ServerCase

from haven import audio as audio_store, config, crypto, jobs, server, store, unlock

HAS_CRYPTO = importlib.util.find_spec("cryptography") is not None
PASSPHRASE = "診所的通行碼-correct"
PROXY = dict(H, **{"X-Forwarded-For": "203.0.113.9"})


_since = [0]


def audit_rows(prefix="unlock"):
    """Unlock rows written since the test began (the audit log is shared by the class)."""
    with store.connect() as c:
        return c.execute("SELECT action, detail FROM audit_log WHERE action LIKE ? AND id > ? ORDER BY id",
                         (prefix + "%", _since[0])).fetchall()


class LanProblemsTest(unittest.TestCase):
    def problems(self, encrypt):
        from haven import accounts
        env = {"HAVEN_ENCRYPT": "1"} if encrypt else {"HAVEN_ENCRYPT": "0"}
        with IsolatedData():
            accounts.set_user("wang", "王心理師", "a-long-enough-pass-1")
            with mock.patch.dict(os.environ, env), mock.patch.object(config, "TLS_CERT", "c.pem"), \
                    mock.patch.object(config, "TLS_KEY", "k.pem"), mock.patch.object(config, "HOSTNAMES", ["192.168.1.20"]):
                return server.lan_problems("0.0.0.0")

    def test_lan_mode_needs_encryption(self):
        got = self.problems(False)
        self.assertEqual(len(got), 1)
        self.assertIn("HAVEN_ENCRYPT", got[0])

    def test_nothing_missing_with_encryption(self):
        self.assertEqual(self.problems(True), [])

    def test_loopback_needs_nothing(self):
        with mock.patch.dict(os.environ, {"HAVEN_ENCRYPT": "0"}):
            self.assertEqual(server.lan_problems("127.0.0.1"), [])


@unittest.skipUnless(HAS_CRYPTO, "cryptography not installed")
class StartLockedDecisionTest(unittest.TestCase):
    def decide(self, env, tty, key_file=True):
        with IsolatedData() as data:
            if key_file:
                (data.dir / "key.json").write_text("{}")
            clean = {k: v for k, v in os.environ.items() if k not in ("HAVEN_PASSPHRASE", "HAVEN_ENCRYPT")}
            with mock.patch.dict(os.environ, dict(clean, **env), clear=True), \
                    mock.patch.object(sys, "stdin", mock.Mock(isatty=lambda: tty)):
                return crypto.should_start_locked()

    def test_locked_when_encrypt_no_passphrase_no_tty(self):
        self.assertTrue(self.decide({"HAVEN_ENCRYPT": "1"}, tty=False))

    def test_not_locked_with_a_passphrase(self):
        self.assertFalse(self.decide({"HAVEN_ENCRYPT": "1", "HAVEN_PASSPHRASE": "x"}, tty=False))

    def test_not_locked_with_a_tty(self):
        self.assertFalse(self.decide({"HAVEN_ENCRYPT": "1"}, tty=True))

    def test_not_locked_without_encryption(self):
        self.assertFalse(self.decide({}, tty=False))

    def test_first_start_has_no_key_to_unlock_with(self):
        # A new passphrase is chosen on a terminal (typed twice), never through the web page.
        with self.assertRaises(SystemExit):
            with IsolatedData():
                clean = {k: v for k, v in os.environ.items() if k != "HAVEN_PASSPHRASE"}
                with mock.patch.dict(os.environ, dict(clean, HAVEN_ENCRYPT="1"), clear=True), \
                        mock.patch.object(sys, "stdin", mock.Mock(isatty=lambda: False)):
                    crypto.should_start_locked()


@unittest.skipUnless(HAS_CRYPTO, "cryptography not installed")
class LockedServerTest(ServerCase, unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"HAVEN_ENCRYPT": "1"})
        self.env.start()
        crypto.lock()
        crypto.unlock(PASSPHRASE)  # makes data/key.json, as a first start on a terminal does
        crypto.lock()
        unlock.reset()
        unlock.enter_locked()
        with store.connect() as c:
            _since[0] = c.execute("SELECT COALESCE(MAX(id), 0) FROM audit_log").fetchone()[0]
        self.sweeper = mock.patch.object(audio_store, "start_sweeper")
        self.sweeper_started = self.sweeper.start()
        self.contact = mock.patch.object(config, "SUPPORT_CONTACT", "小張 0912-000-000")
        self.contact.start()

    def tearDown(self):
        self.contact.stop()
        self.sweeper.stop()
        unlock.reset()
        crypto.lock()
        self.env.stop()

    def attempt(self, passphrase, headers=None):
        return self.call("/api/unlock", {"passphrase": passphrase}, headers=headers)

    def test_other_apis_answer_503_locked_with_the_contact(self):
        for path in ("/api/clients", "/api/me", "/api/status", "/api/templates", "/api/sessions/C001-S01"):
            status, body = self.call(path)
            self.assertEqual(status, 503, path)
            self.assertEqual(body["error"], "locked")
            self.assertEqual(body["message_zh"], "系統尚未解鎖，請聯絡小張 0912-000-000在主機上解鎖")
        status, body = self.call("/api/clients", {"name": "x"})
        self.assertEqual((status, body["error"]), (503, "locked"))

    def test_locked_with_encrypted_accounts(self):
        # The clinic set-up: accounts exist and users.json is encrypted. While locked it cannot
        # be read, yet Haven must still start, answer /api/health and know sign-in is required.
        from haven import accounts
        crypto.unlock(PASSPHRASE)
        accounts.set_user("wang", "王心理師", "a-long-password-1")
        crypto.lock()
        try:
            self.assertTrue(accounts.users_file().exists())
            self.assertTrue(accounts.required())
            status, body = self.call("/api/health")
            self.assertEqual(status, 200)
            self.assertIs(body["locked"], True)
            self.assertNotIn("checks", body)  # nobody is signed in
            self.assertEqual(self.call("/api/clients")[1]["error"], "locked")
        finally:
            accounts.users_file().unlink()

    def test_media_is_locked_too(self):
        status, body = self.call("/media/audio/anything", headers={})
        self.assertEqual((status, body["error"]), (503, "locked"))

    def test_contact_falls_back_to_maintenance_staff(self):
        with mock.patch.object(config, "SUPPORT_CONTACT", ""):
            _, body = self.call("/api/clients")
        self.assertEqual(body["message_zh"], "系統尚未解鎖，請聯絡維護人員在主機上解鎖")

    def test_static_files_and_health_work(self):
        import urllib.request
        with urllib.request.urlopen(self.base + "/") as r:
            self.assertEqual(r.status, 200)
        status, body = self.call("/api/health")
        self.assertEqual(status, 200)
        self.assertIs(body["locked"], True)
        self.assertIs(body["local"], True)  # this request came from this machine
        _, via_proxy = self.call("/api/health", headers=PROXY)
        self.assertIs(via_proxy["local"], False)
        unlock.reset()
        self.assertNotIn("local", self.call("/api/health")[1])  # only said while locked

    def test_unlock_needs_the_csrf_header(self):
        status, _ = self.attempt(PASSPHRASE, headers={"Content-Type": "application/json"})
        self.assertEqual(status, 403)
        self.assertTrue(unlock.is_locked())

    def test_unlock_refused_from_off_machine_or_through_a_proxy(self):
        status, _ = self.attempt(PASSPHRASE, headers=PROXY)
        self.assertEqual(status, 404)
        with mock.patch.dict(os.environ, {"HAVEN_TRUST_LOOPBACK": "0"}):
            status, _ = self.attempt(PASSPHRASE)
        self.assertEqual(status, 404)
        self.assertTrue(unlock.is_locked())
        self.assertFalse(crypto.unlocked())

    def test_five_wrong_tries_then_five_minutes_off_each_audited_without_the_passphrase(self):
        now = [1000.0]
        with mock.patch.object(unlock, "clock", lambda: now[0]):
            for i in range(5):
                status, body = self.attempt(f"wrong-{i}-秘密")
                self.assertEqual(status, 401, i)
                self.assertTrue(body["message_zh"])
            status, body = self.attempt(PASSPHRASE)  # even the right one is refused now
            self.assertEqual((status, body["error"]), (429, "too many attempts"))
            self.assertTrue(unlock.is_locked())
            now[0] += 301
            status, _ = self.attempt(PASSPHRASE)
            self.assertEqual(status, 200)
        rows = audit_rows()
        self.assertEqual([a for a, _ in rows], ["unlock_failed"] * 5 + ["unlock_refused", "unlock_ok"])
        text = " ".join(f"{a} {d}" for a, d in rows)
        self.assertNotIn("wrong-", text)
        self.assertNotIn(PASSPHRASE, text)
        self.assertNotIn("秘密", text)

    def test_a_refused_off_machine_attempt_is_audited_too(self):
        self.attempt(PASSPHRASE, headers=PROXY)
        self.assertEqual([a for a, _ in audit_rows()], ["unlock_refused"])

    def test_success_opens_the_apis_and_marks_cut_off_jobs_interrupted(self):
        with store.connect() as c:
            c.execute("INSERT INTO jobs (job_id, session_id, kind, status, created_at, updated_at) VALUES ('job-cut-off-1', 'S', 'transcribe', 'running', '', '')")
        status, body = self.attempt(PASSPHRASE)
        self.assertEqual((status, body), (200, {"unlocked": True}))
        self.assertFalse(unlock.is_locked())
        self.assertTrue(crypto.unlocked())
        self.assertEqual(jobs.get("job-cut-off-1")["status"], "interrupted")
        self.sweeper_started.assert_called_once()
        status, _ = self.call("/api/clients")
        self.assertEqual(status, 200)
        _, health = self.call("/api/health")
        self.assertIs(health["locked"], False)
        # The audit chain was verified and seeded into the health cache, as serve() does.
        self.assertEqual([r["id"] for r in __import__("haven.health", fromlist=["x"]).run() if r["id"] == "audit_chain"], ["audit_chain"])

    def test_no_way_back_to_locked(self):
        self.attempt(PASSPHRASE)
        status, _ = self.attempt(PASSPHRASE)
        self.assertEqual(status, 404)  # the endpoint is gone once unlocked
        self.assertEqual(self.call("/api/clients")[0], 200)  # and nothing locks it again

    def test_a_wrong_key_does_not_start_anything(self):
        self.attempt("nope")
        self.sweeper_started.assert_not_called()
        self.assertTrue(unlock.is_locked())


if __name__ == "__main__":
    unittest.main()

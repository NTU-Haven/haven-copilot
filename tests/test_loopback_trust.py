"""Ticket 01: a connection is trusted as "this machine" only when it is loopback, carries no
proxy header and HAVEN_TRUST_LOOPBACK is not 0. Through the HTTP seam (the test client is on 127.0.0.1)."""
from __future__ import annotations

import unittest
from unittest import mock

from haven import config, store
from test_accounts import PASSWORD, AccountCase


class AdminLoopbackTest(AccountCase, unittest.TestCase):
    def test_plain_local_admin_works(self):
        self.assertEqual(self.req("/api/admin", cookie=self.login("boss"))[0], 200)

    def test_forwarding_headers_make_admin_refuse(self):
        boss = self.login("boss")
        for h in ("Forwarded", "X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto", "X-Real-IP"):
            with self.subTest(header=h):
                status, body, _ = self.req("/api/admin", cookie=boss, headers={h: "203.0.113.9"})
                self.assertEqual(status, 403)
                self.assertIn("主機", body["message_zh"])

    def test_trust_loopback_off_refuses_admin(self):
        boss = self.login("boss")
        with mock.patch.dict("os.environ", {"HAVEN_TRUST_LOOPBACK": "0"}):
            self.assertEqual(self.req("/api/admin", cookie=boss)[0], 403)
        self.assertEqual(self.req("/api/admin", cookie=boss)[0], 200)


class LockoutTest(AccountCase, unittest.TestCase):
    def setUp(self):
        from haven import accounts
        accounts._FAILURES.clear()

    def fail(self, user, n, headers=None):
        for _ in range(n):
            self.req("/api/login", {"username": user, "password": "wrong-password"}, headers=headers)

    def test_untrusted_lockout_counts_by_account_only(self):
        proxy = {"X-Forwarded-For": "203.0.113.9"}
        self.fail("wang", 5, proxy)
        self.assertEqual(self.req("/api/login", {"username": "wang", "password": PASSWORD}, headers=proxy)[0], 401)  # wang is locked
        self.assertEqual(self.req("/api/login", {"username": "lin", "password": PASSWORD}, headers=proxy)[0], 200)

    def test_trusted_lockout_still_counts_the_address(self):
        self.fail("wang", 5)
        self.assertEqual(self.req("/api/login", {"username": "lin", "password": PASSWORD})[0], 401)

    def test_proxy_sign_in_is_noted_in_the_audit(self):
        self.req("/api/login", {"username": "wang", "password": PASSWORD}, headers={"X-Forwarded-For": "203.0.113.9"})
        row = next(a for a in store.recent_audit(5) if a["action"] == "sign_in")
        self.assertIn("via proxy", row["detail"])
        self.assertNotIn("203.0.113.9", row["detail"])
        self.req("/api/login", {"username": "wang", "password": PASSWORD})
        row = next(a for a in store.recent_audit(5) if a["action"] == "sign_in")
        self.assertNotIn("via proxy", row["detail"])


if __name__ == "__main__":
    unittest.main()

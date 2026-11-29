"""UX round 1, ticket 06: a therapist adds a client to their own list (POST /api/clients).
The owner is the signed-in therapist, never one named in the request. All data is simulated."""

import json
import sqlite3
import unittest

from helpers import H, ServerCase
from test_accounts import AccountCase

from haven import config, store
from haven.orchestrator import load_clients


def owner(client_id):
    return next(c for c in load_clients() if c["id"] == client_id).get("therapist_user")


class OwnClientTest(AccountCase, unittest.TestCase):

    def test_new_client_belongs_to_the_therapist_and_only_they_see_it(self):
        wang, lin = self.login("wang"), self.login("lin")
        status, body, _ = self.req("/api/clients", {"id": "c101", "alias": "小明（化名）", "age": 31, "presenting_concern": "失眠",
                                                  "username": "lin", "therapist_user": "lin"}, cookie=wang)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["client"]["id"], "C101")  # upper-cased
        self.assertEqual(owner("C101"), "wang")  # the request's owner is ignored
        self.assertIn("C101", [c["id"] for c in self.req("/api/clients", cookie=wang)[1]])
        self.assertNotIn("C101", [c["id"] for c in self.req("/api/clients", cookie=lin)[1]])
        self.assertEqual(self.req("/api/clients/C101/brief", cookie=wang)[0], 200)
        self.assertEqual(self.req("/api/clients/C101/brief", cookie=lin)[0], 404)

    def test_bad_id_missing_alias_and_duplicates_say_why_in_chinese(self):
        wang = self.login("wang")
        for body in ({"id": "1AB", "alias": "甲"}, {"id": "C", "alias": "甲"}, {"id": "C102", "alias": "  "},
                     {"id": "C102"}, {"alias": "甲"}, {"id": "C102", "alias": "甲", "age": "三十"}):
            status, answer, _ = self.req("/api/clients", body, cookie=wang)
            self.assertEqual(status, 400, body)
            self.assertTrue(answer["message_zh"] and answer["message_zh"] != "送出的資料格式不正確。", answer)
        self.assertEqual(self.req("/api/clients", {"id": "C103", "alias": "乙"}, cookie=wang)[0], 200)
        status, answer, _ = self.req("/api/clients", {"id": "c103", "alias": "丙"}, cookie=self.login("lin"))
        self.assertEqual(status, 409)
        self.assertIn("已經有人使用", answer["message_zh"])
        self.assertEqual(self.req("/api/clients", {"id": "C001", "alias": "丙"}, cookie=wang)[0], 409)  # an existing client

    def test_audit_holds_the_id_only(self):
        wang = self.login("wang")
        self.assertEqual(self.req("/api/clients", {"id": "C104", "alias": "祕密化名", "presenting_concern": "祕密主訴"}, cookie=wang)[0], 200)
        with sqlite3.connect(config.DB_FILE) as c:
            rows = [r[0] for r in c.execute("SELECT detail FROM audit_log WHERE action = 'client_created'")]
        self.assertIn("[wang] C104", rows)  # who did it, and the id
        self.assertFalse(any("祕密" in r for r in rows))

    def test_signed_out_and_admin_cannot_use_it_and_the_admin_page_still_can(self):
        self.assertEqual(self.req("/api/clients", {"id": "C105", "alias": "甲"})[0], 401)
        boss = self.login("boss")
        self.assertEqual(self.req("/api/clients", {"id": "C105", "alias": "甲"}, cookie=boss)[0], 403)
        status, overview, _ = self.req("/api/admin/clients", {"id": "C105", "alias": "甲", "username": "lin"}, cookie=boss)
        self.assertEqual(status, 200, overview)
        self.assertEqual(owner("C105"), "lin")
        self.assertFalse(any(c["id"] == "C106" for c in load_clients()))

    def test_needs_the_x_haven_header(self):
        wang = self.login("wang")
        status, _, _ = self.req("/api/clients", {"id": "C107", "alias": "甲"}, cookie=wang, headers={"X-Haven": ""})
        self.assertNotEqual(status, 200)
        self.assertFalse(any(c["id"] == "C107" for c in load_clients()))


class OwnClientWithoutAccountsTest(ServerCase, unittest.TestCase):
    """One machine with no sign-in: the client is added with no owner, like the demo clients."""

    def test_add_without_accounts(self):
        status, body = self.call("/api/clients", {"id": "C201", "alias": "單機（化名）"})
        self.assertEqual(status, 200, body)
        self.assertIsNone(owner("C201"))
        self.assertIn("C201", [c["id"] for c in self.call("/api/clients")[1]])


if __name__ == "__main__":
    unittest.main()

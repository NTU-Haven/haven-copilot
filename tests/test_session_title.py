"""UX round 1, ticket 07: a session's display name. Kept outside the transcript file, so the
transcript hash recorded at confirmation and the confirmed note stay the same. All data is simulated."""

import sqlite3
import unittest

from helpers import ServerCase
from test_accounts import AccountCase
from test_regenerate import LINES, plain

from haven import config, signing, store

TITLE = "/api/sessions/{}/title"


class SessionTitleTest(ServerCase, unittest.TestCase):

    def add(self, sid, no):
        self.data.add_session(sid, LINES, session_no=no)
        return sid

    def test_set_trim_clear_and_limit(self):
        sid = self.add("C001-S51", 51)
        status, r = self.call(TITLE.format(sid), {"title": "  第一次談 母親\n議題  "})
        self.assertEqual((status, r["title"]), (200, "第一次談 母親 議題"), r)
        self.assertEqual(self.call(f"/api/sessions/{sid}/open", {})[1]["title"], "第一次談 母親 議題")
        status, r = self.call(TITLE.format(sid), {"title": "字" * 41})
        self.assertEqual(status, 400, r)
        self.assertIn("40", r["message_zh"])
        self.assertEqual(self.call(TITLE.format(sid), {"title": ""})[1]["title"], "")
        self.assertEqual(self.call(f"/api/sessions/{sid}/open", {})[1]["title"], "")
        self.assertEqual(self.call(TITLE.format(sid), {"title": 5})[0], 400)

    def test_a_session_without_a_name_reads_as_before(self):
        sid = self.add("C001-S52", 52)
        status, view = self.call(f"/api/sessions/{sid}/open", {})
        self.assertEqual((status, view["title"]), (200, ""))
        self.assertEqual(view["session_id"], sid)

    def test_client_page_lists_the_name(self):
        status, brief = self.call("/api/clients/C001/brief")
        self.assertEqual(status, 200)
        sid = brief["sessions_meta"][0]["session_id"]
        self.assertEqual(brief["sessions_meta"][0]["title"], "")
        self.call(TITLE.format(sid), {"title": "工作壓力"})
        meta = {m["session_id"]: m for m in self.call("/api/clients/C001/brief")[1]["sessions_meta"]}
        self.assertEqual(meta[sid]["title"], "工作壓力")

    def test_confirmed_session_can_be_renamed_and_nothing_signed_changes(self):
        sid = self.add("C001-S53", 53)
        _, view = self.call(f"/api/sessions/{sid}/open", {})
        status, sig = self.call(f"/api/sessions/{sid}/sign", {"note": plain(view), "signed_by": "王心理師"})
        self.assertEqual(status, 200, sig)
        before = store.get_signature(sid)
        transcript_hash = signing.transcript_sha256(sid)
        status, r = self.call(TITLE.format(sid), {"title": "已確認的那次"})
        self.assertEqual(status, 200, r)
        self.assertEqual(store.get_signature(sid), before)  # note, note hash, transcript hash, signer, time
        self.assertEqual(signing.transcript_sha256(sid), transcript_hash)  # the transcript file is untouched
        self.assertEqual(self.call(f"/api/sessions/{sid}")[1]["title"], "已確認的那次")

    def test_audit_names_the_session_not_the_title(self):
        sid = self.add("C001-S54", 54)
        self.call(TITLE.format(sid), {"title": "祕密名稱"})
        with sqlite3.connect(config.DB_FILE) as c:
            rows = [r[0] for r in c.execute("SELECT detail FROM audit_log WHERE action = 'session_renamed'")]
        self.assertIn(sid, rows)
        self.assertFalse(any("祕密" in r for r in rows))

    def test_unknown_session_is_404(self):
        self.assertEqual(self.call(TITLE.format("C001-S99"), {"title": "x"})[0], 404)


class SessionTitleAccessTest(AccountCase, unittest.TestCase):

    def test_other_therapist_gets_404_and_nothing_changes(self):
        sid = "C001-S55"
        self.data.add_session(sid, LINES, session_no=55)
        lin = self.login("lin")
        status, _, _ = self.req(TITLE.format(sid), {"title": "不是我的"}, cookie=lin)
        self.assertEqual(status, 404)
        status, r, _ = self.req(TITLE.format(sid), {"title": "我的"}, cookie=self.login("wang"))
        self.assertEqual((status, r["title"]), (200, "我的"))


if __name__ == "__main__":
    unittest.main()

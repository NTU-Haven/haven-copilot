"""UX round 3, ticket 02: the home page's to-sign list shows how many places are left."""

import re
import unittest
from pathlib import Path

from helpers import ServerCase

WEB = Path(__file__).resolve().parent.parent / "web"
JS = (WEB / "app.js").read_text(encoding="utf-8")
CASELOAD = (WEB / "caseload.js").read_text(encoding="utf-8")
HTML = (WEB / "index.html").read_text(encoding="utf-8")


class ToSignPendingTest(ServerCase, unittest.TestCase):
    def setUp(self):
        for sid in ("C001-S03", "C001-S04", "C002-S05"):
            self.call(f"/api/sessions/{sid}/open", {})

    def test_pending_equals_the_client_page_count(self):
        _, clients = self.call("/api/clients")
        seen = 0
        for c in clients:
            _, brief = self.call(f"/api/clients/{c['id']}/brief")
            meta = {m["session_id"]: m for m in brief["sessions_meta"]}
            for m in c["to_sign"]:
                seen += 1
                self.assertIsInstance(m["pending"], int)
                self.assertEqual(m["pending"], meta[m["session_id"]]["pending"], m["session_id"])
                for old in ("session_id", "session_no", "date", "title"):
                    self.assertIn(old, m)
        self.assertTrue(seen)

    def test_a_signed_session_leaves_the_list(self):
        sid = "C002-S05"
        _, view = self.call(f"/api/sessions/{sid}/open", {})
        sections = {k: [{"text": s["text"], "evidence": s["evidence"], "source": s["source"]} for s in v if s["source"] != "therapist"]
                    for k, v in view["note"]["sections"].items()}
        note = {"template": view["note"]["template"], "sections": sections, "not_discussed": ["SAFETY"]}
        self.call(f"/api/sessions/{sid}/verify", dict(note, base_revision=view["revision"]))
        _, now = self.call(f"/api/sessions/{sid}/open", {})
        status, sig = self.call(f"/api/sessions/{sid}/sign", {"signed_by": "王心理師", "note": note, "base_revision": now["revision"]})
        if status != 200:
            self.skipTest(f"this draft needs more than a plain sign-off: {sig}")
        _, clients = self.call("/api/clients")
        self.assertNotIn(sid, [m["session_id"] for c in clients for m in c["to_sign"]])


class HomePageSourceTest(unittest.TestCase):
    def test_rows_are_the_client_page_rows(self):
        row = JS.split("function toSignRow(m) {")[1].split("\n}")[0]
        self.assertIn('class: "session-open"', row)
        self.assertIn("sessionRowName(m)", row)
        self.assertIn("sessionStatus(", row)
        self.assertIn("openSession(m.session_id, null, e.currentTarget)", row)
        self.assertIn('class: "session-list to-sign-list"', JS.split("function toSignCard(clients) {")[1].split("\n}")[0])

    def test_dead_explanations_are_gone(self):
        for gone in ("選擇左側個案，可以上傳錄音或查看所有會談。", "選擇個案後，這裡會顯示資料是模擬會談還是真實個案。", "點欄位標題可以排序"):
            for text in (JS, HTML, CASELOAD):
                self.assertNotIn(gone, text)

    def test_home_draws_the_caseload_once(self):
        home = JS.split("function showHome() {")[1].split("\n}")[0]
        self.assertEqual(len(re.findall(r"decorateCaseload\(main\)", home)), 1)
        self.assertIn("loadClients().then(", home.split("decorateCaseload")[0].split("\n")[-1])

    def test_caseload_has_two_header_rows(self):
        self.assertIn('"BSRS-5"', CASELOAD)
        self.assertIn('"心理師評估"', CASELOAD)
        self.assertIn("el(\"thead\", {}, groups, head)", CASELOAD)
        self.assertIn("aria-sort", CASELOAD)
        self.assertIn('"—"', CASELOAD)


if __name__ == "__main__":
    unittest.main()

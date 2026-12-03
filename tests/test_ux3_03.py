"""UX round 3 ticket 03: the health banner is one line that expands."""

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
JS = (REPO / "web" / "app.js").read_text(encoding="utf-8")
CSS = (REPO / "web" / "style.css").read_text(encoding="utf-8")
LOAD = JS[JS.index("async function loadHealth"):JS.index("function watchHealth")]


class HealthBannerOneLineTest(unittest.TestCase):
    def test_many_problems_collapse_into_details(self):
        self.assertIn('el("details"', LOAD)
        self.assertIn('el("summary"', LOAD)  # native, so Enter/Space and screen readers work
        self.assertIn("主機有 ${msgs.length} 項嚴重問題", LOAD)
        self.assertIn("詳情", LOAD)
        self.assertIn("msgs.map((t) => el(\"li\"", LOAD)  # every message_zh listed when open

    def test_contact_appears_once(self):
        # The contact is built once and added at most once per line (both branches use `tail`);
        # a message that already says 聯絡維護人員 gets no second contact unless one is named (UX3-11).
        self.assertEqual(len(re.findall(r"\$\{contact\}", LOAD)), 1)
        self.assertEqual(len(re.findall(r"\$\{tail\}", LOAD)), 2)
        self.assertIn('h.support_contact || !first.includes("聯絡維護人員")', LOAD)
        self.assertIn('"請聯絡維護人員"', LOAD)
        self.assertIn("h.support_contact", LOAD)

    def test_no_close_button_and_no_innerhtml(self):
        self.assertNotIn("button", LOAD)
        self.assertNotIn("innerHTML", LOAD)

    def test_hidden_on_admin_page_only_by_page_class(self):
        self.assertIn("body.page-admin .health-banner { display: none; }", CSS)
        self.assertIn('classList.toggle("page-admin", kind === "admin")', JS)

    def test_ticket_02_rules_kept(self):
        self.assertIn("HEALTH_EVERY_MS = 60000", JS)
        self.assertIn("me.login_required && !me.user", LOAD)


if __name__ == "__main__":
    unittest.main()

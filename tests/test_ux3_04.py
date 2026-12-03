"""UX round 3 ticket 04: the admin page shows the result of an action on the card it came from."""
import re
import unittest
import urllib.request
from pathlib import Path

from helpers import ServerCase

WEB = Path(__file__).resolve().parent.parent / "web"
JS = (WEB / "app.js").read_text(encoding="utf-8")
CSS = (WEB / "style.css").read_text(encoding="utf-8")
HTML = (WEB / "index.html").read_text(encoding="utf-8")


class AdminFeedbackSourceTest(unittest.TestCase):
    def admin_js(self):
        return JS[JS.index("function renderAdmin"):JS.index("// A client's signed records")]

    def test_each_card_has_its_own_status_region_at_the_top(self):
        a = self.admin_js()
        self.assertIn('role: "status"', a)
        self.assertIn('adminCard("users"', a)
        self.assertIn('adminCard("clients"', a)
        self.assertIn("msgs.access", a)  # the access form has its own
        self.assertNotIn("    msg));", a)  # no single message at the bottom of the page

    def test_result_goes_to_the_card_that_acted_and_errors_use_the_error_style(self):
        a = self.admin_js()
        self.assertIn('act("users", "/api/admin/users"', a)
        self.assertIn('act("clients", `/api/admin/clients/${encodeURIComponent(c.id)}/assign`', a)
        self.assertIn('say("access", err.message, true)', a)
        self.assertIn('say(key, err.message, true)', a)
        self.assertIn('"admin-msg problem"', a)
        self.assertNotIn("setTimeout(() => say", a)  # nothing fades away
        self.assertRegex(CSS, r"\.admin \.admin-msg\.problem \{")

    def test_redraw_restores_scroll_and_focuses_the_card_not_the_system_heading(self):
        a = self.admin_js()
        self.assertIn("window.scrollBy(0,", a)
        self.assertIn('card.querySelector("h2").focus({ preventScroll: true })', a)
        self.assertIn("if (!notice) {", a)  # only a first visit focuses the first heading
        self.assertIn("if (systemCard) return systemCard;", JS)  # the status card is not rebuilt, so the page keeps its height
        self.assertIn('el("h2", {}, "系統狀態")', JS)

    def test_admin_page_hides_the_sidebar(self):
        self.assertIn('document.body.classList.toggle("page-admin", kind === "admin")', JS)
        self.assertIn("body.page-admin .sidebar { display: none; }", CSS)
        self.assertIn("body.page-admin .layout { grid-template-columns: minmax(0, 1fr); }", CSS)

    def test_keyboard_focus_ring_survives(self):
        self.assertIn(":focus-visible { outline: 2px solid var(--ink); outline-offset: 2px; }", CSS)
        self.assertIn(".admin h2:focus:not(:focus-visible)", CSS)

    def test_favicon_is_declared_and_exists(self):
        self.assertRegex(HTML, r'<link rel="icon"[^>]*href="favicon.svg"')
        self.assertTrue((WEB / "favicon.svg").is_file())


class FaviconServedTest(ServerCase, unittest.TestCase):
    def test_favicon_is_200_under_the_strict_policy(self):
        with urllib.request.urlopen(self.base + "/favicon.svg") as r:
            self.assertEqual(r.status, 200)
            self.assertTrue(r.headers["Content-Type"].startswith("image/svg+xml"))
            self.assertTrue(r.headers["Content-Security-Policy"].startswith("default-src 'self';"))


if __name__ == "__main__":
    unittest.main()

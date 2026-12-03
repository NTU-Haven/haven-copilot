"""UX round 3 ticket 05: the admin page's 系統狀態 is tiered by the level of each check."""
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
JS = (WEB / "app.js").read_text(encoding="utf-8")
CSS = (WEB / "style.css").read_text(encoding="utf-8")


class StatusTiersSourceTest(unittest.TestCase):
    def render(self):
        return JS[JS.index("function checkItem"):JS.index("const SKIPPED_NAMES")]

    def test_critical_then_warn_then_ok(self):
        r = self.render()
        self.assertIn('"需要處理"', r)
        self.assertIn('"注意"', r)
        self.assertLess(r.index('"需要處理"'), r.index('"注意"'))
        self.assertLess(r.index('"注意"'), r.index('class: "checks-ok"'))
        self.assertIn("if (warn.length)", r)  # no warn items: no section

    def test_passing_checks_are_folded_with_a_count(self):
        r = self.render()
        self.assertIn("el(\"details\", { class: \"checks-ok\"", r)
        self.assertIn("項檢查都正常", r)
        self.assertIn("其他 ${other.length} 項正常", r)

    def test_light_words_stay_so_colour_is_not_the_only_signal(self):
        self.assertIn('critical: "✕ 嚴重"', JS)
        self.assertIn("LIGHTS[c.level]", self.render())

    def test_current_settings_are_collapsed_and_keep_skipped_names(self):
        sec = JS[JS.index("function systemSection"):JS.index("status & client list")]
        self.assertIn('class: "system-config"', sec)
        self.assertNotIn("open:", sec)
        self.assertIn("s.health_skipped", sec)
        self.assertIn('id: "system-checks"', sec)

    def test_left_rules_in_css(self):
        self.assertIn(".check-tier.critical .health-list li { border-left-color: var(--error)", CSS)
        self.assertIn(".check-tier.warn .health-list li { border-left-color: var(--attention)", CSS)

    def test_no_html_injection(self):
        self.assertNotIn("innerHTML", self.render())


if __name__ == "__main__":
    unittest.main()

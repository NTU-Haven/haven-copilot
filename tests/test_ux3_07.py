"""UX round 3, ticket 07: the ⋯ menus of an issue note (web/issues.js, web/style.css). Source checks."""
import re
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
JS = (WEB / "issues.js").read_text(encoding="utf-8")
CSS = (WEB / "style.css").read_text(encoding="utf-8")


class IssueMenusSourceTest(unittest.TestCase):
    def test_no_select_per_sentence_or_issue(self):
        self.assertNotIn('el("select"', JS)
        self.assertNotIn("issueSelect", JS)
        self.assertNotIn("sentenceMoves", JS)
        self.assertNotIn("sentence-moves", CSS)
        self.assertNotIn("link danger", JS)  # no always-visible 刪除議題 link

    def test_button_opens_a_menu(self):
        for part in ('"aria-haspopup": "menu"', '"aria-expanded": "false"', 'role: "menu"', "menuitemradio", '"Escape"', '"ArrowDown"', '"ArrowUp"'):
            self.assertIn(part, JS, part)
        self.assertIn("closeMenu(true)", JS)  # Esc and a click outside return the focus to the ⋯

    def test_menu_contents(self):
        for word in ("移到議題", "改成 ", "刪除這一句", "改名", "合併到", "刪除議題", "＋ 新增句子"):
            self.assertIn(word, JS, word)

    def test_agreements_has_no_menu_and_moves_in_become_i(self):
        head = JS.split("function issueHead")[1].split("\n}")[0]
        self.assertIn("agreementsLabel()", head)
        self.assertIn('issue.label === agreementsLabel() ? "I"', JS.replace("noteIssues[issue].label", "issue.label"))

    def test_signed_note_has_no_menu_or_add(self):
        cards = JS.split("function issueCards")[1].split("\nfunction addIssueSentence")[0]
        self.assertRegex(cards, r"locked \? sentenceRow\(key, s\)")
        self.assertRegex(cards, r"locked \? null : el\(\"button\"[^\n]*＋ 新增句子")
        self.assertIn("locked ? el(\"h5\"", cards)  # the locked head is a plain heading

    def test_one_add_button_per_cell(self):
        self.assertEqual(JS.count("＋ 新增句子"), 1)

    def test_quiet_by_default_and_24px(self):
        self.assertRegex(CSS, r"button\.more-btn \{[^}]*min-width: max\(24px, var\(--space-5\)\)[^}]*min-height: max\(24px, var\(--space-5\)\)")
        self.assertRegex(CSS, r"button\.more-btn \{[^}]*color: var\(--muted\)")
        self.assertIn(".issue-sentence:focus-within .more-btn", CSS)
        self.assertIn(".issue-sentence:hover .more-btn", CSS)
        self.assertIn('button.more-btn[aria-expanded="true"]', CSS)

    def test_el_only(self):
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", ".style.", "draggable"):
            self.assertNotIn(bad, JS)


if __name__ == "__main__":
    unittest.main()

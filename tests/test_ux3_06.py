"""UX round 3 ticket 06: accounts are edited in place; admin forms are one column."""
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
JS = (WEB / "app.js").read_text(encoding="utf-8")
CSS = (WEB / "style.css").read_text(encoding="utf-8")
ADMIN = JS[JS.index("function renderAdmin"):JS.index("// A client's signed records")]


class UxRound3SourceTest(unittest.TestCase):
    def test_edit_opens_under_the_row_with_a_read_only_username(self):
        self.assertIn('class: "edit-row"', ADMIN)
        self.assertIn('name: "username", value: u.username, readonly: true', ADMIN)
        self.assertIn('"儲存修改"', ADMIN)
        self.assertIn('"取消"', ADMIN)

    def test_one_row_open_and_discard_is_confirmed(self):
        self.assertIn("let open = null;", ADMIN)
        self.assertIn("leaveEdit()", ADMIN)
        self.assertIn("要放棄修改嗎？", ADMIN)
        self.assertIn("if (refocus) button.focus();", ADMIN)

    def test_save_sends_the_same_request_as_before(self):
        self.assertIn('act("users", "/api/admin/users", { username: u.username, display_name: f.display_name.value, role: f.role.value, password: f.password.value }', ADMIN)

    def test_add_form_only_adds_and_blocks_an_existing_name(self):
        self.assertIn('el("h3", {}, "新增帳號")', ADMIN)
        self.assertIn("已經存在，沒有新增", ADMIN)
        self.assertNotIn("userForm.username.value = u.username", ADMIN)

    def test_hints_sit_under_the_control_and_are_linked(self):
        self.assertIn('"aria-describedby"', ADMIN)
        self.assertIn('class: "field-hint"', ADMIN)
        self.assertNotIn('"密碼（新帳號必填', ADMIN)

    def test_forms_are_one_column_with_button_height_controls(self):
        self.assertIn("flex-direction: column", CSS[CSS.index(".admin form.admin-form"):][:200])
        self.assertIn("min-height: var(--btn-h)", CSS[CSS.index(".admin .field input"):][:200])

    def test_client_column_has_aliases_and_access_button_is_quiet(self):
        self.assertIn("aliasOf", ADMIN)
        self.assertIn('class: "quiet", onclick: () => askAccess(c)', ADMIN)
        self.assertIn("window.confirm" if False else "if (!confirm(text))", ADMIN)


if __name__ == "__main__":
    unittest.main()

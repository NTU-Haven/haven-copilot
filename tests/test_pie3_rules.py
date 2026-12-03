"""The rule engine's PIE3 draft (demo mode and the no-model fallback) fills I and E, not only P.

A therapist reply that is only a question is still the I (「心理師詢問：…」), the client's answer is
the E unless it opens another issue, and homework or 「下週…見」 lines go to 其他約定."""

import unittest

from helpers import ServerCase  # noqa: F401  (also sets HAVEN_LLM=demo)

from haven import templates
from haven.agents.writer import _rule_based
from haven.transcript import load_transcript


class RuleEngineIssuesTest(unittest.TestCase):
    def setUp(self):
        self.issues = [i for i in _rule_based(load_transcript("C001-S03"), "PIE3")["ISSUES"]]

    def topical(self):
        return [i for i in self.issues if i.label != templates.OTHER_AGREEMENTS]

    def test_every_issue_has_p_and_i(self):
        self.assertTrue(self.topical())
        for issue in self.topical():
            self.assertTrue(issue.cells["P"], issue.label)
            self.assertTrue(issue.cells["I"], issue.label)

    def test_a_question_reply_is_written_as_asked(self):
        texts = [s.text for i in self.topical() for s in i.cells["I"]]
        self.assertTrue(any(t.startswith("心理師詢問：") for t in texts), texts)

    def test_some_issues_have_a_client_response(self):
        self.assertTrue(any(i.cells["E"] for i in self.topical()))

    def test_a_line_is_never_both_e_and_another_issues_p(self):
        p_ids = {e for i in self.topical() for s in i.cells["P"] for e in s.evidence}
        e_ids = {e for i in self.topical() for s in i.cells["E"] for e in s.evidence}
        self.assertFalse(p_ids & e_ids)

    def test_homework_and_next_session_go_to_other_agreements(self):
        last = self.issues[-1]
        self.assertEqual(last.label, templates.OTHER_AGREEMENTS)
        cited = {e for s in last.cells["I"] for e in s.evidence}
        self.assertIn(18, cited)  # 這週的作業是…
        self.assertIn(20, cited)  # 那我們下週同一個時間見


if __name__ == "__main__":
    unittest.main()

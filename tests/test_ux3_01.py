"""UX round 3, ticket 01: with the PIE3 default the reset plants its demo sentence inside an issue
(ISSUES, with a legal `issue` and `pie`), never in a made-up INTERACTION section."""

import unittest

from helpers import ServerCase
from test_demo_seed import _ResetCase

from haven import config, store, templates
from haven.signing import note_from_payload, check_issue_structure

EXAMPLE_TEXT = "安排下週五提前會談。"


class DemoSentenceInIssueTest(_ResetCase, unittest.TestCase):
    reset_args = ("--no-seed",)

    def test_reset_succeeds(self):
        self.assertEqual(self.first.returncode, 0, self.first.stderr)

    def test_every_section_belongs_to_the_template_and_the_sentence_sits_in_an_issue(self):
        _, r = self.call("/api/sessions/C001-S04/open", {})
        note = r["note"]
        self.assertEqual(note["template"], "PIE3")
        self.assertNotIn("INTERACTION", note["sections"])
        self.assertLessEqual(set(note["sections"]), set(templates.get("PIE3").keys))
        sentences = [s for s in note["sections"]["ISSUES"] if s["text"] == EXAMPLE_TEXT]
        self.assertEqual(len(sentences), 1)
        s = sentences[0]
        self.assertIn(s["pie"], ("P", "I", "E"))
        self.assertTrue(0 <= s["issue"] < len(note["issues"]))
        if note["issues"][s["issue"]]["label"] == templates.OTHER_AGREEMENTS:
            self.assertEqual(s["pie"], "I")
        self.assertEqual([x["text"] for x in note["sections"]["ISSUES"] if x["status"] == "unsupported"], [EXAMPLE_TEXT])
        self.assertTrue(any("示範用" in w for w in r["warnings"]))

    def test_the_issue_structure_passes_the_signing_rules(self):
        _, r = self.call("/api/sessions/C001-S04/open", {})
        note, _ = note_from_payload("C001-S04", r["note"], "PIE3", r["engine"], [])
        check_issue_structure(note)  # raises BadNote when an issue has no P


if __name__ == "__main__":
    unittest.main()

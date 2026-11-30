"""Design A ticket 07: each verdict says how it was reached (DESIGN.md §6.2).

A rule verdict names the case (a time word, a number, a pronoun, a negation, a citation that
cannot hold) and the words that do not agree, so the margin note can say 「時間對不上」 and mark
the words in the quote; a similarity verdict says only that the wording is far from the cited
lines. Simulated sessions only."""

import unittest

from helpers import ServerCase

from haven.agents.verifier import VERIFIER_VERSION, Verifier, rule_check
from haven.models import Note, NoteSentence
from haven.transcript import load_transcript


def checked(text, evidence, session="C001-S04"):
    note = Note("SOAP", {"S": [NoteSentence(text, evidence)]}, "test")
    Verifier().run(note, load_transcript(session))
    return note.sections["S"][0]


class CheckKindTest(unittest.TestCase):

    def test_number(self):
        s = checked("個案表示這兩週瘦了五公斤。", [6])
        self.assertEqual((s.status, s.check, s.rule), ("unsupported", "rule", "number"))
        self.assertEqual(s.mismatch["sentence"], ["五"])
        self.assertIn("三", s.mismatch["source"])

    def test_time_word(self):
        s = checked("安排下週五提前會談。", [19])
        self.assertEqual((s.check, s.rule), ("rule", "time"))
        self.assertEqual(s.mismatch["sentence"], ["下週"])
        self.assertIn("這週", s.mismatch["source"])

    def test_negation(self):
        s = checked("個案表示沒有想過結束自己的生命。", [12])
        self.assertEqual((s.check, s.rule), ("rule", "negation"))
        self.assertTrue(s.mismatch["sentence"])

    def test_similarity(self):
        s = checked("個案表示週末和朋友去爬山很開心。", [2])
        self.assertIn(s.status, ("weak", "unsupported"))
        self.assertEqual((s.check, s.rule), ("similarity", "low_overlap"))

    def test_citation_rules(self):
        self.assertEqual(checked("個案表示睡不好。", []).rule, "no_citation")
        self.assertEqual(checked("個案表示睡不好。", [999]).rule, "bad_citation")

    def test_passed_sentence_has_no_kind(self):
        s = checked("個案表示這兩週瘦了三公斤。", [6])
        self.assertEqual((s.status, s.check, s.rule, s.mismatch), ("supported", "", "", {}))

    def test_rule_check_agrees_with_rule_violation(self):
        from haven.agents.verifier import rule_violation
        for sentence, source in (("個案瘦了五公斤。", "這兩週瘦了三公斤"), ("妹妹是她的支持。", "我妹妹吧"), ("個案瘦了三公斤。", "這兩週瘦了三公斤")):
            self.assertEqual(rule_check(sentence, source)[1], rule_violation(sentence, source))

    def test_version_was_bumped(self):
        self.assertEqual(VERIFIER_VERSION, "2026.11-9")


class CheckKindServerTest(ServerCase, unittest.TestCase):
    def test_kind_reaches_the_page_and_survives_the_verdict_cache(self):
        sid = "C001-S04"
        _, view = self.call(f"/api/sessions/{sid}/open", {})
        sections = {k: [{"text": s["text"], "evidence": s["evidence"], "source": s["source"]} for s in v]
                    for k, v in view["note"]["sections"].items()}
        first = next(iter(sections))
        sections[first].append({"text": "安排下週五提前會談。", "evidence": [19], "source": "transcript"})
        for _ in range(2):  # the second time the verdict comes from the cache
            status, r = self.call(f"/api/sessions/{sid}/verify", {"template": view["note"]["template"], "sections": sections,
                                                                  "base_revision": view["revision"]})
            self.assertEqual(status, 200, r)
            view["revision"] = r["revision"]
            s = next(x for x in r["note"]["sections"][first] if x["text"] == "安排下週五提前會談。")
            self.assertEqual((s["check"], s["rule"], s["mismatch"]["sentence"]), ("rule", "time", ["下週"]))


if __name__ == "__main__":
    unittest.main()

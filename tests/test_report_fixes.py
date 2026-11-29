"""Findings N1, N3, N4 and N8 of the 2026-11-12 project report.

N1: a verdict the rules reached with no model running was reused after a model
was turned on, so the model never got to rule on paraphrases.
N3: the refusal named a button 「確認無誤」 that does not exist.
N4: a one-character topic (貓) found nothing in case memory.
N8: a sentence citing nothing could be signed after one click.
"""

import sqlite3
import unittest

from helpers import ServerCase

from haven import config, server
from haven.agents.memory import CaseMemory, topic
from haven.agents.verifier import Verifier
from haven.orchestrator import get_client

PARAPHRASE = {"text": "個案在分組報告上台發表，起初緊張，後來較為平順。", "evidence": [2]}


class SaysYes:
    label = "fake:yes"
    url = "http://127.0.0.1:1"

    @staticmethod
    def generate_json(system, prompt, max_tokens=None):
        if "\"sentence\"" in prompt:
            return {"results": [{"id": i, "supported": True} for i in range(40)]}
        return None


class VerdictCacheTest(ServerCase, unittest.TestCase):
    """N1"""

    def test_rules_only_verdict_is_rechecked_once_a_model_is_on(self):
        _, note = self.draft("C002-S05")
        note["sections"]["S"].append(dict(PARAPHRASE))
        _, v = self.call("/api/sessions/C002-S05/verify", note)
        self.assertNotEqual(v["note"]["sections"]["S"][-1]["status"], "supported")  # rules alone cannot settle it
        saved = server.ORCH.verifier
        server.ORCH.verifier = Verifier(SaysYes())
        try:
            _, v = self.call("/api/sessions/C002-S05/verify", note)
        finally:
            server.ORCH.verifier = saved
        self.assertEqual(v["note"]["sections"]["S"][-1]["status"], "supported")
        # The model's verdict is the one remembered, so signing (rules only) accepts it.
        self.assertEqual(self.call("/api/sessions/C002-S05/sign", {"signed_by": "王", "note": note})[0], 200)


class UncitedSentenceTest(ServerCase, unittest.TestCase):
    """N8 and N3"""

    def note_with(self, sid, extra):
        _, note = self.draft(sid)
        note["sections"]["S"].append(extra)
        return note

    def test_an_unkept_sentence_citing_nothing_blocks(self):
        note = self.note_with("C002-S05", {"text": "個案表示與母親關係良好，最近常一起出遊。", "evidence": []})
        status, body = self.call("/api/sessions/C002-S05/sign", {"signed_by": "王", "note": note})
        self.assertEqual(status, 409)
        self.assertIn("保留此句", body["message_zh"])
        self.assertNotIn("確認無誤", body["message_zh"])
        self.assertNotIn("依據", body["message_zh"])
        self.assertIn("個案表示與母親關係良好，最近常一起出遊。", body["blocking"])

    def test_one_click_keeps_a_sentence_citing_nothing(self):
        """Developer feedback 2026-11-29: the written basis is optional."""
        note = self.note_with("C002-S05", {"text": "個案表示與母親關係良好，最近常一起出遊。", "evidence": [], "confirmed_by_therapist": True})
        status, body = self.call("/api/sessions/C002-S05/sign", {"signed_by": "王", "note": note})
        self.assertEqual(status, 200, body)
        with sqlite3.connect(config.DB_FILE) as c:
            rows = c.execute("SELECT detail FROM audit_log WHERE action = 'uncited_sentence_kept'").fetchall()
        self.assertTrue(any("（未寫依據）" in r[0] for r in rows))



class UncitedWithBasisTest(UncitedSentenceTest):
    """N8: the written basis lets the sentence through and is kept."""

    test_an_unkept_sentence_citing_nothing_blocks = None
    test_one_click_keeps_a_sentence_citing_nothing = None
    test_basis_is_not_needed_for_a_cited_weak_sentence = None

    def test_kept_with_a_written_basis_signs_and_the_basis_is_recorded(self):
        basis = "會談後個案母親來電告知"
        note = self.note_with("C002-S05", {"text": "個案表示與母親關係良好，最近常一起出遊。", "evidence": [],
                               "confirmed_by_therapist": True, "keep_reason": basis})
        self.assertEqual(self.call("/api/sessions/C002-S05/sign", {"signed_by": "王", "note": note})[0], 200)
        _, signed = self.call("/api/sessions/C002-S05")
        kept = [s for s in signed["note"]["sections"]["S"] if not s["evidence"]]
        self.assertEqual(kept[0]["keep_reason"], basis)
        with sqlite3.connect(config.DB_FILE) as c:
            rows = c.execute("SELECT detail FROM audit_log WHERE action = 'uncited_sentence_kept'").fetchall()
        self.assertTrue(any(basis in r[0] for r in rows))



class CitedWeakTest(ServerCase, unittest.TestCase):
    """N8: a cited sentence needs no written basis."""

    def test_basis_is_not_needed_for_a_cited_weak_sentence(self):
        _, note = self.draft("C002-S05")
        note["sections"]["S"].append(dict(PARAPHRASE, confirmed_by_therapist=True, keep_reason="ignored"))
        self.call("/api/sessions/C002-S05/verify", note)
        self.assertEqual(self.call("/api/sessions/C002-S05/sign", {"signed_by": "王", "note": note})[0], 200)
        _, signed = self.call("/api/sessions/C002-S05")
        self.assertEqual(signed["note"]["sections"]["S"][-1]["keep_reason"], "")  # only kept for uncited sentences


class SingleCharacterTopicTest(ServerCase, unittest.TestCase):
    """N4"""

    def test_topic_strips_question_words(self):
        self.assertEqual(topic("哪幾次提到貓？"), "貓")
        self.assertEqual(topic("個案提過哥哥嗎"), "哥哥")

    def test_cat_is_found(self):
        hits = CaseMemory().search(get_client("C001"), "哪幾次提到貓？")
        self.assertTrue(any(h["session_id"] == "C001-S04" and "貓" in h["text"] for h in hits))
        self.assertTrue(all("貓" in h["text"] for h in hits))


class DraftAutosaveTest(ServerCase, unittest.TestCase):
    """N10: closing the page lost every edit. /verify now saves the working draft."""

    def test_edits_confirmations_and_reasons_come_back_and_restore_discards_them(self):
        _, note = self.draft("C001-S04")
        ai_texts = [s["text"] for s in note["sections"]["P"]]
        for s in note["sections"]["P"]:
            if s["text"] == "安排下週五提前會談。" or "提前" in s["text"]:
                s["text"] = "下次會談提前到這週五。"
        note["sections"]["S"].append({"text": "個案今天比平常早到十分鐘。", "evidence": [],
                                      "confirmed_by_therapist": True, "keep_reason": "心理師觀察"})
        _, r = self.call("/api/sessions/C001-S04")
        flag = next(f for f in r["risk"]["flags"] if f["level"] in ("high", "critical"))
        note["risk_dismissals"] = [{"segment_id": flag["segment_id"], "reason": "已口頭處理，另案記錄"},
                                   {"segment_id": 9999, "reason": "不存在的段落"}]
        status, v = self.call("/api/sessions/C001-S04/verify", note)
        self.assertEqual(status, 200)
        self.assertTrue(v["draft_saved_at"])
        # Reopening (a new page) shows the saved working draft.
        _, again = self.call("/api/sessions/C001-S04/open", {})
        texts = [s["text"] for k in again["note"]["sections"] for s in again["note"]["sections"][k]]
        self.assertIn("下次會談提前到這週五。", texts)
        kept = next(s for s in again["note"]["sections"]["S"] if s["text"] == "個案今天比平常早到十分鐘。")
        self.assertTrue(kept["confirmed_by_therapist"])
        self.assertEqual(kept["keep_reason"], "心理師觀察")
        self.assertEqual(again["draft_dismissals"], [{"segment_id": flag["segment_id"], "reason": "已口頭處理，另案記錄"}])
        # Restore goes back to the AI's note.
        _, back = self.call("/api/sessions/C001-S04/restore", {})
        self.assertEqual([s["text"] for s in back["note"]["sections"]["P"]], ai_texts)
        self.assertNotIn("draft_saved_at", back)
        self.assertNotIn("ai_note", back)

    def test_restore_after_signing_is_refused(self):
        _, note = self.draft("C002-S05")
        self.call("/api/sessions/C002-S05/verify", note)
        self.assertEqual(self.call("/api/sessions/C002-S05/sign", {"signed_by": "王", "note": note})[0], 200)
        self.assertEqual(self.call("/api/sessions/C002-S05/restore", {})[0], 409)


class SpeakerConfirmTest(ServerCase, unittest.TestCase):
    """Speaker correction: guessed labels on an uploaded recording become confirmed,
    and the risk checks that count only known therapist lines start counting them."""

    LINES = [("client", "最近活著好累，常常想消失。"), ("therapist", "你有想過要結束自己的生命嗎？"),
             ("client", "有想過，但沒有計畫。"), ("therapist", "我們一起擬一份安全計畫，我也給你自殺防治專線。")]

    def test_confirmed_therapist_lines_count_for_screening_and_safety(self):
        self.data.add_session("C001-S10", self.LINES, session_no=10, source="model")
        _, before = self.call("/api/sessions/C001-S10/open", {})
        self.assertEqual(before["risk"]["screening_asked"], [])  # guessed speakers are not counted
        self.assertFalse(before["risk"]["speakers_confirmed"])
        status, after = self.call("/api/sessions/C001-S10/speakers",
                                  {"speakers": {"1": "client", "2": "therapist", "3": "client", "4": "therapist"}, "base_revision": before["revision"]})
        self.assertEqual(status, 200)
        self.assertIn(2, after["risk"]["screening_asked"])
        self.assertIn(4, after["risk"]["safety_actions"])
        self.assertTrue(all(s["speaker_source"] == "confirmed" for s in after["transcript"]))
        with sqlite3.connect(config.DB_FILE) as c:
            self.assertTrue(c.execute("SELECT 1 FROM audit_log WHERE action = 'speakers_confirmed'").fetchone())

    def test_bad_requests(self):
        self.data.add_session("C001-S11", self.LINES, session_no=11, source="model")
        base = self.call("/api/sessions/C001-S11/open", {})[1]["revision"]
        self.assertEqual(self.call("/api/sessions/C001-S11/speakers", {"speakers": {"99": "client"}, "base_revision": base})[0], 400)
        self.assertEqual(self.call("/api/sessions/C001-S11/speakers", {"speakers": {"1": "boss"}, "base_revision": base})[0], 400)
        self.assertEqual(self.call("/api/sessions/C001-S11/speakers", {"speakers": {}, "base_revision": base})[0], 400)
        self.assertEqual(self.call("/api/sessions/C001-S11/speakers", {"speakers": {"1": "client"}})[0], 400)  # no base_revision

    def test_prepared_transcript_is_refused(self):
        base = self.draft("C002-S05")[0]["revision"]
        self.assertEqual(self.call("/api/sessions/C002-S05/speakers", {"speakers": {"1": "client"}, "base_revision": base})[0], 409)


class ClientPronounTest(unittest.TestCase):
    """Batch 9: 「個案表示當他…」 over the client's own 「我…」 was blocked 20 times in one
    50-minute note. The pronoun can only mean the client there; elsewhere it still blocks."""

    def test_he_meaning_the_client_passes_over_the_clients_own_words(self):
        from haven.agents.verifier import rule_violation
        s = "個案表示當他嘗試與內在聲音對話時，那個聲音會慢慢變小。"
        src = "而且我發現，當我這樣做的時候，那個聲音反而會慢慢變小，不像以前那樣強烈。"
        self.assertEqual(rule_violation(s, src, client_only=True), "")
        self.assertIn("代名詞", rule_violation(s, src))  # guessed speakers or a therapist line: still held

    def test_still_blocked_where_the_pronoun_may_mean_someone_else(self):
        from haven.agents.verifier import rule_violation
        # Risk: 她 may be the mother.
        self.assertIn("代名詞", rule_violation("個案表示她不想活了。", "我媽說不想活了", client_only=True))
        # The source names someone with 她.
        self.assertIn("代名詞", rule_violation("個案表示他不想讓妹妹難過。", "我不想讓她難過", client_only=True))
        # The sentence is not about the client.
        self.assertIn("代名詞", rule_violation("妹妹是她的支持。", "我妹妹吧", client_only=True))
        # No 我 in the source: nothing ties the pronoun to the client.
        self.assertIn("代名詞", rule_violation("個案表示他最近常加班。", "最近常加班", client_only=True))

    def test_verifier_uses_it_only_for_confirmed_client_lines(self):
        from haven.models import Note, NoteSentence, Segment, Transcript
        line = "我發現，當我這樣做的時候，那個聲音反而會慢慢變小。"
        s = "個案表示當他這樣做的時候，那個聲音會慢慢變小。"

        def status(speaker, source):
            t = Transcript("X-S01", "X", 1, "2026-11-14", [Segment(1, 0.0, 5.0, speaker, line, speaker_source=source)])
            note = Note("SOAP", {"S": [NoteSentence(s, [1])]}, "test")
            Verifier().run(note, t)
            return note.sections["S"][0]

        self.assertEqual(status("client", "confirmed").status, "supported")
        self.assertIn("代名詞", status("client", "model").reason)
        self.assertEqual(status("therapist", "confirmed").status, "unsupported")  # caught one rule earlier

# These tests cover the clinical aids (risk, R quotes, score lines, outcome, Case Memory),
# which are off by default; they run with HAVEN_CLINICAL_AIDS on, as before the flag existed.
from helpers import clinical_aids_on as setUpModule, clinical_aids_restore as tearDownModule  # noqa: E402,F401


if __name__ == "__main__":
    unittest.main()

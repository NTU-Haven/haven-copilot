"""UX round 1, ticket 02: keep, in one step, the sentences whose only problem is a
model-guessed speaker. Unsupported sentences and sentences flagged for anything else are
never kept this way. All data is simulated."""

import json
import sqlite3
import unittest

from helpers import H, ServerCase
from test_accounts import AccountCase
from test_regenerate import LINES, plain

from haven import accounts, config, store
from haven.agents.verifier import SPEAKER_GUESSED

ENDPOINT = "/api/sessions/{}/keep-speaker-guessed"


def sentence(text, status, reason="", evidence=(1,), **extra):
    return dict({"text": text, "evidence": list(evidence), "status": status, "reason": reason, "source": "ai",
                 "support": 0.5, "must_confirm": False}, **extra)


GUESSED_1 = sentence("個案表示最近睡不好。", "weak", SPEAKER_GUESSED, (1,))
GUESSED_2 = sentence("個案提到一直想工作的事。", "weak", SPEAKER_GUESSED, (3,))
UNSUPPORTED = sentence("個案表示與母親關係良好。", "unsupported", "找不到對應的逐字稿段落", (2,))
OTHER_WEAK = sentence("個案說下次再談。", "weak", "本機模型判斷引用段落不足以支持此句", (4,))
NO_CITATION = sentence("沒有引用的句子。", "weak", SPEAKER_GUESSED, ())
ALREADY = sentence("已經保留的句子。", "weak", SPEAKER_GUESSED, (1,), confirmed_by_therapist=True)
SUPPORTED = sentence("心理師詢問睡不好時在想什麼。", "supported", "", (2,))


class BulkKeepTest(ServerCase, unittest.TestCase):

    def prepare(self, sid, sections, session_no):
        """A draft whose sentences carry the given verifier results (stored as the server keeps them)."""
        self.data.add_session(sid, LINES, session_no=session_no, source="model")
        status, view = self.call(f"/api/sessions/{sid}/open", {})
        self.assertEqual(status, 200, view)
        result = store.get_result(sid)
        result["note"]["sections"] = json.loads(json.dumps(sections, ensure_ascii=False))
        store.save_result(sid, result)
        return result.get("revision", 0)

    def keep(self, sid, base):
        return self.call(ENDPOINT.format(sid), {"base_revision": base})

    def statuses(self, sid):
        return [(s["text"], bool(s.get("confirmed_by_therapist")))
                for items in store.get_result(sid)["note"]["sections"].values() for s in items]

    def test_only_speaker_guessed_sentences_are_kept(self):
        sid = "C001-S41"
        base = self.prepare(sid, {"S": [GUESSED_1, UNSUPPORTED, SUPPORTED], "O": [GUESSED_2, OTHER_WEAK, NO_CITATION, ALREADY]}, 41)
        status, r = self.keep(sid, base)
        self.assertEqual(status, 200, r)
        self.assertEqual(r["kept"], 2)
        self.assertEqual(r["revision"], base + 1)
        kept = dict(self.statuses(sid))
        self.assertTrue(kept[GUESSED_1["text"]])
        self.assertTrue(kept[GUESSED_2["text"]])
        for untouched in (UNSUPPORTED, OTHER_WEAK, NO_CITATION, SUPPORTED):
            self.assertFalse(kept[untouched["text"]], untouched["text"])
        stored = {s["text"]: s for items in store.get_result(sid)["note"]["sections"].values() for s in items}
        self.assertEqual(stored[UNSUPPORTED["text"]]["status"], "unsupported")  # statuses are not rewritten

    def test_nothing_eligible_is_200_with_zero(self):
        sid = "C001-S42"
        base = self.prepare(sid, {"S": [UNSUPPORTED, OTHER_WEAK, SUPPORTED]}, 42)
        status, r = self.keep(sid, base)
        self.assertEqual((status, r["kept"]), (200, 0), r)
        self.assertEqual(store.get_result(sid).get("revision", 0), base)  # nothing saved

    def test_stale_revision_conflicts_and_changes_nothing(self):
        sid = "C001-S43"
        base = self.prepare(sid, {"S": [GUESSED_1]}, 43)
        status, r = self.keep(sid, base + 5)
        self.assertEqual(status, 409, r)
        self.assertTrue(r["conflict"])
        self.assertEqual(self.statuses(sid), [(GUESSED_1["text"], False)])
        self.assertEqual(self.call(ENDPOINT.format(sid), {})[0], 400)  # base_revision is required

    def test_audit_has_one_row_with_the_count_and_no_text(self):
        sid = "C001-S44"
        base = self.prepare(sid, {"S": [GUESSED_1, GUESSED_2]}, 44)
        self.assertEqual(self.keep(sid, base)[0], 200)
        with sqlite3.connect(config.DB_FILE) as c:
            rows = [r[0] for r in c.execute("SELECT detail FROM audit_log WHERE action = 'bulk_keep_speaker_guessed'")
                    if r[0].startswith(sid)]
        self.assertEqual(rows, [f"{sid} 2 sentence(s)"])
        for text in (GUESSED_1["text"], GUESSED_2["text"]):
            self.assertNotIn(text, rows[0])

    def test_signed_session_is_refused(self):
        sid = "C001-S45"
        self.data.add_session(sid, LINES, session_no=45)
        _, view = self.call(f"/api/sessions/{sid}/open", {})
        status, sig = self.call(f"/api/sessions/{sid}/sign", {"note": plain(view), "signed_by": "王心理師"})
        self.assertEqual(status, 200, sig)
        status, r = self.keep(sid, store.get_result(sid).get("revision", 0))
        self.assertEqual(status, 409, r)

    def test_signing_still_checks_every_sentence(self):
        """Bulk keep marks the stored draft; signing re-checks what the page sends, so an
        unsupported sentence still blocks it."""
        sid = "C001-S46"
        base = self.prepare(sid, {"S": [GUESSED_1, UNSUPPORTED]}, 46)
        self.assertEqual(self.keep(sid, base)[0], 200)
        sections = {k: [{"text": s["text"], "evidence": s["evidence"], "source": s["source"],
                         "confirmed_by_therapist": bool(s.get("confirmed_by_therapist"))} for s in v]
                    for k, v in store.get_result(sid)["note"]["sections"].items()}
        status, r = self.call(f"/api/sessions/{sid}/sign", {"note": {"template": store.get_result(sid)["note"]["template"], "sections": sections},
                                                            "signed_by": "王心理師"})
        self.assertEqual(status, 409, r)
        self.assertIsNone(store.get_signature(sid))

    def test_needs_the_x_haven_header(self):
        sid = "C001-S47"
        base = self.prepare(sid, {"S": [GUESSED_1]}, 47)
        headers = {k: v for k, v in H.items() if k != "X-Haven"}
        status, _ = self.call(ENDPOINT.format(sid), {"base_revision": base}, headers=headers)
        self.assertIn(status, (400, 403))
        self.assertEqual(self.statuses(sid), [(GUESSED_1["text"], False)])


class BulkKeepAccessTest(AccountCase, unittest.TestCase):
    """C001 is wang's: lin gets 404, exactly as for a session that does not exist."""

    def test_other_therapist_gets_404_and_changes_nothing(self):
        sid = "C001-S48"
        self.data.add_session(sid, LINES, session_no=48, source="model")
        wang, lin = self.login("wang"), self.login("lin")
        status, view, _ = self.req(f"/api/sessions/{sid}/open", {}, cookie=wang)
        self.assertEqual(status, 200, view)
        result = store.get_result(sid)
        result["note"]["sections"] = {"S": [dict(GUESSED_1)]}
        store.save_result(sid, result)
        status, body, _ = self.req(ENDPOINT.format(sid), {"base_revision": result.get("revision", 0)}, cookie=lin)
        self.assertEqual(status, 404, body)
        self.assertFalse(store.get_result(sid)["note"]["sections"]["S"][0].get("confirmed_by_therapist"))
        status, body, _ = self.req(ENDPOINT.format(sid), {"base_revision": result.get("revision", 0)}, cookie=wang)
        self.assertEqual((status, body["kept"]), (200, 1), body)


if __name__ == "__main__":
    unittest.main()

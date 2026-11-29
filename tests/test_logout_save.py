"""Ticket 09: signing out saves the edited draft without model verification; the
next open verifies it (spec "登出")."""

import copy
import unittest
from unittest import mock

from helpers import ServerCase
from test_accounts import AccountCase
from test_transcript_edit import LINES

from haven import draft_save, store
from haven.agents.verifier import VERIFIER_VERSION, Verifier


def edited(view, text):
    note = copy.deepcopy(view["note"])
    key = next(k for k, items in note["sections"].items() if items and items[0].get("evidence"))
    note["sections"][key][0]["text"] = text
    return {"sections": note["sections"], "template": note["template"]}, key


class LogoutSaveTest(ServerCase, unittest.TestCase):

    def open(self, sid):
        self.data.add_session(sid, LINES, session_no=40)
        status, view = self.call(f"/api/sessions/{sid}/open", {})
        self.assertEqual(status, 200, view)
        return view

    def test_save_only_does_not_run_the_verifier_and_open_does(self):
        sid = "C001-S40"
        view = self.open(sid)
        payload, key = edited(view, "個案說最近每天只睡三個小時。")
        real = Verifier.run
        with mock.patch.object(Verifier, "run", autospec=True, side_effect=real) as run:
            status, saved = self.call(f"/api/sessions/{sid}/verify", dict(payload, verify=False, base_revision=view["revision"]))
            self.assertEqual(status, 200, saved)
            self.assertEqual(run.call_count, 0)
            self.assertTrue(saved["saved_only"])
            self.assertEqual(saved["revision"], view["revision"] + 1)
            stored = store.get_result(sid)
            self.assertEqual(stored["verification"]["verifier_version"], draft_save.UNVERIFIED)
            self.assertEqual(stored["note"]["sections"][key][0]["text"], "個案說最近每天只睡三個小時。")
            self.assertIn(stored["note"]["sections"][key][0]["origin"], ("ai_edited", "human"))
            # The next open verifies it once.
            status, again = self.call(f"/api/sessions/{sid}/open", {})
            self.assertEqual(status, 200, again)
            self.assertEqual(run.call_count, 1)
        self.assertEqual(store.get_result(sid)["verification"]["verifier_version"], VERIFIER_VERSION)
        self.assertEqual(again["note"]["sections"][key][0]["text"], "個案說最近每天只睡三個小時。")
        # Same verdicts as verifying the same text directly.
        status, direct = self.call(f"/api/sessions/{sid}/verify", dict(payload, base_revision=again["revision"]))
        self.assertEqual(status, 200, direct)
        self.assertEqual(direct["verification"]["supported"], again["verification"]["supported"])
        self.assertEqual([(s["text"], s["status"]) for v in direct["note"]["sections"].values() for s in v],
                         [(s["text"], s["status"]) for v in again["note"]["sections"].values() for s in v])

    def test_stale_base_revision_is_a_conflict_and_saves_nothing(self):
        sid = "C001-S41"
        view = self.open(sid)
        payload, key = edited(view, "別的內容。")
        status, answer = self.call(f"/api/sessions/{sid}/verify", dict(payload, verify=False, base_revision=view["revision"] + 5))
        self.assertEqual(status, 409, answer)
        self.assertTrue(answer.get("conflict"))
        self.assertNotEqual(store.get_result(sid)["note"]["sections"][key][0]["text"], "別的內容。")

    def test_no_header_is_refused(self):
        sid = "C001-S42"
        view = self.open(sid)
        payload, _ = edited(view, "x。")
        status, _ = self.call(f"/api/sessions/{sid}/verify", dict(payload, verify=False), headers={})
        self.assertIn(status, (400, 403))


class LogoutSaveAccountTest(AccountCase, unittest.TestCase):

    def test_continuation_after_sign_out_and_a_stranger_gets_404(self):  # AC-13
        self.data.add_session("C001-S43", LINES, session_no=43)
        cookie = self.login("wang")
        status, view, _ = self.req("/api/sessions/C001-S43/open", {}, cookie=cookie)
        payload, key = edited(view, "個案提到最近睡得很少。")
        status, saved, _ = self.req("/api/sessions/C001-S43/verify", dict(payload, verify=False, base_revision=view["revision"]), cookie=cookie)
        self.assertEqual(status, 200, saved)
        self.req("/api/logout", {}, cookie=cookie)
        lin = self.login("lin")
        self.assertEqual(self.req("/api/sessions/C001-S43/verify", dict(payload, verify=False), cookie=lin)[0], 404)
        cookie = self.login("wang")
        status, again, _ = self.req("/api/sessions/C001-S43/open", {}, cookie=cookie)
        self.assertEqual(status, 200, again)
        self.assertEqual(again["note"]["sections"][key][0]["text"], "個案提到最近睡得很少。")
        self.assertEqual(again["revision"], saved["revision"])
        self.assertEqual(store.get_result("C001-S43")["verification"]["verifier_version"], VERIFIER_VERSION)


if __name__ == "__main__":
    unittest.main()

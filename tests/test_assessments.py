"""Ticket 05: BSRS-5 entered on the session page and kept in the assessments table.
All data is simulated."""

import importlib.util
import json
import os
import sqlite3
import unittest
from unittest import mock

from helpers import ServerCase
from test_accounts import AccountCase
from test_export import raw
from test_regenerate import LINES, plain

from haven import accesslog, config, crypto, store

OK = {"items": [1, 2, 3, 0, 4], "suicide_item": 1}
PATH = "/api/sessions/C001-S04/assessments"


def rows(sql, *args):
    with sqlite3.connect(config.DB_FILE) as c:
        return c.execute(sql, args).fetchall()


class EntryTest(ServerCase, unittest.TestCase):

    def save(self, data=OK, sid="C001-S04", **extra):
        if not (config.SESSIONS_DIR / f"{sid}.json").exists():
            self.data.add_session(sid, LINES, session_no=int(sid[-2:]))
        return self.call(f"/api/sessions/{sid}/assessments", {"instrument": "BSRS5", "data": data, **extra})

    def test_instruments_come_from_the_server(self):
        status, out = self.call("/api/assessments/instruments")
        self.assertEqual(status, 200)
        d = out["BSRS5"]
        self.assertEqual(len(d["items"]), 6)
        self.assertEqual([i["scored"] for i in d["items"]], [True] * 5 + [False])
        self.assertEqual(len(d["levels"]), 5)

    def test_save_then_reload_keeps_the_scores_and_the_server_adds_them_up(self):
        status, out = self.save(dict(OK, total=999))
        self.assertEqual(status, 200, out)
        a = out["assessment"]
        self.assertEqual((a["revision"], a["data"]["total"], a["data"]["suicide_item"]), (1, 10, 1))  # 1+2+3+0+4; item 6 apart
        self.assertEqual(a["band"], "中度")
        status, got = self.call(PATH)
        self.assertEqual(got["BSRS5"]["data"], {"items": [1, 2, 3, 0, 4], "suicide_item": 1, "total": 10})

    def test_nothing_entered_is_null_and_the_note_does_not_need_it(self):
        self.data.add_session("C001-S60", LINES, session_no=60)
        self.assertEqual(self.call("/api/sessions/C001-S60/assessments"), (200, {"BSRS5": None, "CLINICIAN6": None}))
        status, view = self.call("/api/sessions/C001-S60/open", {})
        status, sig = self.call("/api/sessions/C001-S60/sign", {"signed_by": "王心理師", "note": plain(view), "base_revision": view["revision"]})
        self.assertEqual(status, 200, sig)

    def test_missing_or_out_of_range_items_are_400_and_name_the_item(self):
        cases = [({"items": [1, 2, 3, 0], "suicide_item": 1}, "第 5 題"),
                 ({"items": [1, 2, 3, 0, 4]}, "第 6 題"),
                 ({"items": [1, None, 3, 0, 4], "suicide_item": 0}, "第 2 題"),
                 ({"items": [1, 2, 5, 0, 4], "suicide_item": 0}, "第 3 題"),
                 ({"items": [1, 2, 3, -1, 4], "suicide_item": 0}, "第 4 題"),
                 ({"items": [1, 2, 3, 0, 4], "suicide_item": 9}, "第 6 題"),
                 ({"items": [1, 2, 3, 0, 1.5], "suicide_item": 0}, "第 5 題"),
                 ({"items": [True, 2, 3, 0, 1], "suicide_item": 0}, "第 1 題"),
                 ({"items": "12340", "suicide_item": 0}, "格式")]
        for data, where in cases:
            status, out = self.save(data)
            self.assertEqual(status, 400, data)
            self.assertIn(where, out["message_zh"], data)
        self.assertEqual(self.call(PATH, {"instrument": "X", "data": OK})[0], 400)
        self.assertEqual(rows("SELECT COUNT(*) FROM assessments WHERE session_id = 'C001-S04'")[0][0], 0)

    def test_every_change_is_a_new_revision_and_old_ones_stay(self):
        sid = "C001-S05"
        self.assertEqual(self.save(OK, sid=sid)[1]["assessment"]["revision"], 1)
        status, out = self.save(dict(OK, suicide_item=3), sid=sid, base_revision=1)
        self.assertEqual((status, out["assessment"]["revision"]), (200, 2))
        found = rows("SELECT revision, superseded FROM assessments WHERE session_id = ? ORDER BY revision", sid)
        self.assertEqual(found, [(1, 1), (2, 0)])
        self.assertEqual(self.call(f"/api/sessions/{sid}/assessments")[1]["BSRS5"]["data"]["suicide_item"], 3)

    def test_stale_base_revision_is_409_and_nothing_is_written(self):
        sid = "C001-S06"
        self.save(OK, sid=sid)
        self.save(OK, sid=sid, base_revision=1)  # now at 2
        status, out = self.save(dict(OK, suicide_item=4), sid=sid, base_revision=1)
        self.assertEqual(status, 409, out)
        self.assertTrue(out["conflict"])
        self.assertEqual(out["revision"], 2)
        self.assertTrue(out["message_zh"])
        self.assertEqual(rows("SELECT COUNT(*) FROM assessments WHERE session_id = ?", sid)[0][0], 2)
        self.assertEqual(self.save(OK, sid="C001-S07", base_revision=3)[0], 409)  # nothing there yet

    def test_still_changeable_after_signing_and_not_in_the_signed_note_or_export(self):
        sid = "C001-S61"
        self.data.add_session(sid, LINES, session_no=61)
        _, view = self.call(f"/api/sessions/{sid}/open", {})
        self.assertEqual(self.save(OK, sid=sid)[0], 200)
        status, sig = self.call(f"/api/sessions/{sid}/sign", {"signed_by": "王心理師", "note": plain(view), "base_revision": view["revision"]})
        self.assertEqual(status, 200, sig)
        status, out = self.save(dict(OK, suicide_item=2), sid=sid, base_revision=1)
        self.assertEqual((status, out["assessment"]["revision"]), (200, 2))
        signed = json.dumps(store.get_signed_note(sid), ensure_ascii=False)
        self.assertNotIn("suicide_item", signed)
        self.assertNotIn("BSRS", signed)
        for fmt in ("md", "txt"):
            text = raw(self.base, f"/api/sessions/{sid}/export?format={fmt}")[1].decode("utf-8")
            self.assertNotIn("BSRS", text)
            self.assertNotIn("簡式健康量表", text)
        _, session_view = self.call(f"/api/sessions/{sid}")
        self.assertNotIn("assessment", json.dumps(session_view).lower())

    def test_unknown_session_is_404(self):
        self.assertEqual(self.call("/api/sessions/C001-S99/assessments", {"instrument": "BSRS5", "data": OK})[0], 404)
        self.assertEqual(self.call("/api/sessions/C001-S99/assessments")[0], 404)

    def test_needs_the_x_haven_header(self):
        for body in (None, {"instrument": "BSRS5", "data": OK}):
            status, _ = self.call("/api/sessions/C001-S08/assessments", body, headers={"Content-Type": "application/json"})
            self.assertEqual(status, 403)
        self.assertEqual(self.call("/api/assessments/instruments", headers={})[0], 403)
        self.assertEqual(rows("SELECT COUNT(*) FROM assessments WHERE session_id = 'C001-S08'")[0][0], 0)

    def test_audit_has_ids_and_item_numbers_never_scores(self):
        sid = "C001-S09"
        self.save({"items": [4, 4, 4, 4, 4], "suicide_item": 3}, sid=sid)
        self.save({"items": [4, 4, 2, 4, 4], "suicide_item": 3}, sid=sid, base_revision=1)
        details = [r["detail"] for r in store.audit_rows("assessment_saved")]
        mine = [d for d in details if sid in d]
        self.assertEqual(len(mine), 2)
        self.assertIn(f"{sid} BSRS5 revision=2 items=3", mine[0])  # newest first; item 3 changed
        for d in mine:
            for word in ("total", "score", "20", "18"):
                self.assertNotIn(word, d)
        self.assertEqual(store.audit_rows("assessment_saved")[0]["detail"].count("4"), 0)
        self.assertTrue(store.verify_audit()["ok"])

    def test_new_routes_are_in_the_access_log_table(self):
        for method, path in (("GET", PATH), ("POST", PATH), ("GET", "/api/assessments/instruments")):
            self.assertNotEqual(accesslog.route_template(method, path), "other", path)


class PageTest(unittest.TestCase):
    """The card is drawn by web/assessments.js: no inline script or style, text only."""

    def test_script_is_loaded_and_follows_the_page_rules(self):
        from pathlib import Path
        web = Path(__file__).resolve().parent.parent / "web"
        self.assertIn('<script src="assessments.js"></script>', (web / "index.html").read_text(encoding="utf-8"))
        js = (web / "assessments.js").read_text(encoding="utf-8")
        for unsafe in ("innerHTML", "insertAdjacentHTML", "document.write", "eval(", ".style.", "style:"):
            self.assertNotIn(unsafe, js)
        self.assertIn("decorateAssessments(r, reopenScales);", (web / "app.js").read_text(encoding="utf-8"))
        self.assertNotIn("總分 =", js)  # the total is the server's


class OwnerTest(AccountCase, unittest.TestCase):

    def test_someone_elses_client_answers_404_for_read_and_write(self):
        wang, lin = self.login("wang"), self.login("lin")
        body = {"instrument": "BSRS5", "data": OK}
        self.assertEqual(self.req("/api/sessions/C001-S04/assessments", body, cookie=wang)[0], 200)
        self.assertEqual(self.req("/api/sessions/C001-S04/assessments", cookie=wang)[0], 200)
        self.assertEqual(self.req("/api/sessions/C001-S04/assessments", body, cookie=lin)[0], 404)
        self.assertEqual(self.req("/api/sessions/C001-S04/assessments", cookie=lin)[0], 404)
        self.assertEqual(self.req("/api/sessions/C001-S04/assessments")[0], 401)
        found = rows("SELECT created_by FROM assessments WHERE session_id = 'C001-S04'")
        self.assertEqual(found, [("wang",)])


HAS_CRYPTO = importlib.util.find_spec("cryptography") is not None


@unittest.skipUnless(HAS_CRYPTO, "cryptography not installed")
class EncryptedTest(ServerCase, unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.env = mock.patch.dict(os.environ, {"HAVEN_ENCRYPT": "1", "HAVEN_PASSPHRASE": "測試密語"})
        cls.env.start()
        super().setUpClass()
        crypto.lock()
        crypto.start()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        crypto.lock()
        cls.env.stop()

    def test_data_is_not_readable_in_the_database_and_still_round_trips(self):
        status, out = self.call(PATH, {"instrument": "BSRS5", "data": OK})
        self.assertEqual(status, 200, out)
        (stored,) = rows("SELECT data FROM assessments WHERE session_id = 'C001-S04'")[0]
        self.assertTrue(crypto.is_sealed(stored))
        self.assertNotIn("suicide_item", stored)
        with sqlite3.connect(config.DB_FILE) as c:
            c.execute("PRAGMA wal_checkpoint(FULL)")
        blob = config.DB_FILE.read_bytes() + b"".join(p.read_bytes() for p in config.DATA_DIR.glob("*.db-wal"))
        self.assertNotIn(b"suicide_item", blob)
        self.assertEqual(self.call(PATH)[1]["BSRS5"]["data"]["total"], 10)


if __name__ == "__main__":
    unittest.main()

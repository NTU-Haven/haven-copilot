"""Ticket 06: the clinician's six-item rating scale (CLINICIAN6). All data is simulated."""

import copy
import importlib.util
import os
import sqlite3
import unittest
from unittest import mock

from helpers import ServerCase
from test_regenerate import LINES

from haven import accesslog, assessments, config, crypto, store

PATH = "/api/sessions/C001-S04/assessments"


def item(score=2, basis="stated", involves=(), other=None):
    out = {"score": score, "basis": basis, "involves": list(involves)}
    if other is not None:
        out["other"] = other
    return out


UNRATED = {"score": None, "basis": None, "involves": []}
OK = {"items": [item(1, "denied", ["suicide"]), item(1, "denied"), item(4, "stated", ["mood", "sleep", "other"], "胃口差"),
                UNRATED, item(3, "inferred", ["family"]), item(4, "inferred")]}


def rows(sql, *args):
    with sqlite3.connect(config.DB_FILE) as c:
        return c.execute(sql, args).fetchall()


class Clinician6Test(ServerCase, unittest.TestCase):

    def save(self, data=OK, sid="C001-S04", **extra):
        if not (config.SESSIONS_DIR / f"{sid}.json").exists():
            self.data.add_session(sid, LINES, session_no=int(sid[-2:]))
        return self.call(f"/api/sessions/{sid}/assessments", {"instrument": "CLINICIAN6", "data": data, **extra})

    def with_item(self, no, value):
        d = copy.deepcopy(OK)
        d["items"][no - 1] = value
        return d

    def test_definitions_come_from_the_server(self):
        status, out = self.call("/api/assessments/instruments")
        self.assertEqual(status, 200)
        d = out["CLINICIAN6"]
        self.assertIn("BSRS5", out)
        self.assertEqual([i["no"] for i in d["items"]], [1, 2, 3, 4, 5, 6])
        for it in d["items"]:
            self.assertEqual([lv["score"] for lv in it["levels"]], [1, 2, 3, 4, 5, 6, 7])
            self.assertTrue(all(lv["text"] for lv in it["levels"]))
        self.assertEqual([o["id"] for o in d["items"][0]["involves"]], ["selfharm", "suicide"])
        self.assertEqual(d["items"][1]["involves"], [])
        self.assertEqual(len(d["items"][2]["involves"]), 5)
        self.assertEqual(len(d["items"][3]["involves"]), 4)
        self.assertEqual(len(d["items"][4]["involves"]), 4)
        self.assertEqual([b["id"] for b in d["bases"]], ["stated", "inferred", "denied"])
        self.assertTrue(d["instructions"])
        self.assertIn("改寫自 CGI-S（原題為精神疾病嚴重程度）", d["items"][5]["note"])
        text = repr(d)
        self.assertIn("妄想", text)
        self.assertNotIn("姄", text)

    def test_save_reload_and_unrated_is_null_not_one(self):
        status, out = self.save()
        self.assertEqual(status, 200, out)
        a = out["assessment"]
        self.assertEqual((a["instrument"], a["revision"]), ("CLINICIAN6", 1))
        got = self.call(PATH)[1]["CLINICIAN6"]["data"]["items"]
        self.assertIsNone(got[3]["score"])
        self.assertEqual(got[0]["score"], 1)
        self.assertEqual(got[2], item(4, "stated", ["mood", "sleep", "other"], "胃口差"))
        self.assertIsNone(self.call(PATH)[1]["BSRS5"])
        self.assertEqual(self.call("/api/sessions/C001-S04/assessments")[1]["CLINICIAN6"]["revision"], 1)

    def test_bad_answers_are_400_and_name_the_item(self):
        cases = [
            (self.with_item(2, item(3, None)), "第 2 題"),                        # score without basis
            (self.with_item(5, item(3, "guess")), "第 5 題"),                     # unknown basis
            (self.with_item(4, {"score": None, "basis": "stated", "involves": []}), "第 4 題"),
            (self.with_item(4, {"score": None, "basis": None, "involves": ["daily"]}), "第 4 題"),
            (self.with_item(4, {"score": None, "basis": None, "involves": [], "other": "x"}), "第 4 題"),
            (self.with_item(1, item(2, "stated", ["mood"])), "第 1 題"),          # not in item 1's list
            (self.with_item(2, item(2, "stated", ["suicide"])), "第 2 題"),
            (self.with_item(5, item(2, "stated", ["family"], "x")), "第 5 題"),   # free text outside item 3
            (self.with_item(3, item(2, "stated", ["mood"], "x")), "第 3 題"),     # text without 其他
            (self.with_item(3, item(2, "stated", ["other"], "字" * 41)), "第 3 題"),
            (self.with_item(6, item(8)), "第 6 題"),
            (self.with_item(6, item(0)), "第 6 題"),
            (self.with_item(1, item(1.5)), "第 1 題"),
            (self.with_item(1, item(True)), "第 1 題"),
            (self.with_item(3, {"basis": "stated"}), "第 3 題"),                  # no answer at all
            ({"items": OK["items"][:5]}, "第 6 題"),                              # one missing
            ({"items": OK["items"] + [UNRATED]}, "6 題"),
            ({"items": "x"}, "格式"),
        ]
        for data, where in cases:
            status, out = self.save(data)
            self.assertEqual(status, 400, data)
            self.assertIn(where, out["message_zh"], data)
        self.assertEqual(rows("SELECT COUNT(*) FROM assessments WHERE session_id = 'C001-S04'")[0][0], 0)

    def test_every_level_and_basis_is_accepted(self):
        for score in range(1, 8):
            for basis in ("stated", "inferred", "denied"):
                status, out = self.save(self.with_item(6, item(score, basis)), sid="C001-S10")
                self.assertEqual(status, 200, out)

    def test_other_text_is_trimmed_and_may_be_left_out(self):
        _, out = self.save(self.with_item(3, item(2, "stated", ["other"], "  頭痛 ")), sid="C001-S11")
        self.assertEqual(out["assessment"]["data"]["items"][2]["other"], "頭痛")
        _, out = self.save(self.with_item(3, item(2, "stated", ["other"])), sid="C001-S12")
        self.assertNotIn("other", out["assessment"]["data"]["items"][2])

    def test_revisions_conflict_and_both_instruments_are_separate(self):
        sid = "C001-S13"
        self.assertEqual(self.save(sid=sid)[1]["assessment"]["revision"], 1)
        bsrs = self.call(f"/api/sessions/{sid}/assessments", {"instrument": "BSRS5", "data": {"items": [1, 1, 1, 1, 1], "suicide_item": 0}})
        self.assertEqual(bsrs[1]["assessment"]["revision"], 1)
        status, out = self.save(self.with_item(1, UNRATED), sid=sid, base_revision=1)
        self.assertEqual((status, out["assessment"]["revision"]), (200, 2))
        status, out = self.save(OK, sid=sid, base_revision=1)
        self.assertEqual(status, 409, out)
        self.assertTrue(out["conflict"])
        self.assertEqual(out["revision"], 2)
        self.assertEqual(rows("SELECT revision, superseded FROM assessments WHERE session_id = ? AND instrument = 'CLINICIAN6' ORDER BY revision", sid),
                         [(1, 1), (2, 0)])
        self.assertEqual(self.call(f"/api/sessions/{sid}/assessments")[1]["CLINICIAN6"]["data"]["items"][0]["score"], None)

    def test_audit_has_item_numbers_only(self):
        sid = "C001-S14"
        first = {"items": [item(7, "stated", ["suicide"]), item(6, "inferred"), item(5, "stated", ["other"], "秘密文字"),
                           item(5, "denied", ["daily"]), item(5, "denied", ["family"]), item(7, "inferred")]}
        self.save(first, sid=sid)
        second = copy.deepcopy(first)
        second["items"][3] = UNRATED
        second["items"][5] = item(5, "inferred")
        self.save(second, sid=sid, base_revision=1)
        mine = [r["detail"] for r in store.audit_rows("assessment_saved") if sid in r["detail"]]
        self.assertEqual(len(mine), 2)
        self.assertIn(f"{sid} CLINICIAN6 revision=2 items=4,6", mine[0])
        self.assertIn(f"{sid} CLINICIAN6 revision=1 items=1,2,3,4,5,6", mine[1])
        for d in mine:
            for word in ("秘密", "stated", "inferred", "denied", "score", "suicide"):
                self.assertNotIn(word, d)
        self.assertTrue(store.verify_audit()["ok"])

    def test_unknown_session_is_404_and_routes_are_logged(self):
        self.assertEqual(self.call("/api/sessions/C001-S99/assessments", {"instrument": "CLINICIAN6", "data": OK})[0], 404)
        self.assertNotEqual(accesslog.route_template("POST", PATH), "other")

    def test_the_page_has_the_tab_and_follows_the_page_rules(self):
        from pathlib import Path
        js = (Path(__file__).resolve().parent.parent / "web" / "assessments.js").read_text(encoding="utf-8")
        for unsafe in ("innerHTML", "insertAdjacentHTML", "document.write", "eval(", ".style.", "style:"):
            self.assertNotIn(unsafe, js)
        self.assertIn("CLINICIAN6", js)
        self.assertNotIn("姄想", js)
        self.assertNotIn("改寫自 CGI-S", js)  # the note comes from the server
        self.assertNotIn("自傷與自殺", js)    # so do the questions


@unittest.skipUnless(importlib.util.find_spec("cryptography"), "cryptography not installed")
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

    def test_other_text_is_sealed_in_the_database_and_round_trips(self):
        data = copy.deepcopy(OK)
        data["items"][2]["other"] = "夜間盜汗的祕密文字"
        status, out = self.call(PATH, {"instrument": "CLINICIAN6", "data": data})
        self.assertEqual(status, 200, out)
        (stored,) = rows("SELECT data FROM assessments WHERE session_id = 'C001-S04' AND instrument = 'CLINICIAN6'")[0]
        self.assertTrue(crypto.is_sealed(stored))
        with sqlite3.connect(config.DB_FILE) as c:
            c.execute("PRAGMA wal_checkpoint(FULL)")
        blob = config.DB_FILE.read_bytes() + b"".join(p.read_bytes() for p in config.DATA_DIR.glob("*.db-wal"))
        self.assertNotIn("祕密文字".encode("utf-8"), blob)
        self.assertEqual(self.call(PATH)[1]["CLINICIAN6"]["data"]["items"][2]["other"], "夜間盜汗的祕密文字")


if __name__ == "__main__":
    unittest.main()

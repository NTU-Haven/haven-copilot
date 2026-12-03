"""Ticket 11: de-identified research CSV. All data is simulated."""
import csv
import io
import json
import sqlite3
import unittest
import urllib.error
import urllib.request

from helpers import H, ServerCase
from test_accounts import AccountCase
from test_regenerate import LINES

from haven import config, store

BSRS = {"items": [1, 2, 3, 0, 4], "suicide_item": 1}
OTHER = "ZZ不該出現的自由文字"


def clin(score3=4):
    items = [{"score": 2, "basis": "stated", "involves": []} for _ in range(6)]
    items[2] = {"score": score3, "basis": "inferred", "involves": ["other"], "other": OTHER}
    items[3] = {"score": None, "basis": None, "involves": []}  # 未評估
    return {"items": items}


def raw_csv(case, path="/api/research/export.csv", headers=None, cookie=None):
    h = dict(H, **(headers or {}))
    if cookie:
        h["Cookie"] = f"haven_session={cookie}"
    r = urllib.request.Request(case.base + path, headers=h)
    try:
        with urllib.request.urlopen(r) as resp:
            return resp.status, resp.read().decode("utf-8-sig"), resp.headers
    except urllib.error.HTTPError as e:
        with e:
            return e.code, e.read().decode("utf-8"), e.headers


def parse(text):
    return list(csv.DictReader(io.StringIO(text)))


def db(sql, *a):
    with sqlite3.connect(config.DB_FILE) as c:
        return c.execute(sql, a).fetchall()


class CsvTest(ServerCase, unittest.TestCase):
    def fill(self):
        self.data.add_session("C001-S31", LINES, session_no=31)
        self.call("/api/sessions/C001-S31/assessments", {"instrument": "BSRS5", "data": BSRS})
        self.call("/api/sessions/C001-S31/assessments", {"instrument": "CLINICIAN6", "data": clin()})

    def test_one_row_per_current_instrument_with_scores_and_blank_unrated(self):
        self.fill()
        st, out = self.call("/api/sessions/C001-S31/assessments", {"instrument": "CLINICIAN6", "data": clin(5), "base_revision": self.call("/api/sessions/C001-S31/assessments")[1]["CLINICIAN6"]["revision"]})  # old revision must not show
        self.assertEqual(st, 200, out)
        status, text, headers = raw_csv(self)
        self.assertEqual(status, 200)
        self.assertIn("text/csv", headers["Content-Type"])
        self.assertIn("attachment", headers["Content-Disposition"])
        rows = parse(text)
        self.assertEqual(sorted(r["instrument"] for r in rows if r["session_no"] == "31"), ["BSRS5", "CLINICIAN6"])
        b = next(r for r in rows if r["instrument"] == "BSRS5" and r["session_no"] == "31")
        self.assertEqual((b["date"], b["bsrs5_item3"], b["bsrs5_suicide_item"], b["bsrs5_total"]), ("2026-11-12", "3", "1", "10"))
        c = next(r for r in rows if r["instrument"] == "CLINICIAN6" and r["session_no"] == "31")
        self.assertEqual((c["clinician_item3_score"], c["clinician_item3_basis"], c["clinician_item3_involves"]), ("5", "inferred", "other"))
        self.assertEqual((c["clinician_item4_score"], c["clinician_item4_basis"], c["clinician_item4_involves"]), ("", "", ""))  # not 0

    def test_no_name_client_id_other_text_or_transcript(self):
        self.fill()
        _, text, _ = raw_csv(self)
        for secret in ("C001", "小安", OTHER, LINES[0][1]):
            self.assertNotIn(secret, text)

    def test_code_is_the_same_across_downloads_and_clients_differ(self):
        self.fill()
        self.data.add_session("C002-S01", LINES, client_id="C002", session_no=1)
        self.call("/api/sessions/C002-S01/assessments", {"instrument": "BSRS5", "data": BSRS})
        a, b = parse(raw_csv(self)[1]), parse(raw_csv(self)[1])
        self.assertEqual(a, b)
        codes = {r["client_code"] for r in a}
        self.assertEqual(len(codes), 2)
        self.assertTrue((config.DATA_DIR / "research_key.json").exists())

    def test_each_download_writes_an_export_and_an_audit_row_with_only_the_count(self):
        self.fill()
        before = len(db("SELECT 1 FROM exports WHERE format = 'csv'"))
        n = len(parse(raw_csv(self)[1]))
        self.assertEqual(len(db("SELECT 1 FROM exports WHERE format = 'csv'")), before + 1)
        row = next(a for a in store.recent_audit(3) if a["action"] == "research_export")
        self.assertEqual(row["detail"], f"rows={n}")


class AccessTest(AccountCase, unittest.TestCase):
    def test_therapist_off_this_machine_gets_404_and_nothing_is_written(self):
        wang = self.login("wang")
        n = len(db("SELECT 1 FROM exports WHERE format = 'csv'"))
        status, _, _ = raw_csv(self, headers={"X-Forwarded-For": "203.0.113.9"}, cookie=wang)
        self.assertEqual(status, 404)
        self.assertEqual(len(db("SELECT 1 FROM exports WHERE format = 'csv'")), n)

    def test_loopback_and_admin_can_download_and_signed_out_cannot(self):
        self.assertEqual(raw_csv(self, cookie=self.login("wang"))[0], 200)  # this machine
        self.assertEqual(raw_csv(self, headers={"X-Forwarded-For": "203.0.113.9"}, cookie=self.login("boss"))[0], 200)  # admin
        self.assertEqual(raw_csv(self)[0], 401)


if __name__ == "__main__":
    unittest.main()

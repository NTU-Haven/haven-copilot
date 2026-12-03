"""Ticket 09: GET /api/caseload, the home page's 個案總覽. All data is simulated."""

import unittest

from helpers import ServerCase
from test_accounts import AccountCase, assign

from haven import store
from haven.orchestrator import load_clients


def sessions_of(client_id):
    return next(c for c in load_clients() if c["id"] == client_id)["sessions"]


def bsrs(items=(0, 0, 0, 0, 0), suicide=0):
    return {"instrument": "BSRS5", "data": {"items": list(items), "suicide_item": suicide}}


def clinician(cgi):
    items = [{"score": 2, "basis": "stated", "involves": [], "other": None} for _ in range(6)]
    items[5] = {"score": cgi, "basis": "stated", "involves": [], "other": None} if cgi else \
        {"score": None, "basis": None, "involves": [], "other": None}
    return {"instrument": "CLINICIAN6", "data": {"items": items}}


class CaseloadAccountTest(AccountCase, unittest.TestCase):

    def setUp(self):
        with store.connect() as c:
            c.execute("DELETE FROM assessments")

    def put(self, sid, body, cookie=None):
        s, a, _ = self.req(f"/api/sessions/{sid}/assessments", body, cookie=cookie)
        self.assertEqual(s, 200, a)

    def rows(self, cookie):
        status, body, _ = self.req("/api/caseload", cookie=cookie)
        self.assertEqual(status, 200, body)
        return {r["client_id"]: r for r in body["clients"]}

    def test_needs_sign_in(self):
        self.assertEqual(self.req("/api/caseload")[0], 401)

    def test_a_therapist_sees_only_their_clients(self):
        wang, lin = self.login("wang"), self.login("lin")
        self.assertEqual(set(self.rows(wang)), {"C001"})
        self.assertEqual(set(self.rows(lin)), {"C002"})

    def test_admin_sees_nothing_without_a_grant_and_only_the_granted_client_with_one(self):
        boss = self.login("boss")
        self.assertEqual(self.rows(boss), {})
        self.assertEqual(self.req("/api/admin/clients/C001/access", {"reason": "legal", "note": "地院函"}, cookie=boss)[0], 200)
        self.assertEqual(set(self.rows(boss)), {"C001"})
        self.req("/api/admin/clients/C001/access/end", {}, cookie=boss)
        self.assertEqual(self.rows(boss), {})

    def test_no_scales_gives_null_never_zero(self):
        row = self.rows(self.login("lin"))["C002"]
        for key in ("bsrs5_total", "bsrs5_item6", "bsrs5_direction", "cgi_s", "cgi_s_direction"):
            self.assertIsNone(row[key], key)
        self.assertTrue(row["last_session_date"])

    def test_values_direction_and_one_value_has_no_direction(self):
        wang = self.login("wang")
        s = sessions_of("C001")
        self.put(s[-2], bsrs((1, 1, 1, 1, 1), 0), cookie=wang)
        self.assertIsNone(self.rows(wang)["C001"]["bsrs5_direction"])  # one value only
        self.put(s[-1], bsrs((2, 2, 2, 2, 2), 3), cookie=wang)
        self.put(s[-2], clinician(5), cookie=wang)
        self.put(s[-1], clinician(3), cookie=wang)
        row = self.rows(wang)["C001"]
        self.assertEqual((row["bsrs5_total"], row["bsrs5_item6"], row["bsrs5_direction"]), (10, 3, "up"))
        self.assertEqual((row["cgi_s"], row["cgi_s_direction"]), (3, "down"))

    def test_unscored_session_is_not_a_value_and_equal_values_are_same(self):
        wang = self.login("wang")
        s = sessions_of("C001")
        self.put(s[0], clinician(4), cookie=wang)
        self.put(s[1], clinician(0), cookie=wang)  # 未評估 is not a score: still one value, no direction
        row = self.rows(wang)["C001"]
        self.assertEqual((row["cgi_s"], row["cgi_s_direction"]), (4, None))
        self.put(s[1], clinician(4), cookie=wang)
        self.assertEqual(self.rows(wang)["C001"]["cgi_s_direction"], "same")

    def test_default_order_is_cgi_s_high_to_low_with_no_data_last(self):
        wang, lin = self.login("wang"), self.login("lin")
        assign("C002", "wang")  # two clients for one therapist
        try:
            ids = lambda: [r["client_id"] for r in self.req("/api/caseload", cookie=wang)[1]["clients"]]  # noqa: E731
            self.assertEqual(ids(), ["C001", "C002"])  # no data at all: by id
            self.put(sessions_of("C001")[-1], clinician(2), cookie=wang)
            self.assertEqual(ids(), ["C001", "C002"])
            self.put(sessions_of("C002")[-1], clinician(6), cookie=wang)
            self.assertEqual(ids(), ["C002", "C001"])
        finally:
            assign("C002", "lin")

    def test_clinical_aids_flag_is_reported(self):
        body = self.req("/api/caseload", cookie=self.login("wang"))[1]
        self.assertIs(body["clinical_aids"], False)


class CaseloadNoAccountsTest(ServerCase, unittest.TestCase):
    def test_everyone_is_listed_without_accounts(self):
        status, body = self.call("/api/caseload")
        self.assertEqual(status, 200, body)
        self.assertEqual({r["client_id"] for r in body["clients"]}, {c["id"] for c in load_clients()})


class PageTest(unittest.TestCase):
    """web/caseload.js: no inline script or style, text only, loaded and called from the home page."""

    def test_script_follows_the_page_rules(self):
        from pathlib import Path
        web = Path(__file__).resolve().parent.parent / "web"
        self.assertIn('<script src="caseload.js"></script>', (web / "index.html").read_text(encoding="utf-8"))
        js = (web / "caseload.js").read_text(encoding="utf-8")
        for unsafe in ("innerHTML", "insertAdjacentHTML", "document.write", "eval(", ".style.", "style:"):
            self.assertNotIn(unsafe, js)
        self.assertIn("decorateCaseload(main);", (web / "app.js").read_text(encoding="utf-8"))
        self.assertIn('"—"', js)


if __name__ == "__main__":
    unittest.main()

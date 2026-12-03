"""Ticket 07: one client's dashboard. All data is simulated."""

import json
import unittest
from pathlib import Path

from helpers import LEGACY_BSRS5, ServerCase, seed_bsrs5
from test_accounts import AccountCase

from haven import accesslog, config

PATH = "/api/clients/C001/dashboard"
WEB = Path(__file__).resolve().parent.parent / "web"


def clinician(*scores):
    """Six CLINICIAN6 items from scores (None = 未評估)."""
    return {"items": [{"score": s, "basis": None if s is None else "stated", "involves": []} for s in scores]}


class DashboardTest(ServerCase, unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        seed_bsrs5(cls.data, "C001")
        cls.rate(1, clinician(2, 1, 3, None, 3, 4))
        cls.rate(3, clinician(1, 1, 4, 2, None, 4))
        cls.rate(4, clinician(2, 1, 5, None, 3, 5))

    @classmethod
    def rate(cls, no, data):
        status, out = cls.call(f"/api/sessions/C001-S{no:02d}/assessments", {"instrument": "CLINICIAN6", "data": data})
        assert status == 200, out

    def test_bsrs5_series_is_ordered_by_session_number(self):
        status, d = self.call(PATH)
        self.assertEqual(status, 200)
        points = d["bsrs5"]["points"]
        self.assertEqual([p["session_no"] for p in points], [1, 2, 3, 4])
        self.assertEqual([p["total"] for p in points], [9, 10, 10, 13])
        self.assertEqual([p["suicide_item"] for p in points], [0, 0, 1, 2])
        self.assertEqual(points[3]["session_id"], "C001-S04")
        self.assertEqual(points[3]["date"], "2026-10-20")
        self.assertEqual(d["bsrs5"]["max"], 20)

    def test_clinician_items_each_have_a_series_and_unrated_is_null(self):
        _, d = self.call(PATH)
        items = d["clinician6"]["items"]
        self.assertEqual([i["no"] for i in items], [1, 2, 3, 4, 5, 6])
        # item 4: 未評估, 2, 未評估 -> null, 2, null. Never 0 or 1, and no total.
        self.assertEqual([p["score"] for p in items[3]["points"]], [None, 2, None])
        self.assertEqual([p["basis"] for p in items[3]["points"]], [None, "stated", None])
        self.assertEqual([p["session_no"] for p in items[3]["points"]], [1, 3, 4])
        self.assertEqual([p["score"] for p in items[2]["points"]], [3, 4, 5])
        self.assertNotIn("total", json.dumps(d["clinician6"]))

    def test_sessions_list_lets_the_page_open_any_session(self):
        _, d = self.call(PATH)
        by_id = {s["session_id"]: s for s in d["sessions"]}
        listed = next(c for c in json.loads((config.DATA_DIR / "clients.json").read_text(encoding="utf-8")) if c["id"] == "C001")["sessions"]
        self.assertEqual(sorted(by_id), sorted(listed))
        self.assertEqual(by_id["C001-S04"]["session_no"], 4)

    def test_aids_off_means_no_alerts_no_bands_no_cutoff(self):
        self.assertFalse(config.CLINICAL_AIDS)
        _, d = self.call(PATH)
        self.assertFalse(d["clinical_aids"])
        for key in ("alerts", "outcome"):
            self.assertNotIn(key, d)
        for key in ("clinical_cutoff", "bands"):
            self.assertNotIn(key, d["bsrs5"])

    def test_aids_on_adds_alerts_bands_and_the_item_six_reminder(self):
        saved, config.CLINICAL_AIDS = config.CLINICAL_AIDS, True
        try:
            _, d = self.call(PATH)
        finally:
            config.CLINICAL_AIDS = saved
        self.assertTrue(d["clinical_aids"])
        self.assertEqual({a["status"] for a in d["alerts"]}, {"not_on_track", "item_alert"})
        self.assertTrue(any("第 6 題" in a["name"] for a in d["alerts"]))
        self.assertEqual(d["bsrs5"]["clinical_cutoff"], 6)
        self.assertEqual([b["label"] for b in d["bsrs5"]["bands"]], ["正常", "輕度", "中度", "重度"])
        self.assertEqual([m["measure"] for m in d["outcome"]["measures"]], ["BSRS5"])  # PHQ-9 / GAD-7 are not shown

    def test_a_client_without_scales_gets_empty_series(self):
        status, d = self.call("/api/clients/C002/dashboard")
        self.assertEqual(status, 200)
        self.assertEqual(d["bsrs5"]["points"], [])
        self.assertTrue(all(i["points"] == [] for i in d["clinician6"]["items"]))

    def test_unknown_client_and_missing_header(self):
        self.assertEqual(self.call("/api/clients/C999/dashboard")[0], 404)
        self.assertEqual(self.call(PATH, headers={})[0], 403)

    def test_a_revision_replaces_the_old_point(self):
        self.call("/api/sessions/C001-S03/assessments",
                  {"instrument": "BSRS5", "data": {"items": [0, 0, 0, 0, 0], "suicide_item": 0}})
        try:
            _, d = self.call(PATH)
            self.assertEqual([p["total"] for p in d["bsrs5"]["points"]], [9, 10, 0, 13])
            self.assertEqual(d["bsrs5"]["points"][2]["revision"], 2)
        finally:
            seed_bsrs5(self.data, "C001", [(3, [2, 2, 2, 2, 2], 1)])

    def test_clients_json_scores_are_ignored(self):
        clients = json.loads(config.CLIENTS_FILE.read_text(encoding="utf-8"))
        self.assertTrue(clients[1]["scores"])  # C002 still has the old PHQ-9 history there
        _, d = self.call("/api/clients/C002/dashboard")
        self.assertEqual(d["bsrs5"]["points"], [])

    def test_route_is_in_the_access_log_table(self):
        self.assertNotEqual(accesslog.route_template("GET", PATH), "other")

    def test_reading_is_audited_without_scores(self):
        from haven import store
        self.call(PATH)
        rows = store.audit_rows("read_dashboard")
        self.assertTrue(rows)
        self.assertNotIn("13", json.dumps(rows[0]["detail"]))


class OwnerTest(AccountCase, unittest.TestCase):

    def test_someone_elses_client_answers_404(self):
        wang, lin = self.login("wang"), self.login("lin")
        self.assertEqual(self.req(PATH, cookie=wang)[0], 200)
        self.assertEqual(self.req(PATH, cookie=lin)[0], 404)
        self.assertEqual(self.req(PATH)[0], 401)


class PageTest(unittest.TestCase):
    """web/dashboard.js: no inline script or style, text only, no chart library."""

    def test_script_is_loaded_and_follows_the_page_rules(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('<script src="dashboard.js"></script>', html)
        js = (WEB / "dashboard.js").read_text(encoding="utf-8")
        for unsafe in ("innerHTML", "insertAdjacentHTML", "document.write", "eval(", ".style.", "style:", "outerHTML"):
            self.assertNotIn(unsafe, js)
        self.assertIn("/dashboard", js)
        self.assertIn("decorateClientDashboard(id);", (WEB / "app.js").read_text(encoding="utf-8"))

    def test_unrated_is_a_gap_and_colour_waits_for_the_flag(self):
        js = (WEB / "dashboard.js").read_text(encoding="utf-8")
        self.assertIn("score === null", js)
        self.assertIn("clinical_aids", js)


if __name__ == "__main__":
    unittest.main()

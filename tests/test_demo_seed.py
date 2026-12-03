"""Ticket 10: scripts/reset_demo.py seeds three simulated clients, their questionnaires and signed
PIE3 notes, so the caseload page, the dashboard and the issue grid have data on the first open.
Everything runs over HTTP against a throwaway copy of the data directory."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from helpers import REPO_DATA, ServerCase

from haven import assessments, config, store

REPO = Path(__file__).resolve().parent.parent


def run_reset(*args):
    env = dict(os.environ, HAVEN_DATA_DIR=str(config.DATA_DIR), HAVEN_LLM="demo", HAVEN_DEFAULT_TEMPLATE="PIE3", HAVEN_TEMPLATES="PIE3")
    return subprocess.run([sys.executable, str(REPO / "scripts" / "reset_demo.py"), *args], env=env, capture_output=True, text=True, encoding="utf-8")


class _ResetCase(ServerCase):
    reset_args: tuple = ()

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.saved_db = config.DB_FILE
        config.DB_FILE = config.DATA_DIR / "haven.db"  # the one a reset subprocess uses
        cls.first = run_reset(*cls.reset_args)
        cls.saved_templates = (config.DEFAULT_TEMPLATE, config.ENABLED_TEMPLATES)
        config.DEFAULT_TEMPLATE, config.ENABLED_TEMPLATES = "PIE3", ("PIE3",)

    @classmethod
    def tearDownClass(cls):
        config.DEFAULT_TEMPLATE, config.ENABLED_TEMPLATES = cls.saved_templates
        config.DB_FILE = cls.saved_db
        super().tearDownClass()


class DemoSeedTest(_ResetCase, unittest.TestCase):
    def test_reset_succeeds_and_signs_without_complaint(self):
        self.assertEqual(self.first.returncode, 0, self.first.stderr)
        self.assertNotIn("not signed", self.first.stderr)
        self.assertTrue(store.verify_audit()["ok"])

    def test_caseload_lists_three_clients_with_scores_and_the_three_stories(self):
        status, body = self.call("/api/caseload")
        self.assertEqual(status, 200)
        rows = {r["client_id"]: r for r in body["clients"]}
        self.assertEqual(sorted(rows), ["C001", "C002", "C003"])
        for r in rows.values():
            self.assertIsNotNone(r["bsrs5_total"])
            self.assertIsNotNone(r["cgi_s"])
        self.assertEqual((rows["C001"]["bsrs5_direction"], rows["C001"]["bsrs5_total"]), ("up", 16))
        self.assertEqual((rows["C002"]["bsrs5_direction"], rows["C002"]["cgi_s_direction"]), ("down", "down"))
        self.assertEqual((rows["C003"]["bsrs5_direction"], rows["C003"]["cgi_s_direction"]), ("same", "same"))
        self.assertEqual(body["clients"][0]["client_id"], "C001")  # the highest CGI-S first

    def test_each_client_has_four_to_six_sessions_with_both_questionnaires(self):
        for cid, count in (("C001", 6), ("C002", 5), ("C003", 4)):
            status, d = self.call(f"/api/clients/{cid}/dashboard")
            self.assertEqual(status, 200)
            self.assertEqual(len(d["sessions"]), count, cid)
            self.assertEqual(len(d["bsrs5"]["points"]), count, cid)
            self.assertEqual({len(i["points"]) for i in d["clinician6"]["items"]}, {count}, cid)

    def test_a_dashboard_has_unrated_items_as_null_never_zero_or_one(self):
        _, d = self.call("/api/clients/C002/dashboard")
        item2 = next(i for i in d["clinician6"]["items"] if i["no"] == 2)
        scores = [p["score"] for p in item2["points"]]
        self.assertIn(None, scores)
        self.assertEqual([p["basis"] for p in item2["points"] if p["score"] is None], [None])
        self.assertTrue(all(s is None or 1 <= s <= 7 for s in scores))
        _, c1 = self.call("/api/clients/C001/dashboard")
        self.assertIn(None, [p["score"] for i in c1["clinician6"]["items"] for p in i["points"]])

    def test_the_issue_grid_has_two_or_more_signed_sessions_per_client(self):
        for cid in ("C001", "C002", "C003"):
            _, d = self.call(f"/api/clients/{cid}/dashboard")
            grid = d["issues"]
            self.assertGreaterEqual(len(grid["sessions"]), 2, cid)
            self.assertTrue(grid["rows"], cid)
            self.assertTrue(any(len(r["session_nos"]) >= 2 for r in grid["rows"]), cid)  # an issue that comes back
            for sid in (s["session_id"] for s in grid["sessions"]):
                self.assertEqual(store.get_signed_note(sid)["template"], "PIE3")

    def test_the_latest_session_of_each_client_and_the_first_walkthrough_stay_unsigned(self):
        for sid in ("C001-S03", "C001-S04", "C002-S05", "C001-S06", "C003-S04"):
            self.assertIsNone(store.get_signature(sid), sid)
            self.assertIsNotNone(store.get_result(sid), sid)

    def test_the_questionnaires_live_in_the_assessments_table_and_clients_json_scores_are_untouched(self):
        saved = json.loads((config.DATA_DIR / "clients.json").read_text(encoding="utf-8"))
        repo = json.loads((REPO_DATA / "clients.json").read_text(encoding="utf-8"))
        self.assertEqual([c["scores"] for c in saved if c["id"] in ("C001", "C002")],
                         [c["scores"] for c in repo])
        self.assertEqual([c["id"] for c in repo], ["C001", "C002"])  # the tracked file in the repo is not the one the reset wrote
        self.assertEqual(assessments.current("C002-S03")[assessments.BSRS5]["data"]["total"], 8)

    def test_a_second_reset_keeps_one_current_revision_and_the_signed_notes_are_made_again(self):
        out = run_reset()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(assessments.current("C001-S06")[assessments.BSRS5]["revision"], 1)
        self.assertIsNotNone(store.get_signature("C002-S02"))


class DemoNoSeedTest(_ResetCase, unittest.TestCase):
    """--no-seed is the old demo: nothing from ticket 10."""

    reset_args = ("--no-seed",)

    def test_no_seed_leaves_the_old_demo(self):
        self.assertEqual(self.first.returncode, 0, self.first.stderr)
        self.assertIsNone(assessments.current("C001-S03")[assessments.BSRS5])
        self.assertIsNone(store.get_signature("C002-S02"))
        self.assertEqual(self.call("/api/caseload")[1]["clients"][0]["bsrs5_total"], None)


if __name__ == "__main__":
    unittest.main()

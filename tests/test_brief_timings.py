"""Ticket 08: the client page reports where its time goes, reads clients.json once,
and the access log reads only this client's rows."""

import sqlite3
import unittest
from unittest import mock

from helpers import ServerCase

from haven import config, orchestrator, server, store  # noqa: E402

STEPS = {"clients_json", "results", "transcripts", "outcome", "record_access", "jobs", "audio", "total"}


class BriefTimingsTest(ServerCase, unittest.TestCase):
    def test_brief_has_step_timings(self):
        status, brief = self.call("/api/clients/C001/brief")
        self.assertEqual(status, 200)
        t = brief["timings_ms"]
        self.assertTrue(STEPS <= set(t), set(t))
        self.assertTrue(all(isinstance(v, (int, float)) and v >= 0 for v in t.values()))

    def test_timings_are_not_in_the_audit_log(self):
        self.call("/api/clients/C001/brief")
        for row in store.recent_audit(10):
            self.assertNotIn("timings", row["detail"])
            self.assertNotIn("_ms", row["detail"])

    def test_clients_json_is_read_once_per_brief(self):
        real = orchestrator.load_clients
        with mock.patch.object(orchestrator, "load_clients", side_effect=real) as m:
            self.call("/api/clients/C001/brief")
        self.assertEqual(m.call_count, 1)

    def test_record_access_only_has_this_clients_rows(self):
        store.audit("record_access", "C001 reason=legal; 法院來函")
        store.audit("record_access", "C002 reason=safety; 別的個案")
        store.audit("record_access", "[boss] C001 reason=quality; 督導")
        store.audit("record_access", "AC001 reason=legal; 長得像的編號")
        _, brief = self.call("/api/clients/C001/brief")
        notes = [r["note"] for r in brief["record_access"]]
        self.assertEqual(notes, ["督導", "法院來函"])
        self.assertEqual([r["note"] for r in server.record_access_log("C002")], ["別的個案"])
        self.assertEqual(len(store.record_access_rows("C002")), 1)


class AuditIndexTest(ServerCase, unittest.TestCase):
    def _indexes(self):
        with store.connect() as c:
            return {r[1] for r in c.execute("PRAGMA index_list(audit_log)")}

    def test_action_index_exists_and_is_used(self):
        self.assertIn("audit_by_action", self._indexes())
        with store.connect() as c:
            plan = " ".join(str(r) for r in c.execute(
                "EXPLAIN QUERY PLAN SELECT ts, detail FROM audit_log WHERE action = 'record_access' ORDER BY id DESC LIMIT 5"))
        self.assertIn("audit_by_action", plan)

    def test_second_start_up_does_not_fail_and_keeps_the_chain(self):
        store.audit("read_brief", "C001")
        store._PREPARED.discard(str(config.DB_FILE))
        store._prepare()
        store._PREPARED.discard(str(config.DB_FILE))
        store._prepare()
        self.assertIn("audit_by_action", self._indexes())
        self.assertTrue(store.verify_audit()["ok"])

    def test_index_is_added_to_an_existing_database(self):
        store.audit("read_brief", "C001")
        with sqlite3.connect(config.DB_FILE) as c:
            c.execute("DROP INDEX audit_by_action")
        store._PREPARED.discard(str(config.DB_FILE))
        store._prepare()
        self.assertIn("audit_by_action", self._indexes())
        self.assertTrue(store.verify_audit()["ok"])


if __name__ == "__main__":
    unittest.main()

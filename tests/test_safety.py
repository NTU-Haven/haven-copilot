"""Clinical-safety and server-hardening checks added after the v1 review."""

import json
import os
import socket
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

os.environ["HAVEN_LLM"] = "demo"

from haven import config  # noqa: E402
from helpers import IsolatedData, seed_bsrs5  # noqa: E402

config.DB_FILE = Path(tempfile.mkdtemp()) / "test.db"

from haven import server, store  # noqa: E402
from haven.agents.outcome import OutcomeAgent, assess  # noqa: E402
from haven.agents.risk import RiskAgent  # noqa: E402
from haven.agents.verifier import Verifier, rule_violation  # noqa: E402
from haven.models import Note, NoteSentence  # noqa: E402
from haven.orchestrator import Orchestrator, get_client  # noqa: E402
from haven.transcript import load_transcript  # noqa: E402


class ClinicalTest(unittest.TestCase):
    def test_checklist_shows_unasked_risk_inquiry_items(self):
        report = RiskAgent().run(load_transcript("C001-S04"))
        items = {c["item"]: c["covered"] for c in report.checklist}
        self.assertIn(11, items["自殺意念"])
        self.assertIn(17, items["安全計畫"])
        # The therapist never asked about means or past attempts.
        self.assertEqual(items["工具或手段可及性"], [])
        self.assertEqual(items["過去自殺或自傷史"], [])

    def test_no_checklist_without_suicide_cues(self):
        self.assertEqual(RiskAgent().run(load_transcript("C002-S05")).checklist, [])

    def test_reversed_negation_in_risk_sentence_is_caught(self):
        source = "有想過，但是沒有真的想要怎麼做"
        self.assertIn("否定", rule_violation("個案表示有具體自殺計畫。", source))
        self.assertEqual(rule_violation("個案曾想過結束生命，但沒有具體計畫。", source), "")

    def test_unknown_speaker_question_is_kept_for_review(self):
        # Without speaker labels a question may be the therapist screening or the
        # client asking; it is kept at "review", never dropped (Stage II review).
        t = load_transcript("C001-S04")
        for s in t.segments:
            s.speaker, s.speaker_source = "unknown", "none"
        flags = {f.segment_id: f for f in RiskAgent().run(t).flags}
        self.assertEqual(flags[11].level, "review")  # "你有想過要結束自己的生命嗎？"
        self.assertTrue(flags[11].speaker_unconfirmed)
        self.assertEqual(flags[10].level, "high")

    def test_recovery_and_phq9_item9(self):
        self.assertEqual(assess("PHQ9", [{"score": 14}, {"score": 6}])["status"], "recovered")
        self.assertEqual(assess("PHQ9", [{"score": 25}, {"score": 18}])["status"], "improved")
        legacy = {"PHQ9": [{"session": 3, "score": 15, "item9": 0}, {"session": 4, "score": 18, "item9": 1}]}
        alerts = OutcomeAgent().run_scores(legacy)["alerts"]  # PHQ-9 has no entry form; the code stays
        self.assertTrue(any("第 9 題" in a["name"] for a in alerts))
        self.assertTrue(all(a.get("review") for a in alerts if a["status"] == "not_on_track"))

    def test_scores_fill_the_objective_section(self):
        with IsolatedData() as data:
            seed_bsrs5(data, "C001")  # the BSRS-5 now comes from the assessments table
            r = Orchestrator(use_llm=False).process_session("C001-S04")
        objective = r["note"]["sections"]["O"]
        self.assertTrue(any("BSRS-5 13 分" in s["text"] and s["source"] == "measure" for s in objective))
        self.assertTrue(all(s["status"] == "supported" for s in objective if s["source"] == "measure"))
        self.assertFalse(any("PHQ-9" in s["text"] for s in objective))

    def test_measure_sentence_needs_no_transcript_evidence(self):
        line = "BSRS-5 13 分（中度），初次 9 分，自殺想法題 2 分。"
        with IsolatedData() as data:
            seed_bsrs5(data, "C001")
            self.assertIn(line, Orchestrator(use_llm=False).measure_sentences(get_client("C001"), 4))
        note = Note("SOAP", {"O": [NoteSentence(line, [], source="measure")]}, "test")
        Verifier().run(note, load_transcript("C001-S04"), [line])
        self.assertEqual(note.sections["O"][0].status, "supported")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        config.PORT = _free_port()
        server.ORCH = Orchestrator(use_llm=False)
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", config.PORT), server.Handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{config.PORT}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def call(self, path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, headers=headers or {}, method="POST" if data else "GET")
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.load(e)

    def test_foreign_host_header_is_refused(self):
        self.assertEqual(self.call("/api/status", headers={"Host": "evil.example:80", "X-Haven": "1"})[0], 403)
        self.assertEqual(self.call("/api/status", headers={"X-Haven": "1"})[0], 200)

    def test_post_without_csrf_header_is_refused(self):
        status, _ = self.call("/api/sessions/C001-S03/sign", {"signed_by": "x", "note": {"sections": {}}})
        self.assertEqual(status, 403)

    def test_bad_session_id_is_rejected(self):
        self.assertEqual(self.call("/api/sessions/..%2Fclients", headers={"X-Haven": "1"})[0], 400)

    def test_sign_rules(self):
        h = {"X-Haven": "1", "Content-Type": "application/json"}
        self.assertEqual(self.call("/api/sessions/C002-S05/open", {}, h)[0], 200)  # the server drafts the note first
        base = store.get_result("C002-S05").get("revision", 0)  # signing names the draft it was made on
        # The status sent by the browser is ignored: this sentence is not in the transcript.
        bad = {"S": [{"text": "個案表示與母親關係良好。", "status": "supported", "confirmed_by_therapist": False}]}
        self.assertEqual(self.call("/api/sessions/C002-S05/sign", {"signed_by": "王", "base_revision": base, "note": {"sections": bad}}, h)[0], 409)
        # Kept by the therapist; a written basis is optional (developer feedback 2026-11-29) and recorded when given.
        kept = {"S": [dict(bad["S"][0], confirmed_by_therapist=True, keep_reason="會談後個案來訊補充")]}
        self.assertEqual(self.call("/api/sessions/C002-S05/sign", {"signed_by": "王", "base_revision": base, "note": {"sections": kept}}, h)[0], 200)
        # A signed note is never overwritten.
        self.assertEqual(self.call("/api/sessions/C002-S05/sign", {"signed_by": "李", "base_revision": base, "note": {"sections": kept}}, h)[0], 409)
        self.assertEqual(store.get_signature("C002-S05")["signed_by"], "王")
        audit = store.recent_audit()
        self.assertIn("1 flagged", next(a for a in audit if a["action"] == "sign_note")["detail"])
        self.assertIn("會談後個案來訊補充", next(a for a in audit if a["action"] == "uncited_sentence_kept")["detail"])

    def test_upload_requires_consent(self):
        h = {"X-Haven": "1"}
        status, body = self.call("/api/upload?client=C001&session_id=C001-S09", {"x": 1}, h)
        self.assertEqual(status, 400)
        self.assertIn("consent", body["error"])


class ProxyTest(unittest.TestCase):
    def test_llm_requests_ignore_system_proxies(self):
        from haven import llm
        # ProxyHandler({}) replaces the default handler that reads HTTP(S)_PROXY
        # and the system settings; with no proxies it adds no handler at all.
        self.assertFalse([h for h in llm._OPENER.handlers if isinstance(h, urllib.request.ProxyHandler) and h.proxies])


class OpenAICompatTest(unittest.TestCase):
    def test_refuses_cloud_endpoint(self):
        from haven import llm
        with self.assertRaises(llm.NonLocalEndpointError):
            llm.OpenAICompatLLM(url="https://api.openai.com")

    def test_parses_fenced_json(self):
        from haven import llm
        self.assertEqual(llm._parse_json('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertIsNone(llm._parse_json("[1, 2]"))

    def test_skips_think_block(self):
        from haven import llm
        self.assertEqual(llm._parse_json('<think>\n先想一下\n</think>\n{"a": 1}'), {"a": 1})

# These tests cover the clinical aids (risk, R quotes, score lines, outcome, Case Memory),
# which are off by default; they run with HAVEN_CLINICAL_AIDS on, as before the flag existed.
from helpers import clinical_aids_on as setUpModule, clinical_aids_restore as tearDownModule  # noqa: E402,F401


if __name__ == "__main__":
    unittest.main()

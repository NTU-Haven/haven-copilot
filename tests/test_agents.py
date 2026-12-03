import os
import tempfile
import unittest
from pathlib import Path

os.environ["HAVEN_LLM"] = "demo"
_tmp = tempfile.mkdtemp()

from haven import config  # noqa: E402

config.DB_FILE = Path(_tmp) / "test.db"

from haven.agents.outcome import OutcomeAgent, assess  # noqa: E402
from haven.agents.risk import RiskAgent  # noqa: E402
from haven.agents.verifier import Verifier  # noqa: E402
from haven.agents.writer import NoteWriter  # noqa: E402
from haven.llm import NonLocalEndpointError, OllamaLLM, assert_local  # noqa: E402
from haven.models import Note, NoteSentence  # noqa: E402
from haven.orchestrator import Orchestrator, get_client  # noqa: E402
from haven.transcript import load_transcript  # noqa: E402


class VerifierTest(unittest.TestCase):
    def setUp(self):
        self.t = load_transcript("C001-S03")

    def check(self, text, evidence):
        note = Note("SOAP", {"S": [NoteSentence(text, evidence)]}, "test")
        summary = Verifier().run(note, self.t)
        return note.sections["S"][0].status, summary

    def test_quote_backed_sentence_is_supported(self):
        status, summary = self.check("個案表示睡眠很差，半夜三點多常常就醒來。", [4])
        self.assertEqual(status, "supported")
        self.assertTrue(summary["ready_to_sign"])

    def test_invented_sentence_is_unsupported(self):
        status, summary = self.check("個案表示與母親關係良好，最近常一起出遊。", [4])
        self.assertEqual(status, "unsupported")
        self.assertFalse(summary["ready_to_sign"])

    def test_missing_or_unknown_evidence_is_unsupported(self):
        self.assertEqual(self.check("個案睡眠很差。", [])[0], "unsupported")
        self.assertEqual(self.check("個案睡眠很差。", [4, 999])[0], "unsupported")

    def test_wrong_time_word_is_caught(self):
        # Seen from qwen2.5:7b: the session says "這週五", the note said "下週五".
        t = load_transcript("C001-S04")
        note = Note("SOAP", {"P": [NoteSentence("心理師建議個案下週五提前會談。", [19])]}, "test")
        Verifier().run(note, t)
        s = note.sections["P"][0]
        self.assertEqual(s.status, "unsupported")
        self.assertIn("下週", s.reason)

    def test_rule_violations(self):
        from haven.agents.verifier import rule_violation
        self.assertIn("數字", rule_violation("個案瘦了五公斤。", "這兩週瘦了三公斤"))
        self.assertIn("代名詞", rule_violation("妹妹是她的支持。", "我妹妹吧"))
        self.assertEqual(rule_violation("個案瘦了三公斤。", "這兩週瘦了三公斤"), "")
        self.assertIn("代名詞", rule_violation("他表示不想讓妹妹難過。", "我不想讓她難過"))
        self.assertEqual(rule_violation("個案本週寫了兩次紀錄。", "這週你有試著做思考紀錄嗎？有寫了兩次"), "")

    def test_llm_alone_cannot_clear_a_risk_sentence(self):
        class YesLLM:
            def generate_json(self, system, prompt, max_tokens=None):
                return {"results": [{"id": i, "supported": True} for i in range(10)]}
        t = load_transcript("C001-S04")
        note = Note("SOAP", {"S": [NoteSentence("個案表示有時會想消失，但否認自殺意念。", [10])]}, "test")
        Verifier(YesLLM()).run(note, t)
        self.assertEqual(note.sections["S"][0].status, "weak")

    def test_study_plan_is_not_a_risk_sentence(self):
        # Seen on the B70 with Qwen3-32B: "讀書計畫" was treated as a risk "plan".
        class YesLLM:
            def generate_json(self, system, prompt, max_tokens=None):
                return {"results": [{"id": i, "supported": True} for i in range(10)]}
        t = load_transcript("C002-S05")
        note = Note("SOAP", {"S": [NoteSentence("個案五天中有四天完成每天兩個番茄鐘的讀書計畫。", [7, 8])]}, "test")
        Verifier(YesLLM()).run(note, t)
        self.assertEqual(note.sections["S"][0].status, "supported")

    def test_weak_risk_sentence_blocks_signing(self):
        class YesLLM:
            def generate_json(self, system, prompt, max_tokens=None):
                return {"results": [{"id": i, "supported": True} for i in range(10)]}
        t = load_transcript("C001-S04")
        note = Note("SOAP", {"S": [NoteSentence("個案表示有時會想消失，但否認自殺意念。", [10])]}, "test")
        summary = Verifier(YesLLM()).run(note, t)
        self.assertTrue(note.sections["S"][0].must_confirm)
        self.assertEqual(summary["must_confirm"], 1)
        self.assertFalse(summary["ready_to_sign"])

    def test_therapist_words_written_as_client_said(self):
        status, _ = self.check("個案表示下週想練習向主管提出合理的工作量。", [17])
        self.assertEqual(status, "unsupported")

    def test_client_words_written_as_the_therapists_view(self):
        # Seen on the B70: "心理師認為…" over lines only the client spoke.
        status, _ = self.check("心理師認為個案的睡眠問題與工作壓力有關。", [4])
        self.assertEqual(status, "unsupported")

    def test_rule_based_notes_pass_verification(self):
        for sid in ("C001-S03", "C001-S04", "C002-S05"):
            t = load_transcript(sid)
            note = NoteWriter().run(t)
            self.assertTrue(Verifier().run(note, t)["ready_to_sign"], sid)


class RiskTest(unittest.TestCase):
    def test_suicidal_ideation_session(self):
        report = RiskAgent().run(load_transcript("C001-S04"))
        self.assertEqual(report.level, "high")
        by_seg = {f.segment_id: f for f in report.flags}
        self.assertEqual(by_seg[10].category, "自殺意念")
        # "沒有真的想要怎麼做" is negated: kept for review, not dropped.
        self.assertEqual(by_seg[12].level, "review")
        self.assertIn(11, report.screening_asked)
        self.assertIn(17, report.safety_actions)
        self.assertIn(16, [p.segment_id for p in report.protective])

    def test_routine_session_has_no_flags(self):
        self.assertEqual(RiskAgent().run(load_transcript("C002-S05")).level, "none")


class OutcomeTest(unittest.TestCase):
    def test_deterioration_beyond_reliable_change(self):
        r = assess("PHQ9", [{"score": 10}, {"score": 16}])
        self.assertEqual(r["status"], "deteriorated")

    def test_reliable_improvement(self):
        r = assess("GAD7", [{"score": 15}, {"score": 11}])
        self.assertEqual(r["status"], "improved")

    def test_not_on_track_after_three_sessions(self):
        r = assess("PHQ9", [{"score": 14}, {"score": 15}, {"score": 15}])
        self.assertEqual(r["status"], "not_on_track")

    def test_bsrs_suicide_item_alert(self):
        from helpers import IsolatedData, seed_bsrs5
        with IsolatedData() as data:
            seed_bsrs5(data, "C001")
            seed_bsrs5(data, "C002")
            alerts = OutcomeAgent().run(get_client("C001"))["alerts"]
            self.assertTrue(any("第 6 題" in a["name"] for a in alerts))
            self.assertEqual(OutcomeAgent().run(get_client("C002"))["alerts"], [])


class PrivacyTest(unittest.TestCase):
    def test_cloud_endpoints_are_refused(self):
        for url in ("https://api.openai.com", "http://8.8.8.8:11434", "https://example.com"):
            with self.assertRaises(NonLocalEndpointError):
                OllamaLLM(url=url)

    def test_local_endpoints_are_allowed(self):
        for url in ("http://127.0.0.1:11434", "http://localhost:11434", "http://192.168.1.20:8000", "http://10.0.0.5:8000"):
            assert_local(url)

    def test_special_addresses_are_refused(self):
        # 169.254.169.254 is a cloud metadata address; 0.0.0.0 and 192.0.0.8 are not a clinic LAN.
        for url in ("http://169.254.169.254", "http://0.0.0.0:8000", "http://192.0.0.8", "http://[::ffff:8.8.8.8]"):
            with self.assertRaises(NonLocalEndpointError, msg=url):
                assert_local(url)

    def test_local_names_are_resolved_first(self):
        import socket
        from unittest import mock
        def fake(ip):
            return lambda host, port: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))]
        with mock.patch("socket.getaddrinfo", fake("192.168.1.20")):
            assert_local("http://haven-box.local")
        with mock.patch("socket.getaddrinfo", fake("8.8.8.8")):
            with self.assertRaises(NonLocalEndpointError):
                assert_local("http://haven-box.local")


class PipelineTest(unittest.TestCase):
    def test_process_and_case_memory(self):
        o = Orchestrator(use_llm=False)
        r = o.process_session("C001-S04")
        self.assertEqual(r["risk"]["level"], "high")
        self.assertEqual(set(r["timings_ms"]), {"asr", "writer", "verifier", "risk", "outcome"})
        hits = o.memory.ask(get_client("C001"), "哪幾次提到父親")["hits"]
        self.assertTrue(hits and all("爸" in h["text"] for h in hits))

# These tests cover the clinical aids (risk, R quotes, score lines, outcome, Case Memory),
# which are off by default; they run with HAVEN_CLINICAL_AIDS on, as before the flag existed.
from helpers import clinical_aids_on as setUpModule, clinical_aids_restore as tearDownModule  # noqa: E402,F401


if __name__ == "__main__":
    unittest.main()

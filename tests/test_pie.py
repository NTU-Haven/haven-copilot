"""Ticket PIE 01: the PIE template (P client statement, I therapist intervention,
E therapist evaluation, safety restatement), drafted, confirmed and exported."""

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from helpers import ServerCase  # noqa: F401  (also sets HAVEN_LLM=demo)
from test_export import raw
from test_qual import sections_for_signing

from haven import human_fields, store, templates
from haven.agents.writer import SYSTEM_PROMPT, NoteWriter, _rule_based
from haven.llm import OpenAICompatLLM
from haven.transcript import load_transcript

PIE = templates.get("PIE")
SID = "C001-S04"


class FakeChat(BaseHTTPRequestHandler):
    bodies: list[dict] = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeChat.bodies.append(body)
        if "事實查核員" in body["messages"][0]["content"]:
            reply = {"results": [{"id": i, "supported": True} for i in range(60)]}
        else:
            draft = _rule_based(load_transcript(SID), "PIE")
            reply = {k: [{"text": s.text, "evidence": s.evidence} for s in v] for k, v in draft.items()}
            reply["E"] = [{"text": "個案有憂鬱傾向。", "evidence": [1]}]  # a misbehaving model
        data = json.dumps({"choices": [{"message": {"content": json.dumps(reply, ensure_ascii=False)}}]}, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


class PieDefinitionTest(unittest.TestCase):
    def test_definition(self):
        self.assertEqual((PIE.id, PIE.version, PIE.name), ("PIE", 1, "PIE 會談紀錄"))
        self.assertEqual(PIE.keys, ("P", "I", "E", "SAFETY"))
        self.assertEqual([f.label for f in PIE.fields],
                         ["P 個案陳述的問題", "I 心理師的介入", "E 心理師評估", "安全相關敘述（僅原文整理，不評估）"])
        self.assertEqual([f.ai_mode for f in PIE.fields], ["generate", "generate", "human_only", "generate"])
        self.assertEqual([f.optional for f in PIE.fields], [False, False, True, False])
        self.assertEqual([f.attest_empty for f in PIE.fields], [False, False, False, True])
        self.assertIsNone(PIE.risk_field)
        self.assertIsNone(PIE.measures_field)
        e = PIE.fields[2]
        self.assertEqual(e.empty, "未填寫")
        self.assertEqual(e.hint, "可由心理師自行撰寫，也可以留空；不會送給模型。")
        self.assertIn("個案表示", PIE.fields[0].instructions)
        self.assertIn("心理師", PIE.fields[1].instructions)
        self.assertIn("不要替介入命名", PIE.fields[1].instructions)


class PiePromptTest(unittest.TestCase):
    def test_prompt_has_p_i_safety_and_not_e(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeChat)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        llm = OpenAICompatLLM(url=f"http://127.0.0.1:{srv.server_port}", model="qwen3-32b-awq")
        FakeChat.bodies.clear()
        note = NoteWriter(llm).run(load_transcript(SID), "PIE")
        sent = json.dumps(FakeChat.bodies, ensure_ascii=False)
        for f in PIE.generated:
            self.assertIn(f.instructions, sent)
        e = PIE.fields[2]
        for text in (e.label, e.hint, human_fields.PLACEHOLDER):
            self.assertNotIn(text, sent)
        self.assertNotIn('"E"', sent)
        self.assertNotIn("心理師評估", SYSTEM_PROMPT)
        self.assertEqual(note.sections["E"], [])  # what the model put there was dropped


class PieApiTest(ServerCase, unittest.TestCase):

    def pie(self, sid):
        status, r = self.call(f"/api/sessions/{sid}/process?template=PIE", {"discard_edits": True})
        self.assertEqual(status, 200, r)
        return r

    def test_listed_and_not_the_default_yet(self):
        status, r = self.call("/api/templates")
        self.assertEqual(status, 200)
        p = next(t for t in r if t["id"] == "PIE")
        self.assertEqual(p["name"], "PIE 會談紀錄")
        self.assertNotIn("instructions", json.dumps(p, ensure_ascii=False))
        self.assertTrue({"SOAP", "QUAL"} <= {t["id"] for t in r})

    def test_view_order_and_citations_by_speaker(self):
        v = self.pie("C001-S03")
        self.assertEqual(v["template"]["id"], "PIE")
        self.assertEqual(list(v["note"]["sections"]), ["P", "I", "E", "SAFETY"])
        self.assertEqual(store.get_result("C001-S03")["template_id"], "PIE")
        self.assertEqual(v["note"]["sections"]["E"], [])  # optional: starts empty, no placeholder
        tr = load_transcript("C001-S03")
        who = {s.id: s.speaker for s in tr.segments}
        p, i = v["note"]["sections"]["P"], v["note"]["sections"]["I"]
        self.assertTrue(p and i)
        for s in p:
            self.assertTrue(s["evidence"])
            self.assertEqual({who[e] for e in s["evidence"]}, {"client"}, s)
        for s in i:
            self.assertTrue(s["evidence"])
            self.assertEqual({who[e] for e in s["evidence"]}, {"therapist"}, s)

    def test_e_empty_signs_and_exports_as_not_filled(self):
        sid = "C001-S04"
        r = self.pie(sid)
        note = {"template": "PIE", "sections": sections_for_signing(r), "base_revision": r["revision"],
                "not_discussed": ["SAFETY"]}
        self.assertEqual(note["sections"]["E"], [])
        status, v = self.call(f"/api/sessions/{sid}/verify", note)
        self.assertEqual(status, 200, v)
        self.assertTrue(v["verification"]["ready_to_sign"], v["verification"])
        note["base_revision"] = v["revision"]
        status, sig = self.call(f"/api/sessions/{sid}/sign", {"signed_by": "王", "note": note})
        self.assertEqual(status, 200, sig)
        self.assertEqual(store.get_signed_note(sid)["sections"]["E"], [])
        for fmt in ("md", "txt"):
            status, text, _ = raw(self.base, f"/api/sessions/{sid}/export?format={fmt}")
            self.assertEqual(status, 200)
            text = text.decode("utf-8")
            after = text.split("E 心理師評估")[1].split("安全相關敘述")[0]
            self.assertIn("未填寫", after, fmt)

    def test_empty_safety_without_the_statement_is_refused(self):
        sid = "C002-S05"
        r = self.pie(sid)
        self.assertEqual(r["note"]["sections"]["SAFETY"], [], "this test needs an empty safety field")
        note = {"template": "PIE", "sections": sections_for_signing(r), "base_revision": r["revision"]}
        status, body = self.call(f"/api/sessions/{sid}/sign", {"signed_by": "王", "note": note})
        self.assertEqual(status, 409, body)
        self.assertEqual(body["needs_attestation"], ["SAFETY"])
        self.assertIsNone(store.get_signature(sid))

    def test_e_text_is_the_therapists_and_can_be_edited(self):
        sid = "C001-S03"
        r = self.pie(sid)
        sections = sections_for_signing(r, {"E": "個案睡眠與情緒的關聯，待下次討論。"})
        status, v = self.call(f"/api/sessions/{sid}/verify", {"template": "PIE", "sections": sections, "base_revision": r["revision"]})
        self.assertEqual(status, 200, v)
        s = v["note"]["sections"]["E"][0]
        self.assertEqual((s["source"], s["status"]), ("therapist", "supported"))


if __name__ == "__main__":
    unittest.main()

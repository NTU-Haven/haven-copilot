"""Ticket PIE 07: PIE v2 (單次晤談質化紀錄 v2): 晤談內容, 作業與約定, 安全相關敘述 drafted by the
writer; 心理師觀察, 評估與概念化, 後續計畫 the therapist's own. Drafted, confirmed and exported."""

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
            reply["FORMULATION"] = [{"text": "個案有憂鬱傾向。", "evidence": [1]}]  # a misbehaving model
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
        self.assertEqual((PIE.id, PIE.version, PIE.name), ("PIE", 2, "單次晤談質化紀錄 v2"))
        self.assertEqual(PIE.keys, ("CONTENT", "HOMEWORK", "SAFETY", "OBSERVATION", "FORMULATION", "NEXT"))
        self.assertEqual([f.label for f in PIE.fields],
                         ["晤談內容", "作業與約定", "安全相關敘述（僅原文整理，不評估）", "心理師觀察", "評估與概念化", "後續計畫"])
        self.assertEqual([f.ai_mode for f in PIE.fields], ["generate"] * 3 + ["human_only"] * 3)
        self.assertEqual([f.optional for f in PIE.fields], [False, False, False, True, True, False])
        self.assertEqual([f.attest_empty for f in PIE.fields], [False, False, True, False, False, False])
        self.assertEqual([f.empty for f in PIE.fields][3:5], ["未填寫", "未填寫"])
        self.assertIsNone(PIE.risk_field)
        self.assertIsNone(PIE.measures_field)

    def test_instructions(self):
        content, homework = PIE.fields[0].instructions, PIE.fields[1].instructions
        for text in ("依議題", "每個議題只寫一句", "個案陳述 → 心理師處遇 → 個案回應", "不要替介入命名", "不做任何臨床推論", "保留否定語、時間和主詞",
                     "不要一問一答各寫一句", "不用他、她、你、我", "不要在這裡重複"):  # golden eval 2026-12-01 (ticket 06)
            self.assertIn(text, content)
        for text in ("已經談定", "作業", "轉介", "下次會談時間", "個案的回應", "心理師提議", "無異議", "不用他、她、你、我"):
            self.assertIn(text, homework)


class PiePromptTest(unittest.TestCase):
    def test_prompt_has_the_three_ai_fields_and_none_of_the_therapists(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeChat)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        llm = OpenAICompatLLM(url=f"http://127.0.0.1:{srv.server_port}", model="qwen3-32b-awq")
        FakeChat.bodies.clear()
        note = NoteWriter(llm).run(load_transcript(SID), "PIE")
        sent = json.dumps(FakeChat.bodies, ensure_ascii=False)
        for f in PIE.generated:
            self.assertIn(f.instructions, sent)
        for f in PIE.fields:
            if f.ai_mode == "human_only":
                self.assertNotIn(f'"{f.key}"', sent)
                self.assertNotIn(f.hint, sent)
        self.assertNotIn(human_fields.PLACEHOLDER, sent)
        self.assertEqual(note.sections["FORMULATION"], [])  # what the model put there was dropped


class PieApiTest(ServerCase, unittest.TestCase):

    def pie(self, sid):
        status, r = self.call(f"/api/sessions/{sid}/process?template=PIE", {"discard_edits": True})
        self.assertEqual(status, 200, r)
        return r

    def test_listed(self):
        status, r = self.call("/api/templates")
        self.assertEqual(status, 200)
        p = next(t for t in r if t["id"] == "PIE")
        self.assertEqual((p["name"], p["version"]), ("單次晤談質化紀錄 v2", 2))
        self.assertNotIn("instructions", json.dumps(p, ensure_ascii=False))

    def test_view_order_and_citations(self):
        v = self.pie("C001-S03")
        self.assertEqual(v["template"]["id"], "PIE")
        sections = v["note"]["sections"]
        self.assertEqual(list(sections), list(PIE.keys))
        self.assertEqual(store.get_result("C001-S03")["template_id"], "PIE")
        self.assertEqual(store.get_result("C001-S03")["template_version"], 2)
        self.assertEqual(sections["OBSERVATION"], [])  # optional: starts empty, no placeholder
        self.assertEqual(sections["FORMULATION"], [])
        self.assertTrue(human_fields.is_placeholder(sections["NEXT"][0]["text"]))
        who = {s.id: s.speaker for s in load_transcript("C001-S03").segments}
        self.assertTrue(sections["CONTENT"])
        for s in sections["CONTENT"]:  # the client's statement and the therapist's handling, in one sentence
            self.assertEqual({who[e] for e in s["evidence"]}, {"client", "therapist"}, s)
        self.assertTrue(sections["HOMEWORK"], "the demo engine should find the agreed plan")
        for s in sections["HOMEWORK"]:
            self.assertTrue(s["evidence"])
            self.assertIn("therapist", {who[e] for e in s["evidence"]})

    def test_signing_with_the_optional_fields_empty_and_export(self):
        sid = "C001-S04"
        r = self.pie(sid)
        note = {"template": "PIE", "sections": sections_for_signing(r, {"NEXT": "下週續談睡眠作業。"}),
                "base_revision": r["revision"], "not_discussed": ["SAFETY"]}
        self.assertEqual(note["sections"]["OBSERVATION"], [])
        self.assertEqual(note["sections"]["FORMULATION"], [])
        status, v = self.call(f"/api/sessions/{sid}/verify", note)
        self.assertEqual(status, 200, v)
        self.assertTrue(v["verification"]["ready_to_sign"], v["verification"])
        note["base_revision"] = v["revision"]
        status, sig = self.call(f"/api/sessions/{sid}/sign", {"signed_by": "王", "note": note})
        self.assertEqual(status, 200, sig)
        signed = store.get_signed_note(sid)["sections"]
        self.assertEqual((signed["OBSERVATION"], signed["FORMULATION"]), ([], []))
        for fmt in ("md", "txt"):
            status, text, _ = raw(self.base, f"/api/sessions/{sid}/export?format={fmt}")
            self.assertEqual(status, 200)
            text = text.decode("utf-8")
            for label, nxt in (("心理師觀察", "評估與概念化"), ("評估與概念化", "後續計畫")):
                self.assertIn("未填寫", text.split(label)[1].split(nxt)[0], (fmt, label))

    def test_next_placeholder_blocks_signing(self):
        sid = "C001-S04"
        r = self.pie(sid)
        note = {"template": "PIE", "sections": sections_for_signing(r), "base_revision": r["revision"], "not_discussed": ["SAFETY"]}
        status, body = self.call(f"/api/sessions/{sid}/sign", {"signed_by": "王", "note": note})
        self.assertEqual(status, 409, body)
        self.assertIsNone(store.get_signature(sid))

    def test_empty_safety_without_the_statement_is_refused(self):
        sid = "C002-S05"
        r = self.pie(sid)
        self.assertEqual(r["note"]["sections"]["SAFETY"], [], "this test needs an empty safety field")
        note = {"template": "PIE", "sections": sections_for_signing(r, {"NEXT": "下週續談。"}), "base_revision": r["revision"]}
        status, body = self.call(f"/api/sessions/{sid}/sign", {"signed_by": "王", "note": note})
        self.assertEqual(status, 409, body)
        self.assertEqual(body["needs_attestation"], ["SAFETY"])
        self.assertIsNone(store.get_signature(sid))

    def test_therapist_text_is_the_therapists_and_can_be_edited(self):
        sid = "C001-S03"
        r = self.pie(sid)
        sections = sections_for_signing(r, {"FORMULATION": "個案睡眠與情緒的關聯，待下次討論。", "OBSERVATION": "個案語速偏慢。"})
        status, v = self.call(f"/api/sessions/{sid}/verify", {"template": "PIE", "sections": sections, "base_revision": r["revision"]})
        self.assertEqual(status, 200, v)
        for key in ("FORMULATION", "OBSERVATION"):
            s = v["note"]["sections"][key][0]
            self.assertEqual((s["source"], s["status"]), ("therapist", "supported"))


if __name__ == "__main__":
    unittest.main()

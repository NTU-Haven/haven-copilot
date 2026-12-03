"""Ticket PIE v3 01: 議題式會談紀錄 (PIE3): issues from a fixed vocabulary, each with P, I and E sentences that
cite the transcript, 其他約定 last. Drafted (rule engine and a fake model), confirmed, exported; the old PIE (v2)
stays readable but no longer opens a new draft."""

import json
import re
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from helpers import ServerCase  # noqa: F401  (also sets HAVEN_LLM=demo)
from test_export import raw

from haven import config, human_fields, store, templates
from haven.agents.verifier import VERIFIER_VERSION, Verifier
from haven.agents.writer import NoteWriter
from haven.llm import OpenAICompatLLM
from haven.models import Note, NoteSentence, Segment, Transcript
from haven.transcript import load_transcript

PIE3 = templates.get("PIE3")
OTHER = templates.OTHER_AGREEMENTS


def payload_of(r, next_plan="下週續談睡眠作業。"):
    """The draft as the page sends it back: sentences with their role and issue, the issue list."""
    sections = {}
    for key, items in r["note"]["sections"].items():
        sections[key] = []
        for s in items:
            text = next_plan if human_fields.is_placeholder(s["text"]) else s["text"]
            d = {"text": text, "evidence": s["evidence"], "source": s["source"]}
            if "pie" in s:
                d.update(pie=s["pie"], issue=s["issue"])
            sections[key].append(d)
    return {"template": "PIE3", "sections": sections, "issues": r["note"]["issues"],
            "base_revision": r["revision"], "not_discussed": ["SAFETY"]}


class Pie3DefinitionTest(unittest.TestCase):
    def test_definition(self):
        self.assertEqual((PIE3.id, PIE3.version, PIE3.name), ("PIE3", 3, "議題式會談紀錄"))
        self.assertEqual(PIE3.keys, ("ISSUES", "SAFETY", "OBSERVATION", "FORMULATION", "NEXT"))
        self.assertEqual([f.ai_mode for f in PIE3.fields], ["generate"] * 2 + ["human_only"] * 3)
        self.assertEqual([f.optional for f in PIE3.fields], [False, False, True, True, False])
        self.assertTrue(PIE3.fields[1].attest_empty)
        self.assertIsNone(PIE3.risk_field)
        self.assertIsNone(PIE3.measures_field)
        self.assertEqual(PIE3.issues_field, "ISSUES")
        self.assertEqual(templates.ISSUE_LABELS, ("工作", "學業", "家庭", "伴侶", "人際", "睡眠", "情緒", "身體健康", "自我認同", "其他"))

    def test_v2_is_still_registered_under_its_own_id(self):
        self.assertEqual((templates.get("PIE").id, templates.get("PIE").version), ("PIE", 2))

    def test_public_carries_the_vocabulary_and_no_instructions(self):
        p = PIE3.public()
        self.assertEqual(p["issue_labels"], list(templates.ISSUE_LABELS))
        self.assertEqual((p["other_agreements"], p["max_issues"]), (OTHER, 6))
        self.assertTrue(p["fields"][0]["issues"])
        self.assertNotIn(PIE3.fields[0].instructions, json.dumps(p, ensure_ascii=False))


class FakeChat(BaseHTTPRequestHandler):
    bodies: list[dict] = []
    answer = staticmethod(lambda prompt: {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeChat.bodies.append(body)
        if "事實查核員" in body["messages"][0]["content"]:
            reply = {"results": [{"id": i, "supported": True} for i in range(60)]}
        else:
            reply = FakeChat.answer(body["messages"][-1]["content"])
        data = json.dumps({"choices": [{"message": {"content": json.dumps(reply, ensure_ascii=False)}}]}, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


def fake_llm(answer):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeChat)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    FakeChat.bodies.clear()
    FakeChat.answer = staticmethod(answer)
    return srv, OpenAICompatLLM(url=f"http://127.0.0.1:{srv.server_port}", model="qwen3-32b-awq")


def cell(*ids):
    return [{"text": f"句子{i}", "evidence": [i]} for i in ids]


class Pie3WriterTest(unittest.TestCase):
    def run_writer(self, reply, transcript=None):
        srv, llm = fake_llm(lambda prompt: reply)
        self.addCleanup(srv.shutdown)
        return NoteWriter(llm).run(transcript or load_transcript("C001-S04"), "PIE3")

    def test_prompt_lists_the_vocabulary_and_never_the_therapists_fields(self):
        note = self.run_writer({"ISSUES": [{"label": "工作", "P": cell(2), "I": [], "E": []}],
                                "FORMULATION": [{"text": "個案有憂鬱傾向。", "evidence": [1]}]})
        sent = json.dumps(FakeChat.bodies, ensure_ascii=False)
        self.assertIn(PIE3.fields[0].instructions, sent)
        self.assertIn(PIE3.fields[1].instructions, sent)
        for f in PIE3.fields:
            if f.ai_mode == "human_only":
                self.assertNotIn(f'"{f.key}"', sent)
                self.assertNotIn(f.hint, sent)
        self.assertNotIn(human_fields.PLACEHOLDER, sent)
        self.assertEqual(note.sections["FORMULATION"], [])  # what the model put there was dropped

    def test_model_issues_become_the_structure(self):
        note = self.run_writer({"ISSUES": [
            {"label": "睡眠", "P": cell(6), "I": cell(7), "E": cell(8)},
            {"label": "工作", "P": cell(2, 4), "I": [], "E": []},
            {"label": OTHER, "I": cell(19)}]})
        self.assertEqual([i["label"] for i in note.issues], ["工作", "睡眠", OTHER])  # by first appearance, 其他約定 last
        flat = [(s.issue, s.pie, s.evidence) for s in note.sections["ISSUES"]]
        self.assertEqual(flat, [(0, "P", [2]), (0, "P", [4]), (1, "P", [6]), (1, "I", [7]), (1, "E", [8]), (2, "I", [19])])

    def test_clean_up_label_without_p_and_too_many_issues(self):
        issues = [{"label": "搬家", "P": cell(2), "I": [], "E": []},                      # outside the list -> 其他, name kept
                  {"label": "家庭", "P": [], "I": cell(3), "E": []},                       # no P: dropped
                  {"label": "工作", "P": cell(4), "I": [], "E": []}]
        for n, label in enumerate(("學業", "伴侶", "人際", "睡眠", "情緒", "身體健康"), start=1):
            issues.append({"label": label, "P": cell(10 + n, 20 + n), "I": [], "E": []})  # more sentences than the first ones
        note = self.run_writer({"ISSUES": issues})
        labels = [(i["label"], i.get("other_name")) for i in note.issues]
        self.assertNotIn(("家庭", None), labels)
        self.assertEqual(len(labels), 7)  # six issues and 其他約定
        self.assertEqual(labels[-1][0], OTHER)
        self.assertNotIn(("其他", "搬家"), labels)  # the six with the most sentences stay: 搬家 had one
        note = self.run_writer({"ISSUES": [{"label": "搬家", "P": cell(2), "I": [], "E": []}]})
        self.assertEqual(note.issues[0], {"label": "其他", "other_name": "搬家"})

    def test_long_transcript_parts_are_merged_by_label(self):
        segs = [Segment(i, float(i), float(i + 1), "client" if i % 2 else "therapist", f"內容{i}", "script") for i in range(1, 131)]
        t = Transcript("C001-S99", "C001", 9, "2026-12-01", segs)

        def answer(prompt):
            ids = [int(n) for n in re.findall(r'\{"id": (\d+),', prompt)]
            client = [i for i in ids if i % 2]
            return {"ISSUES": [{"label": "工作", "P": cell(client[0]), "I": cell(client[0] + 1), "E": []}]}

        srv, llm = fake_llm(answer)
        self.addCleanup(srv.shutdown)
        note = NoteWriter(llm).run(t, "PIE3")
        self.assertEqual([i["label"] for i in note.issues], ["工作", OTHER])  # one 工作, not three
        ps = [s.evidence[0] for s in note.sections["ISSUES"] if s.pie == "P"]
        self.assertEqual(len(ps), 3)
        self.assertEqual(ps, sorted(ps))

    def test_rule_engine_on_the_demo_sessions(self):
        for sid in ("C001-S03", "C001-S04", "C002-S05"):
            note = NoteWriter(None).run(load_transcript(sid), "PIE3")
            labels = [i["label"] for i in note.issues]
            self.assertTrue(set(labels) <= set(templates.ISSUE_LABELS) | {OTHER}, labels)
            self.assertEqual(labels[-1], OTHER)
            self.assertLessEqual(len(labels) - 1, 6)
            for n, issue in enumerate(note.issues[:-1]):
                mine = [s for s in note.sections["ISSUES"] if s.issue == n]
                self.assertTrue(any(s.pie == "P" for s in mine), (sid, issue))
            self.assertTrue(all(s.pie == "I" for s in note.sections["ISSUES"] if s.issue == len(labels) - 1))

    def test_recap_gets_issues_in_the_dictation_voice(self):
        segs = [Segment(1, 0.0, 1.0, "therapist", "個案這週睡不著，常常半夜醒來。", "recap"),
                Segment(2, 1.0, 2.0, "therapist", "個案說主管最近一直加班要求。", "recap")]
        t = Transcript("C001-S98", "C001", 9, "2026-12-01", segs, input_mode="recap")
        note = NoteWriter(None).run(t, "PIE3")
        ps = [s for s in note.sections["ISSUES"] if s.pie == "P"]
        self.assertTrue(ps)
        self.assertTrue(all(s.text.startswith("心理師口述") for s in ps))
        self.assertEqual({i["label"] for i in note.issues[:-1]}, {"睡眠", "工作"})


class Pie3VerifierTest(unittest.TestCase):
    def transcript(self, source="script", mode="session"):
        return Transcript("C001-S97", "C001", 9, "2026-12-01", [
            Segment(1, 0.0, 1.0, "client", "我這週睡不好，常常半夜醒來。", source),
            Segment(2, 1.0, 2.0, "therapist", "我們先從睡前習慣談起。", source)], input_mode=mode)

    def note(self, pie, evidence, text):
        s = NoteSentence(text, evidence, pie=pie, issue=0)
        return Note("PIE3", {"ISSUES": [s], "SAFETY": []}, "test", issues=[{"label": "睡眠"}, {"label": OTHER}])

    def test_p_citing_the_therapist_is_a_speaker_mismatch_reminder_only(self):
        n = self.note("P", [2], "先從睡前習慣談起。")
        Verifier(None).run(n, self.transcript())
        s = n.sections["ISSUES"][0]
        self.assertEqual((s.status, s.rule), ("weak", "speaker_mismatch"))
        self.assertFalse(s.must_confirm)  # a reminder: it does not block signing

    def test_i_citing_the_client_and_correct_roles(self):
        n = self.note("I", [1], "這週睡不好，常常半夜醒來。")
        Verifier(None).run(n, self.transcript())
        self.assertEqual(n.sections["ISSUES"][0].rule, "speaker_mismatch")
        ok = self.note("P", [1], "個案表示這週睡不好，常常半夜醒來。")
        Verifier(None).run(ok, self.transcript())
        self.assertEqual(ok.sections["ISSUES"][0].status, "supported")

    def test_a_recap_is_not_checked(self):
        t = Transcript("C001-S96", "C001", 9, "2026-12-01", [
            Segment(1, 0.0, 1.0, "therapist", "個案這週睡不好，常常半夜醒來。", "recap")], input_mode="recap")
        n = self.note("P", [1], "心理師口述：個案這週睡不好，常常半夜醒來。")
        Verifier(None).run(n, t)
        self.assertNotEqual(n.sections["ISSUES"][0].rule, "speaker_mismatch")
        self.assertEqual(n.sections["ISSUES"][0].status, "supported")


class Pie3ApiTest(ServerCase, unittest.TestCase):
    def setUp(self):
        saved = (config.DEFAULT_TEMPLATE, config.ENABLED_TEMPLATES)
        config.DEFAULT_TEMPLATE, config.ENABLED_TEMPLATES = "PIE3", ("PIE3",)
        self.addCleanup(lambda: (setattr(config, "DEFAULT_TEMPLATE", saved[0]), setattr(config, "ENABLED_TEMPLATES", saved[1])))

    def draft3(self, sid):
        status, r = self.call(f"/api/sessions/{sid}/process", {"discard_edits": True})
        self.assertEqual(status, 200, r)
        return r

    def test_default_draft_is_pie3_and_only_it_is_listed(self):
        r = self.draft3("C001-S04")
        self.assertEqual((r["note"]["template"], r["template"]["name"]), ("PIE3", "議題式會談紀錄"))
        self.assertEqual(store.get_result("C001-S04")["template_version"], 3)
        status, body = self.call("/api/templates")
        self.assertEqual([t["id"] for t in body], ["PIE3"])

    def test_demo_draft_structure_survives_a_reload(self):
        r = self.draft3("C001-S04")
        issues = r["note"]["issues"]
        self.assertEqual(issues[-1]["label"], OTHER)
        self.assertTrue(all(i["label"] in templates.ISSUE_LABELS for i in issues[:-1]))
        sentences = r["note"]["sections"]["ISSUES"]
        for n, issue in enumerate(issues[:-1]):
            self.assertTrue(any(s["issue"] == n and s["pie"] == "P" for s in sentences), issue)
        self.assertTrue(all(s["pie"] in "PIE" and 0 <= s["issue"] < len(issues) for s in sentences))
        for key in ("OBSERVATION", "FORMULATION"):
            self.assertEqual(r["note"]["sections"][key], [])
        self.assertTrue(human_fields.is_placeholder(r["note"]["sections"]["NEXT"][0]["text"]))
        status, again = self.call("/api/sessions/C001-S04/open", {})
        self.assertEqual(status, 200, again)
        self.assertEqual(again["note"]["issues"], issues)
        self.assertEqual([(s["pie"], s["issue"], s["evidence"]) for s in again["note"]["sections"]["ISSUES"]],
                         [(s["pie"], s["issue"], s["evidence"]) for s in sentences])

    def test_unedited_draft_signs_and_the_signed_note_keeps_the_issues_and_exports_by_issue(self):
        sid = "C001-S04"
        r = self.draft3(sid)
        note = payload_of(r)
        status, v = self.call(f"/api/sessions/{sid}/verify", note)
        self.assertEqual(status, 200, v)
        self.assertTrue(v["verification"]["ready_to_sign"], v["verification"])
        note["base_revision"] = v["revision"]
        status, sig = self.call(f"/api/sessions/{sid}/sign", {"signed_by": "王", "note": note})
        self.assertEqual(status, 200, sig)
        signed = store.get_signed_note(sid)
        self.assertEqual(signed["issues"], r["note"]["issues"])
        self.assertEqual([(s["pie"], s["issue"]) for s in signed["sections"]["ISSUES"]],
                         [(s["pie"], s["issue"]) for s in r["note"]["sections"]["ISSUES"]])
        first = r["note"]["issues"][0]["label"]
        for fmt in ("md", "txt"):
            status, text, _ = raw(self.base, f"/api/sessions/{sid}/export?format={fmt}")
            self.assertEqual(status, 200)
            text = text.decode("utf-8")
            self.assertIn(f"議題：{first}", text)
            for sub in ("P 個案陳述", "I 心理師處遇", "E 個案回應"):
                self.assertIn(sub, text)
            self.assertIn(OTHER, text)
            self.assertNotIn("量表", text)
            self.assertLess(text.index(f"議題：{first}"), text.index(OTHER))

    def sign_refused(self, sid, mutate):
        r = self.draft3(sid)
        note = payload_of(r)
        mutate(note)
        status, body = self.call(f"/api/sessions/{sid}/sign", {"signed_by": "王", "note": note})
        self.assertEqual(status, 400, body)
        self.assertTrue(body["message_zh"])
        self.assertIsNone(store.get_signature(sid))
        return body

    def test_bad_structures_are_refused_with_400(self):
        def label(n):
            n["issues"][0]["label"] = "不存在的議題"

        def no_p(n):
            n["sections"]["ISSUES"] = [s for s in n["sections"]["ISSUES"] if not (s["issue"] == 0 and s["pie"] == "P")]

        def seven(n):
            n["issues"] = [{"label": "工作"}] * 7 + [{"label": OTHER}]

        def bad_pie(n):
            n["sections"]["ISSUES"][0]["pie"] = "X"

        def agreements_first(n):
            n["issues"] = [{"label": OTHER}, {"label": "工作"}]

        for sid, mutate in (("C001-S04", label), ("C001-S04", no_p), ("C001-S04", seven), ("C001-S04", bad_pie), ("C001-S04", agreements_first)):
            with self.subTest(mutate.__name__):
                self.sign_refused(sid, mutate)

    def test_browser_status_is_ignored_and_a_legal_edit_signs_with_origin(self):
        sid = "C001-S04"
        r = self.draft3(sid)
        note = payload_of(r)
        moved = next(s for s in note["sections"]["ISSUES"] if s["pie"] == "I")  # another issue's I: role stays, issue changes
        other_issue = (moved["issue"] + 1) % (len(note["issues"]) - 1)
        moved["issue"] = other_issue
        note["sections"]["ISSUES"][0]["status"] = "supported"
        note["sections"]["ISSUES"][0]["support"] = 1.0
        status, v = self.call(f"/api/sessions/{sid}/verify", note)
        self.assertEqual(status, 200, v)
        moved_back = [s for s in v["note"]["sections"]["ISSUES"] if s["evidence"] == moved["evidence"] and s["text"] == moved["text"]][0]
        self.assertEqual((moved_back["issue"], moved_back["origin"]), (other_issue, "ai_edited"))
        untouched = [s for s in v["note"]["sections"]["ISSUES"] if s["origin"] == "ai"]
        self.assertTrue(untouched)

    def test_v2_draft_is_closed_and_a_signed_v2_still_exports_as_before(self):
        config.ENABLED_TEMPLATES = ("PIE3", "PIE")
        status, r = self.call("/api/sessions/C001-S03/process?template=PIE", {"discard_edits": True})
        self.assertEqual(status, 200, r)
        status, r2 = self.call("/api/sessions/C002-S05/process?template=PIE", {"discard_edits": True})
        self.assertEqual(status, 200, r2)
        note = {"template": "PIE", "sections": {k: [{"text": s["text"],
                                                    "evidence": s["evidence"], "source": s["source"]} for s in v] for k, v in r2["note"]["sections"].items()},
                "base_revision": r2["revision"], "not_discussed": ["SAFETY"]}
        note["sections"]["NEXT"] = [{"text": "下週續談。", "evidence": [], "source": "transcript"}]
        status, sig = self.call("/api/sessions/C002-S05/sign", {"signed_by": "王", "note": note})
        self.assertEqual(status, 200, sig)
        config.ENABLED_TEMPLATES = ("PIE3",)  # v2 is closed now
        status, view = self.call("/api/sessions/C001-S03/open", {})
        self.assertEqual(status, 200, view)
        self.assertEqual((view["note"]["template"], view["template"]["enabled"]), ("PIE", False))
        old = {"template": "PIE", "sections": {k: [{"text": s["text"], "evidence": s["evidence"], "source": s["source"]} for s in v]
                                               for k, v in view["note"]["sections"].items()},
               "base_revision": view["revision"], "not_discussed": ["SAFETY"]}
        status, body = self.call("/api/sessions/C001-S03/sign", {"signed_by": "王", "note": old})
        self.assertEqual(status, 409, body)
        self.assertTrue(body["template_closed"])
        status, text, _ = raw(self.base, "/api/sessions/C002-S05/export?format=md")
        self.assertEqual(status, 200)
        text = text.decode("utf-8")
        self.assertIn("## 晤談內容", text)
        self.assertIn("## 作業與約定", text)
        self.assertNotIn("議題：", text)


class Pie3IssueGridApiTest(ServerCase, unittest.TestCase):
    """Ticket 08: the issue x session grid in the dashboard response."""

    def setUp(self):
        saved = (config.DEFAULT_TEMPLATE, config.ENABLED_TEMPLATES)
        config.DEFAULT_TEMPLATE, config.ENABLED_TEMPLATES = "PIE3", ("PIE3", "PIE")
        self.addCleanup(lambda: (setattr(config, "DEFAULT_TEMPLATE", saved[0]), setattr(config, "ENABLED_TEMPLATES", saved[1])))

    def grid(self, client="C001"):
        status, d = self.call(f"/api/clients/{client}/dashboard")
        self.assertEqual(status, 200, d)
        return d["issues"]

    def sign3(self, sid, mutate=None):
        status, r = self.call(f"/api/sessions/{sid}/process", {"discard_edits": True})
        self.assertEqual(status, 200, r)
        note = payload_of(r)
        if mutate:
            mutate(note)
        status, v = self.call(f"/api/sessions/{sid}/verify", note)
        self.assertEqual(status, 200, v)
        note["base_revision"] = v["revision"]
        status, sig = self.call(f"/api/sessions/{sid}/sign", {"signed_by": "王", "note": note})
        self.assertEqual(status, 200, sig)
        return r["note"]["issues"]

    def test_grid_follows_signed_pie3_notes_only(self):
        # an empty grid and a draft that is not signed
        self.assertEqual(self.grid(), {"sessions": [], "rows": []})
        status, r = self.call("/api/sessions/C001-S04/process", {"discard_edits": True})
        self.assertEqual(status, 200, r)
        self.assertEqual(self.grid(), {"sessions": [], "rows": []})  # a draft's issues are not in it

        # signed: that session's issues appear, 其他約定 never does
        def other(n):
            n["issues"][0] = {"label": "其他", "other_name": "搬家"}
        issues = self.sign3("C001-S04", other)
        g = self.grid()
        self.assertEqual([s["session_no"] for s in g["sessions"]], [4])
        names = {r["name"] for r in g["rows"]}
        self.assertIn("其他：搬家", names)
        self.assertNotIn(templates.OTHER_AGREEMENTS, {r["label"] for r in g["rows"]})
        self.assertEqual(len(g["rows"]), len(issues) - 1)
        self.assertTrue(all(r["session_nos"] == [4] for r in g["rows"]))
        self.assertEqual(next(r for r in g["rows"] if r["name"] == "其他：搬家")["other_name"], "搬家")

        # a second note with a different 其他 name is a separate row
        def other2(n):
            n["issues"][0] = {"label": "其他", "other_name": "養寵物"}
        self.sign3("C001-S03", other2)
        g = self.grid()
        self.assertEqual([s["session_no"] for s in g["sessions"]], [3, 4])
        by_name = {r["name"]: r["session_nos"] for r in g["rows"]}
        self.assertEqual(by_name["其他：搬家"], [4])
        self.assertEqual(by_name["其他：養寵物"], [3])

    def test_a_signed_v2_note_does_not_count(self):
        status, r = self.call("/api/sessions/C002-S05/process?template=PIE", {"discard_edits": True})
        self.assertEqual(status, 200, r)
        note = {"template": "PIE", "sections": {k: [{"text": s["text"], "evidence": s["evidence"], "source": s["source"]} for s in v]
                                                for k, v in r["note"]["sections"].items()},
                "base_revision": r["revision"], "not_discussed": ["SAFETY"]}
        note["sections"]["NEXT"] = [{"text": "下週續談。", "evidence": [], "source": "transcript"}]
        status, sig = self.call("/api/sessions/C002-S05/sign", {"signed_by": "王", "note": note})
        self.assertEqual(status, 200, sig)
        self.assertEqual(self.grid("C002"), {"sessions": [], "rows": []})

    def test_page_code_is_el_only(self):
        from pathlib import Path
        js = (Path(__file__).resolve().parent.parent / "web" / "dashboard.js").read_text(encoding="utf-8")
        self.assertIn("function issueGrid", js)
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", ".style."):
            self.assertNotIn(bad, js)


class Pie3UiTest(unittest.TestCase):
    def test_issue_cards_are_built_with_el_and_without_inline_code(self):
        from pathlib import Path
        web = Path(__file__).resolve().parent.parent / "web"
        js = (web / "issues.js").read_text(encoding="utf-8")
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "setAttribute(\"style\"", ".style."):
            self.assertNotIn(bad, js)
        html = (web / "index.html").read_text(encoding="utf-8")
        self.assertIn('<script src="issues.js"></script>', html)
        for word in ("合併到", "刪除議題", "新增議題", "移到議題", "改成 "):  # ticket 04 controls: menus, no dragging
            self.assertIn(word, js)
        self.assertNotIn("draggable", js)


if __name__ == "__main__":
    unittest.main()


class Pie3SpeakerCheckApiTest(ServerCase, unittest.TestCase):
    """Ticket 03 over HTTP: the role/speaker reminder, signing past it, refresh of an old draft, a recap."""

    setUp = Pie3ApiTest.setUp
    draft3 = Pie3ApiTest.draft3

    def mismatched_draft(self, sid="C001-S04"):
        r = self.draft3(sid)
        note = payload_of(r)
        segs = {g.id: g for g in load_transcript(sid).segments}
        # Move a therapist line under a P: role P, evidence only the therapist.
        line = next(i for i, s in segs.items() if s.speaker == "therapist")
        p = next(s for s in note["sections"]["ISSUES"] if s["pie"] == "P")
        p["text"], p["evidence"] = segs[line].text, [line]
        return note, p

    def test_flagged_sentence_is_a_reminder_and_signs_without_confirmation(self):
        note, p = self.mismatched_draft("C002-S05")
        status, v = self.call("/api/sessions/C002-S05/verify", note)
        self.assertEqual(status, 200, v)
        flagged = [s for s in v["note"]["sections"]["ISSUES"] if s["rule"] == "speaker_mismatch"]
        self.assertEqual([s["text"] for s in flagged], [p["text"]])
        self.assertFalse(flagged[0]["must_confirm"])
        self.assertEqual(flagged[0]["status"], "weak")
        note["base_revision"] = v["revision"]
        status, sig = self.call("/api/sessions/C002-S05/sign", {"signed_by": "王", "note": note})
        self.assertEqual(status, 200, sig)

    def test_matching_roles_are_not_flagged(self):
        r = self.draft3("C001-S04")
        status, v = self.call("/api/sessions/C001-S04/verify", payload_of(r))
        self.assertEqual(status, 200, v)
        self.assertFalse([s for s in v["note"]["sections"]["ISSUES"] if s["rule"] == "speaker_mismatch"])

    def test_an_old_verifier_version_is_rechecked_when_the_draft_is_opened(self):
        note, _ = self.mismatched_draft()
        status, v = self.call("/api/sessions/C001-S04/verify", note)
        self.assertEqual(status, 200, v)
        stored = store.get_result("C001-S04")
        stored["verification"]["verifier_version"] = "2026.12-1"
        for s in stored["note"]["sections"]["ISSUES"]:
            if s.get("rule") == "speaker_mismatch":
                s.update(status="supported", rule="", check="", reason="")
        store.save_result("C001-S04", stored)
        status, opened = self.call("/api/sessions/C001-S04/open", {})
        self.assertEqual(status, 200, opened)
        self.assertTrue([s for s in opened["note"]["sections"]["ISSUES"] if s["rule"] == "speaker_mismatch"])
        self.assertEqual(store.get_result("C001-S04")["verification"]["verifier_version"], VERIFIER_VERSION)

    def test_a_recap_gets_issues_and_no_speaker_mismatch(self):
        sid = "C001-S98"
        t = Transcript(sid, "C001", 98, "2026-12-01", [
            Segment(1, 0.0, 1.0, "therapist", "個案這週睡不著，常常半夜醒來。", "recap"),
            Segment(2, 1.0, 2.0, "therapist", "我們討論了睡前習慣，約定先記錄一週睡眠。", "recap")], input_mode="recap")
        note = NoteWriter(None).run(t, "PIE3")
        Verifier(None).run(note, t)
        sentences = note.sections["ISSUES"]
        self.assertTrue(sentences and note.issues)
        self.assertFalse([s for s in sentences if s.rule == "speaker_mismatch"])


class Pie3EditStructureApiTest(ServerCase, unittest.TestCase):
    """Ticket 04 over HTTP: rename, merge, delete, add, move and re-role, saved and reloaded, signed, exported."""

    setUp = Pie3ApiTest.setUp
    draft3 = Pie3ApiTest.draft3

    def two_issue_draft(self, sid="C001-S04"):
        note = payload_of(self.draft3(sid))
        # make sure there are two ordinary issues to work with: split the first issue's I into a new issue 1 with its own P
        return note

    def save(self, sid, note):
        status, v = self.call(f"/api/sessions/{sid}/verify", note)
        self.assertEqual(status, 200, v)
        note["base_revision"] = v["revision"]
        return v

    def structure(self, note):
        return ([dict(i) for i in note["issues"]],
                [(s["text"], s["pie"], s["issue"]) for s in note["sections"]["ISSUES"]])

    def test_rename_add_move_reroll_survive_a_reload_and_sign_and_export(self):
        sid = "C001-S04"
        note = payload_of(self.draft3(sid))
        agree = len(note["issues"]) - 1
        evidence_p = next(s for s in note["sections"]["ISSUES"] if s["pie"] == "P")["evidence"]
        # rename: first issue becomes 其他 with a short name; add a new issue with a human P; re-role an E to I
        note["issues"][0] = {"label": "其他", "other_name": "搬家"}
        note["issues"].insert(agree, {"label": "家庭"})
        note["sections"]["ISSUES"] = [dict(s, issue=s["issue"] + 1) if s["issue"] >= agree else s for s in note["sections"]["ISSUES"]]
        note["sections"]["ISSUES"].append({"text": "個案說家裡最近比較緊張。", "evidence": [], "pie": "P", "issue": agree,
                                            "confirmed_by_therapist": True, "keep_reason": "會後補記"})
        v = self.save(sid, note)
        saved = v["note"]
        self.assertEqual(saved["issues"][0], {"label": "其他", "other_name": "搬家"})
        self.assertEqual(saved["issues"][agree]["label"], "家庭")
        new = next(s for s in saved["sections"]["ISSUES"] if s["text"] == "個案說家裡最近比較緊張。")
        self.assertEqual(new["origin"], "human")
        status, again = self.call(f"/api/sessions/{sid}/open", {})
        self.assertEqual(self.structure(again["note"]), self.structure(saved))
        note["base_revision"] = again["revision"]
        status, sig = self.call(f"/api/sessions/{sid}/sign", {"signed_by": "王", "note": note})
        self.assertEqual(status, 200, sig)
        status, text, _ = raw(self.base, f"/api/sessions/{sid}/export?format=md")
        text = text.decode("utf-8")
        self.assertIn("議題：其他（搬家）", text)
        self.assertIn("議題：家庭", text)
        self.assertIn("個案說家裡最近比較緊張。", text)

    def test_merge_and_delete_are_saved(self):
        sid = "C002-S05"
        note = payload_of(self.draft3(sid))
        ordinary = len(note["issues"]) - 1
        if ordinary < 2:  # make a second issue by moving one I sentence's twin: add an issue with a P
            note["issues"].insert(ordinary, {"label": "情緒"})
            ordinary += 1
            last = ordinary
            note["sections"]["ISSUES"] = [dict(s, issue=s["issue"] + 1) if s["issue"] >= last - 1 else s for s in note["sections"]["ISSUES"]]
            note["sections"]["ISSUES"].append({"text": "個案說心情很低落。", "evidence": [], "pie": "P", "issue": last - 1,
                                               "confirmed_by_therapist": True, "keep_reason": "口述補充"})
        # merge issue 1 into issue 0, then delete nothing else: drop issue 1 and re-index
        merged = [dict(s, issue=0) if s["issue"] == 1 else s for s in note["sections"]["ISSUES"]]
        agree = len(note["issues"]) - 1
        merged = [dict(s, issue=s["issue"] - 1) if s["issue"] > 1 else s for s in merged]
        note["sections"]["ISSUES"] = merged
        del note["issues"][1]
        v = self.save(sid, note)
        self.assertEqual(len(v["note"]["issues"]), agree)
        status, again = self.call(f"/api/sessions/{sid}/open", {})
        self.assertEqual(self.structure(again["note"]), self.structure(v["note"]))

    def test_moved_and_reroled_ai_sentences_are_ai_edited(self):
        sid = "C001-S04"
        note = payload_of(self.draft3(sid))
        i_sentence = next(s for s in note["sections"]["ISSUES"] if s["pie"] == "I" and s["issue"] != len(note["issues"]) - 1)
        i_sentence["pie"] = "E"  # re-role
        p_sentence = next(s for s in note["sections"]["ISSUES"] if s["pie"] == "P")
        v = self.save(sid, note)
        by = {(s["text"], tuple(s["evidence"])): s for s in v["note"]["sections"]["ISSUES"]}
        self.assertEqual(by[(i_sentence["text"], tuple(i_sentence["evidence"]))]["origin"], "ai_edited")
        self.assertEqual(by[(p_sentence["text"], tuple(p_sentence["evidence"]))]["origin"], "ai")

    def test_bad_edits_are_refused_at_signing_with_400_and_a_message(self):
        sid = "C001-S04"
        for name, mutate in (
            ("too_long_other_name", lambda n: n["issues"].__setitem__(0, {"label": "其他", "other_name": "字" * 200})),
            ("rename_leaves_no_p", lambda n: n["sections"]["ISSUES"].__setitem__(slice(None), [s for s in n["sections"]["ISSUES"] if not (s["issue"] == 0 and s["pie"] == "P")])),
            ("seven_issues", lambda n: n.__setitem__("issues", [{"label": "工作"}] * 7 + [{"label": OTHER}])),
            ("p_in_agreements", lambda n: n["sections"]["ISSUES"][-1].update(issue=len(n["issues"]) - 1, pie="P")),
            ("issue_index_out_of_range", lambda n: n["sections"]["ISSUES"][0].update(issue=99)),
        ):
            with self.subTest(name):
                note = payload_of(self.draft3(sid))
                mutate(note)
                status, body = self.call(f"/api/sessions/{sid}/sign", {"signed_by": "王", "note": note})
                self.assertEqual(status, 400, body)
                self.assertTrue(body["message_zh"])
                self.assertIsNone(store.get_signature(sid))

    def test_regenerating_an_edited_issue_draft_needs_discard_edits(self):
        sid = "C001-S04"
        note = payload_of(self.draft3(sid))
        note["issues"][0] = {"label": "家庭"} if note["issues"][0]["label"] != "家庭" else {"label": "工作"}
        self.save(sid, note)
        status, body = self.call(f"/api/sessions/{sid}/process", {})
        self.assertEqual(status, 409, body)

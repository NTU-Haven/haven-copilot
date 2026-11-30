"""UX round 2, ticket 03: the page's 需優先核對 set (web/app.js needsPriority) agrees with the
server's signing.blocking_sentences for the same draft, minus sentences edited since the last
check (those exist only in the browser). The browser's functions are run with node on what
the server returned; the server's set is what a sign request is refused for. Simulated data."""

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from helpers import ServerCase
from test_regenerate import LINES

from haven import bulk_keep, store

JS = (Path(__file__).resolve().parent.parent / "web" / "app.js").read_text(encoding="utf-8")
NODE = shutil.which("node")


def js_function(name: str) -> str:
    m = re.search(rf"^function {name}\(s\) \{{.*?^\}}", JS, re.S | re.M)
    assert m, name
    return m.group(0)


def browser_priority(sentences: list[dict]) -> list[str]:
    """Texts the page counts as 需優先核對, with the page's own functions."""
    script = "\n".join([
        "const confirmed = new Set();",
        js_function("isDirty"), js_function("isBlocking"), js_function("needsPriority"),
        "const sentences = JSON.parse(require('fs').readFileSync(0, 'utf8'));",
        "sentences.forEach((s, i) => { s.key = i; s.verifiedText = s.text; if (s.confirmed_by_therapist) confirmed.add(i); });",
        "process.stdout.write(JSON.stringify(sentences.filter(needsPriority).map((s) => s.text)));",
    ])
    out = subprocess.run([NODE, "-e", script], input=json.dumps(sentences, ensure_ascii=False), capture_output=True,
                         text=True, encoding="utf-8", check=True)
    return json.loads(out.stdout)


def browser_pending(sentences: list[dict]) -> tuple[int, int]:
    """(sentences counted one by one, 1 if the guessed speakers are a place), with the page's functions."""
    reason = re.search(r'const SPEAKER_GUESSED_REASON = "([^"]+)";', JS).group(1)
    script = "\n".join([
        "const confirmed = new Set();",
        f"const SPEAKER_GUESSED_REASON = {json.dumps(reason, ensure_ascii=False)};",
        'const session = { input_mode: "session" };',
        js_function("isDirty"), js_function("isBlocking"), js_function("needsPriority"), js_function("speakerHeld"),
        "const sentences = JSON.parse(require('fs').readFileSync(0, 'utf8'));",
        "sentences.forEach((s, i) => { s.key = i; s.verifiedText = s.text; if (s.confirmed_by_therapist) confirmed.add(i); });",
        "const own = sentences.filter((s) => needsPriority(s) && !speakerHeld(s)).length;",
        "process.stdout.write(JSON.stringify([own, sentences.some(speakerHeld) ? 1 : 0]));",
    ])
    out = subprocess.run([NODE, "-e", script], input=json.dumps(sentences, ensure_ascii=False), capture_output=True,
                         text=True, encoding="utf-8", check=True)
    return tuple(json.loads(out.stdout))


def js_named(name: str) -> str:
    m = re.search(rf"^function {name}\(\) \{{.*?^\}}", JS, re.S | re.M)
    assert m, name
    return m.group(0)


def browser_exceptions(sentences: list[dict]) -> dict:
    """The sign-off summary's numbers (Design A ticket 11), with the page's own functions."""
    script = "\n".join([
        "const confirmed = new Set(); const keepReasons = new Map();",
        "let sentences = {};",
        js_function("isDirty"), js_named("allSentences"), js_named("flaggedSentences"), js_named("keptFlagged"),
        "const rows = JSON.parse(require('fs').readFileSync(0, 'utf8'));",
        "rows.forEach((s, i) => { s.key = i; s.verifiedText = s.text; if (s.confirmed_by_therapist) { confirmed.add(i); if (s.keep_reason) keepReasons.set(i, s.keep_reason); } });",
        "sentences = { all: rows };",
        "const kept = keptFlagged();",
        "process.stdout.write(JSON.stringify({ kept: kept.length, kept_no_basis: kept.filter((s) => !(keepReasons.get(s.key) || '').trim()).length }));",
    ])
    out = subprocess.run([NODE, "-e", script], input=json.dumps(sentences, ensure_ascii=False), capture_output=True,
                         text=True, encoding="utf-8", check=True)
    return json.loads(out.stdout)


@unittest.skipUnless(NODE, "node is needed to run the page's own functions")
class PriorityParityTest(ServerCase, unittest.TestCase):

    def test_page_and_server_block_the_same_sentences(self):
        sid = "C001-S71"
        self.data.add_session(sid, LINES, session_no=71, source="model")
        _, view = self.call(f"/api/sessions/{sid}/open", {})
        sections = {k: [{"text": s["text"], "evidence": s["evidence"], "source": s["source"]} for s in v]
                    for k, v in view["note"]["sections"].items()}
        first = next(iter(sections))
        sections[first] += [
            {"text": "個案表示與母親關係良好，最近常一起出遊。", "evidence": [1], "source": "transcript"},  # made up: unsupported
            {"text": "個案表示與哥哥每天通電話。", "evidence": [3], "source": "transcript", "confirmed_by_therapist": True},  # kept
            {"text": "心理師觀察到個案說話時不斷搓手。", "evidence": [], "source": "transcript"},  # no citation
            {"text": "心理師觀察到個案進門時眼眶泛紅。", "evidence": [], "source": "transcript",
             "confirmed_by_therapist": True, "keep_reason": "會談中觀察到的非語言行為"},  # kept with a basis
        ]
        status, checked = self.call(f"/api/sessions/{sid}/verify", {"template": view["note"]["template"], "sections": sections,
                                                                   "base_revision": view["revision"]})
        self.assertEqual(status, 200, checked)
        page = [dict(s, _section=k) for k, v in checked["note"]["sections"].items() for s in v]
        # Design A tickets 06 and 09: the server's count for the saved draft is the page's count;
        # sentences held only for a guessed speaker are one place, not one each.
        status, view = self.call(f"/api/sessions/{sid}/open", {})
        own, speakers = browser_pending(page)
        self.assertEqual(speakers, 1)  # the case has guessed speakers
        self.assertEqual(view["pending"]["sentences"], own)
        self.assertEqual(view["pending"]["speakers"], speakers)
        self.assertEqual(view["pending"]["count"], own + speakers + view["pending"]["review"] + view["pending"]["risk"])

        def sign(rows):
            return self.call(f"/api/sessions/{sid}/sign", {"note": {"template": view["note"]["template"], "sections": {
                k: [{"text": s["text"], "evidence": s["evidence"], "source": s["source"],
                     "confirmed_by_therapist": s.get("confirmed_by_therapist", False), "keep_reason": s.get("keep_reason", "")}
                    for s in rows if s["_section"] == k] for k in checked["note"]["sections"]}}, "signed_by": "王心理師"})
        # Ticket 09 (enforced on the server too): signing waits while the guessed speakers are open.
        status, refused = sign(page)
        self.assertEqual(status, 409, refused)
        self.assertEqual(refused["needs_speakers"], view["pending"]["speaker_sentences"])
        # Keep those sentences (the page's 一次保留): then the page and the server block the same ones.
        for s in page:
            if bulk_keep.eligible(s):
                s["confirmed_by_therapist"] = True
        status, refused = sign(page)
        self.assertEqual(status, 409, refused)
        server = sorted(refused["blocking"])
        self.assertTrue(server)  # the case is not trivial
        self.assertEqual(sorted(browser_priority(page)), server)
        self.assertIsNone(store.get_signature(sid))

    def test_sign_off_summary_counts_what_the_server_counts(self):
        # Design A ticket 11: 「您保留了 N 句被標出的句子（M 句未寫依據）」 is the server's count too.
        sid = "C001-S74"
        self.data.add_session(sid, LINES, session_no=74, source="model")
        _, view = self.call(f"/api/sessions/{sid}/open", {})
        sections = {k: [{"text": s["text"], "evidence": s["evidence"], "source": s["source"]} for s in v]
                    for k, v in view["note"]["sections"].items()}
        first = next(iter(sections))
        sections[first] += [
            {"text": "個案表示與哥哥每天通電話。", "evidence": [3], "source": "transcript", "confirmed_by_therapist": True},
            {"text": "心理師觀察到個案進門時眼眶泛紅。", "evidence": [], "source": "transcript",
             "confirmed_by_therapist": True, "keep_reason": "會談中觀察到的非語言行為"},
            {"text": "心理師觀察到個案說話時不斷搓手。", "evidence": [], "source": "transcript", "confirmed_by_therapist": True},
        ]
        status, checked = self.call(f"/api/sessions/{sid}/verify", {"template": view["note"]["template"], "sections": sections,
                                                                   "base_revision": view["revision"]})
        self.assertEqual(status, 200, checked)
        _, view = self.call(f"/api/sessions/{sid}/open", {})
        page = [s for v in view["note"]["sections"].values() for s in v]
        server = view["exceptions"]
        self.assertGreaterEqual(server["kept"], 2)  # the case is not trivial
        self.assertGreaterEqual(server["kept_no_basis"], 1)
        self.assertLess(server["kept_no_basis"], server["kept"])
        self.assertEqual(browser_exceptions(page), server)

    def test_edited_sentences_count_only_in_the_browser(self):
        s = {"text": "改過的句子。", "evidence": [1], "status": "supported", "source": "transcript"}
        script_input = [dict(s)]
        self.assertEqual(browser_priority(script_input), [])
        # the browser's own state: the words differ from the last checked ones
        edited = dict(s, text="改過的句子，還沒查核。")
        script = "\n".join([
            "const confirmed = new Set();",
            js_function("isDirty"), js_function("isBlocking"), js_function("needsPriority"),
            f"const s = {json.dumps(dict(edited, verifiedText=s['text'], key=0), ensure_ascii=False)};",
            "process.stdout.write(String(needsPriority(s)));",
        ])
        out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, encoding="utf-8", check=True)
        self.assertEqual(out.stdout, "true")


if __name__ == "__main__":
    unittest.main()

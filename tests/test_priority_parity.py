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

from haven import store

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
        page = [dict(s) for v in checked["note"]["sections"].values() for s in v]
        status, refused = self.call(f"/api/sessions/{sid}/sign", {"note": {"template": view["note"]["template"], "sections": {
            k: [{"text": s["text"], "evidence": s["evidence"], "source": s["source"],
                 "confirmed_by_therapist": s.get("confirmed_by_therapist", False), "keep_reason": s.get("keep_reason", "")} for s in v]
            for k, v in checked["note"]["sections"].items()}}, "signed_by": "王心理師"})
        self.assertEqual(status, 409, refused)
        server = sorted(refused["blocking"])
        self.assertTrue(server)  # the case is not trivial
        self.assertEqual(sorted(browser_priority(page)), server)
        self.assertIsNone(store.get_signature(sid))
        # Design A ticket 06: the server's count for the saved draft is the page's count.
        status, view = self.call(f"/api/sessions/{sid}/open", {})
        self.assertEqual(view["pending"]["sentences"], len(browser_priority(page)))
        self.assertEqual(view["pending"]["count"], len(browser_priority(page)) + view["pending"]["review"] + view["pending"]["risk"])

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

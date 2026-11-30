"""Design A ticket 10: the therapist's 「本次會談未談及」 for an empty 安全相關敘述 (DESIGN.md §6.4).

The system never says "not discussed" by itself. An empty QUAL 安全相關敘述 is one place to
handle until the therapist writes in it or states it was not discussed; the server keeps the
statement only for a field that is empty, re-checks it on signing, files it with the signed
note and the audit log (ids only) and prints it in the export. With the clinical aids off the
page and the API carry no detection; on, the grey hint is never counted. Simulated data."""

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from helpers import ServerCase
from test_export import raw
from test_qual import sections_for_signing

from haven import attestation, config, signing, store

JS = (Path(__file__).resolve().parent.parent / "web" / "app.js").read_text(encoding="utf-8")
NODE = shutil.which("node")
STATEMENT = "心理師確認本次會談未談及安全相關內容"


class AttestationApiTest(ServerCase, unittest.TestCase):

    def qual(self, sid):
        status, r = self.call(f"/api/sessions/{sid}/process?template=QUAL", {"discard_edits": True})
        self.assertEqual(status, 200, r)
        self.assertEqual(r["note"]["sections"]["SAFETY"], [], "this test needs an empty 安全相關敘述")
        return r

    def note(self, r, **extra):
        return dict({"template": "QUAL", "sections": sections_for_signing(r, {"NEXT": "下週回診追蹤睡眠紀錄。"}),
                     "base_revision": r["revision"]}, **extra)

    def test_empty_field_is_one_place_until_stated(self):
        r = self.qual("C002-S05")
        self.assertEqual(r["pending"]["attest"], 1)
        status, v = self.call("/api/sessions/C002-S05/verify", self.note(r, not_discussed=["SAFETY"]))
        self.assertEqual(status, 200, v)
        self.assertIn("SAFETY", v["attestations"])
        self.assertTrue(v["attestations"]["SAFETY"]["at"])
        _, view = self.call("/api/sessions/C002-S05/open", {})
        self.assertEqual(view["pending"]["attest"], 0)
        self.assertEqual([x for x in store.audit_rows("not_discussed_stated") if "C002-S05" in x["detail"]][0]["detail"], "C002-S05 SAFETY")

    def test_a_sentence_in_the_field_drops_the_statement(self):
        r = self.qual("C002-S05")
        note = self.note(r, not_discussed=["SAFETY"])
        note["sections"]["SAFETY"] = [{"text": "個案表示沒有傷害自己的想法。", "evidence": [1], "source": "transcript"}]
        status, v = self.call("/api/sessions/C002-S05/verify", note)
        self.assertEqual(status, 200, v)
        self.assertEqual(v["attestations"], {})

    def test_signing_refuses_until_stated_and_files_the_statement(self):
        sid = "C001-S03"
        r = self.qual(sid)
        note = self.note(r)
        status, body = self.call(f"/api/sessions/{sid}/sign", {"signed_by": "王心理師", "note": note})
        self.assertEqual(status, 409, body)
        self.assertEqual(body["needs_attestation"], ["SAFETY"])
        self.assertIsNone(store.get_signature(sid))
        note["not_discussed"] = ["SAFETY"]  # the browser's word, checked against the signed note itself
        status, sig = self.call(f"/api/sessions/{sid}/sign", {"signed_by": "王心理師", "note": note})
        self.assertEqual(status, 200, sig)
        signed = store.get_signed_note(sid)
        stated = signed["attestations"]["SAFETY"]
        self.assertEqual((stated["statement"], stated["by"]), (STATEMENT, "王心理師"))
        self.assertTrue(stated["at"])
        self.assertEqual([x["detail"] for x in store.audit_rows("not_discussed_signed") if sid in x["detail"]], [f"{sid} SAFETY"])
        for fmt in ("md", "txt"):
            status, text, _ = raw(self.base, f"/api/sessions/{sid}/export?format={fmt}")
            self.assertEqual(status, 200)
            text = text.decode("utf-8")
            after = text.split("安全相關敘述")[1].split("心理師評估與概念化")[0]
            self.assertIn(STATEMENT, after, fmt)
            self.assertNotIn("（無）", after, fmt)
        _, view = self.call(f"/api/sessions/{sid}/open", {})
        self.assertIn("SAFETY", view["attestations"])

    def test_aids_off_no_detection_and_on_the_hint_is_not_counted(self):
        saved = config.CLINICAL_AIDS
        try:
            config.CLINICAL_AIDS = False
            _, off = self.call("/api/sessions/C001-S04/process?template=QUAL", {"discard_edits": True})
            self.assertIsNone(off["risk"])
            self.assertEqual(off["risk_uncovered"], [])
            self.assertNotIn("flags", json.dumps(off.get("risk") or {}))
            config.CLINICAL_AIDS = True
            _, on = self.call("/api/sessions/C001-S04/process?template=QUAL", {"discard_edits": True})
            self.assertTrue(on["risk"]["flags"])  # what the grey 提示（臨床輔助） points at
            p = on["pending"]
            self.assertEqual(p["count"], p["sentences"] + p["speakers"] + p["review"] + p["risk"] + p["attest"])  # no hint term
        finally:
            config.CLINICAL_AIDS = saved


class AttestationUnitTest(unittest.TestCase):
    def test_pending_counts_the_empty_field_once(self):
        note = {"template": "QUAL", "sections": {"TOPIC": [{"text": "a", "status": "supported"}], "SAFETY": []}}
        self.assertEqual(signing.pending(note, "editing")["attest"], 1)
        self.assertEqual(signing.pending(note, "editing", attestations={"SAFETY": {"by": "", "at": "x"}})["attest"], 0)
        self.assertEqual(signing.pending(dict(note, template="SOAP"), "editing")["attest"], 0)  # only QUAL's field asks
        self.assertEqual(attestation.fields("QUAL"), ["SAFETY"])


def js_fn(name):
    m = re.search(rf"^function {name}\(.*?^\}}", JS, re.S | re.M)
    assert m, name
    return m.group(0)


@unittest.skipUnless(NODE, "node is needed to run the page's own functions")
class AttestationParityTest(unittest.TestCase):
    """The page's needsAttestation agrees with the server's attestation.missing."""

    def page(self, sections, attested_keys):
        script = "\n".join([
            "const session = { signed: false };",
            "const fields = { SAFETY: { attest_empty: true }, TOPIC: {} };",
            "function templateField(k) { return fields[k]; }",
            f"const sentences = {json.dumps(sections, ensure_ascii=False)};",
            f"const attested = new Set({json.dumps(attested_keys)});",
            js_fn("attestField"), js_fn("fieldEmpty"), js_fn("needsAttestation"),
            "process.stdout.write(JSON.stringify(Object.keys(sentences).filter(needsAttestation)));",
        ])
        out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, encoding="utf-8", check=True)
        return json.loads(out.stdout)

    def test_same_answer_as_the_server(self):
        cases = [({"TOPIC": [{"text": "a"}], "SAFETY": []}, []),
                 ({"TOPIC": [{"text": "a"}], "SAFETY": []}, ["SAFETY"]),
                 ({"TOPIC": [], "SAFETY": [{"text": "個案表示沒有。"}]}, []),
                 ({"TOPIC": [], "SAFETY": [{"text": "  "}]}, [])]
        for sections, keys in cases:
            server = attestation.missing({"template": "QUAL", "sections": sections}, {k: {} for k in keys})
            self.assertEqual(self.page(sections, keys), server, (sections, keys))


if __name__ == "__main__":
    unittest.main()

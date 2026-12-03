"""UX3 ticket 09: questionnaires live in the side drawer, with an entry in the status line."""
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"
APP = (WEB / "app.js").read_text(encoding="utf-8")
AS = (WEB / "assessments.js").read_text(encoding="utf-8")
DASH = (WEB / "dashboard.js").read_text(encoding="utf-8")


def body(src, name):
    return src.split(f"function {name}(")[1].split("\n}")[0]


class UxRound3SourceTest(unittest.TestCase):
    def test_entry_is_in_the_status_line_for_draft_and_signed(self):
        status = body(APP, "renderStatusLine")
        self.assertIn("scaleEntry()", status)
        self.assertIn("scaleEntryText()", status)  # part of the redraw signature
        self.assertLess(status.index("session.signed"), status.index("scaleEntry()"))  # not inside the draft-only branch
        text = body(AS, "scaleEntryText")
        self.assertIn("BSRS-5 ${b.data.total}", text)
        self.assertIn("心理師評估 ${c ? \"已填\" : \"未填\"}", text)

    def test_entry_has_no_band_and_no_colour(self):
        entry = body(AS, "scaleEntryText") + body(AS, "scaleEntry")
        self.assertNotIn("band", entry)
        self.assertNotRegex(entry, r"class: \"[^\"]*(good|bad|warn|accent|band)")
        self.assertIn("data-drawer-kind\": \"assessments\"", body(AS, "scaleEntry"))

    def test_card_is_gone_and_drawer_draws_the_questionnaires(self):
        self.assertNotIn("assessments-card", AS + APP + DASH)
        self.assertNotIn("main.append(card)", AS)
        dec = body(AS, "decorateAssessments")
        self.assertIn('kind: "assessments"', dec)
        self.assertIn("drawerSpecs.assessments = spec", dec)
        self.assertIn("選填，不會簽入紀錄，也不會出現在匯出檔裡", AS)

    def test_switching_kind_swaps_the_content(self):
        self.assertIn("setDrawerContent(spec)", body(APP, "showDrawerKind"))
        self.assertIn('toggleDrawer("transcript", e.currentTarget)', APP)
        self.assertIn('showDrawerKind("transcript");', body(APP, "showSegments"))
        self.assertIn('showDrawerKind("transcript");', body(APP, "openSpeakerConfirm"))

    def test_save_updates_the_entry_and_errors_stay_in_the_drawer(self):
        self.assertEqual(AS.count("scalesSaved("), 3)  # definition + two saves
        self.assertIn("renderStatusLine()", body(AS, "scalesSaved"))
        self.assertIn("renderScaleReminder()", body(AS, "scalesSaved"))
        self.assertIn('put(result, el("span", { class: "problem" }, err.message', AS)
        self.assertIn(".assessments-body", (WEB / "style.css").read_text(encoding="utf-8"))

    def test_sign_reminder_is_not_a_pending_item(self):
        self.assertNotIn("scale", body(APP, "signTodo").lower())
        self.assertNotIn("scale", body(APP, "setSignButton").lower())
        rem = body(AS, "renderScaleReminder")
        self.assertIn("!scales.current.BSRS5 && !scales.current.CLINICIAN6", rem)
        self.assertIn("這次還沒填量表（選填）", rem)
        self.assertIn("openScalesDrawer", rem)
        self.assertIn("!session.signed", rem)
        self.assertIn('id: "sign-scales"', APP)

    def test_dashboard_click_opens_the_drawer(self):
        fn = body(DASH, "openSessionScales")
        self.assertIn("openScalesDrawer(null)", fn)
        self.assertNotIn("scrollIntoView", fn)


if __name__ == "__main__":
    unittest.main()

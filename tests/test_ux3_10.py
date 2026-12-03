import re
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
AS = (WEB / "assessments.js").read_text(encoding="utf-8")
CSS = (WEB / "style.css").read_text(encoding="utf-8")


def body(src, name):
    start = src.index(f"function {name}(")
    nxt = re.search(r"\n(?:async )?function \w+\(", src[start + 10:])
    return src[start:start + 10 + nxt.start()] if nxt else src[start:]


class UxRound3SourceTest(unittest.TestCase):
    def test_segmented_group_is_a_radiogroup_with_arrow_keys(self):
        seg = body(AS, "segmented")
        self.assertIn('role: "radiogroup"', seg)
        self.assertIn('role: "radio"', seg)
        self.assertIn('"aria-checked"', seg)
        for key in ("ArrowRight", "ArrowLeft", "ArrowDown", "ArrowUp", "Home", "End"):
            self.assertIn(key, seg)
        self.assertIn('"aria-label": o.name || o.text', seg)  # full level text as the name
        self.assertIn("title:", seg)

    def test_selected_state_is_not_colour_alone(self):
        rule = CSS[CSS.index(".segbtn.on"):][:260]
        self.assertIn("font-weight: 700", rule)
        self.assertIn("text-decoration: underline", rule)

    def test_bsrs5_levels_are_written_once_and_item_six_is_apart(self):
        b = body(AS, "drawBsrs5")
        self.assertEqual(b.count("lv.label"), 2)  # the header and the accessible name, from the server
        self.assertIn("bsrs5-scale", b)
        self.assertIn('"aria-hidden": "true"', b)
        self.assertIn("bsrs5-apart", b)
        self.assertIn("另計，不加進總分", b)
        self.assertNotIn('type: "radio"', AS)
        self.assertNotIn("總分 =", AS)

    def test_posted_body_is_unchanged(self):
        self.assertIn('{ instrument: "BSRS5", data: { items: answers.slice(0, 5), suicide_item: answers[5] }, base_revision: revision }', AS)
        self.assertIn('{ instrument: "CLINICIAN6", data: { items }, base_revision: revision }', AS)
        self.assertIn("return { score: null, basis: null, involves: [] };", AS)

    def test_clinician_is_an_accordion_closed_at_first_one_open_at_a_time(self):
        c = body(AS, "drawClinician6")
        self.assertIn("let openCard = null;", c)
        self.assertIn("openCard.setOpen(false)", c)
        item = body(AS, "clinItem")
        self.assertIn('"aria-expanded": "false"', item)
        self.assertIn('"aria-controls"', item)
        self.assertIn("hidden: true", item)
        self.assertIn('"未選依據"', item)
        self.assertIn('"未填"', item)
        self.assertIn("def.unrated_label", item)

    def test_unrated_clears_and_disables_and_other_needs_the_other_box(self):
        item = body(AS, "clinItem")
        self.assertIn('basis.set(null)', item)
        self.assertIn("basis.lock(off)", item)
        self.assertIn("box.disabled = off", item)
        self.assertIn('b.value === "other" && b.checked', item)
        self.assertIn("other.disabled = off || !ticked", item)

    def test_an_unanswered_item_opens_when_saving(self):
        self.assertIn("toggle(cards[first], true)", body(AS, "drawClinician6"))

    def test_no_text_of_the_questionnaires_is_written_in_the_page(self):
        for text in ("完全沒有", "輕微", "自傷與自殺", "明確陳述", "臨床推論", "改寫自 CGI-S", "沒有自傷或自殺"):
            self.assertNotIn(text, AS)

    def test_page_rules(self):
        for unsafe in ("innerHTML", "insertAdjacentHTML", "document.write", "eval(", ".style.", "style:"):
            self.assertNotIn(unsafe, AS)


if __name__ == "__main__":
    unittest.main()

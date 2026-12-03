"""UX3 ticket 08: the drawer is a content-neutral mechanism (the transcript is its first content)."""
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
JS = (REPO / "web" / "app.js").read_text(encoding="utf-8")


def body(name):
    return JS.split(f"function {name}(")[1].split("\n}")[0]


MECHANISM = "\n".join(body(n) for n in (
    "pinnedNow", "drawerEl", "drawerHome", "drawerParts", "buildDrawer", "setDrawerContent",
    "focusDrawerContent", "setDrawer", "openDrawer", "closeDrawer", "togglePin"))


class DrawerMechanismTest(unittest.TestCase):
    def test_mechanism_does_not_name_the_transcript(self):
        # nothing in open / close / pin / swap / Esc / click-outside knows what the content is
        outside = JS.split('document.addEventListener("pointerdown"')[1].split("// The home page")[0]
        for part in (MECHANISM, outside):
            self.assertNotRegex(part, r"transcript|逐字稿")
            self.assertNotIn(".transcript-lines", part)

    def test_content_is_a_spec_with_title_body_and_focus_target(self):
        parts = body("drawerParts")
        self.assertIn("spec.title", parts)
        self.assertIn("...spec.body", parts)
        self.assertIn("spec.closeLabel", parts)
        self.assertIn("spec.pinTitle", parts)
        self.assertIn("drawer.querySelector(drawerSpec.focus)", body("focusDrawerContent"))
        self.assertIn("focus: \".transcript-lines\"", JS)  # the transcript passes its own

    def test_swapping_content_replaces_title_and_body_and_keeps_focus_rules(self):
        swap = body("setDrawerContent")
        self.assertIn("drawer.replaceChildren(...drawerParts(spec));", swap)
        self.assertIn("drawerSpec = spec;", swap)
        self.assertIn("setDrawer(drawerOpen);", swap)  # open state and pin are untouched
        self.assertIn("if (inside) focusDrawerContent();", swap)  # focus moves only if it was in the old content

    def test_trigger_buttons_are_found_by_kind(self):
        self.assertIn('document.querySelectorAll("[data-drawer-kind]")', body("drawerButtons"))
        # only the button of the content on show reads as expanded
        self.assertIn('btn.getAttribute("data-drawer-kind") === drawerSpec.kind', body("setDrawer"))
        self.assertIn("drawerHome()", body("closeDrawer"))  # focus goes back to the opener, else its kind's button

    def test_one_element_removed_with_the_page(self):
        page = body("setPage")
        self.assertIn("drawerEl()", page)
        self.assertIn("drawerSpec = null;", page)
        self.assertEqual(len(re.findall(r'id: "drawer"', JS)), 1)

    def test_other_files_find_the_transcript_by_its_class_not_the_drawer_id(self):
        for name in ("audio.js", "playback.js"):
            self.assertNotIn('getElementById("transcript")', (REPO / "web" / name).read_text(encoding="utf-8"))
        self.assertNotIn('getElementById("transcript")', JS)
        self.assertNotIn("#transcript", JS)


if __name__ == "__main__":
    unittest.main()

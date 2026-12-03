"""The light/dark toggle (web/theme.js, DESIGN.md §10.2): run the real script in node against a stub DOM."""

import json
import shutil
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
THEME = REPO / "web" / "theme.js"
NODE = shutil.which("node")

HARNESS = r"""
const fs = require("fs");
const [src, osDark, stored, blocked, clicks] = JSON.parse(process.argv[1]);
const attrs = {};
const btn = { textContent: "", title: "", dataset: {}, listeners: {}, addEventListener(t, f) { this.listeners[t] = f; } };
let docListeners = {}, mqListeners = [];
const store = stored === null ? {} : { "haven.theme": stored };
global.window = { matchMedia: () => ({ get matches() { return osDark; }, addEventListener: (t, f) => mqListeners.push(f) }) };
global.localStorage = {
  getItem: k => { if (blocked) throw new Error("blocked"); return k in store ? store[k] : null; },
  setItem: (k, v) => { if (blocked) throw new Error("blocked"); store[k] = v; },
};
global.document = {
  documentElement: { setAttribute: (k, v) => { attrs[k] = v; }, removeAttribute: k => { delete attrs[k]; } },
  getElementById: id => id === "theme-btn" ? btn : null,
  addEventListener: (t, f) => { docListeners[t] = f; },
};
const code = fs.readFileSync(src, "utf8").replace(/^const /gm, "var ").replace(/^let /gm, "var ");
(0, eval)(code);
const out = { early: { ...attrs, label: btn.textContent } };
docListeners.DOMContentLoaded();
for (let i = 0; i < clicks; i++) btn.listeners.click();
out.theme = attrs["data-theme"] || null;
out.label = btn.textContent;
out.next = btn.dataset.next || null;
out.stored = store["haven.theme"] || null;
console.log(JSON.stringify(out));
"""


def run(os_dark, stored=None, blocked=False, clicks=0):
    r = subprocess.run([NODE, "-e", HARNESS, json.dumps([str(THEME), os_dark, stored, blocked, clicks])],
                       capture_output=True, text=True, encoding="utf-8", check=True)
    return json.loads(r.stdout)


@unittest.skipUnless(NODE, "node is not installed")
class ThemeToggleTest(unittest.TestCase):
    def test_no_stored_value_follows_the_os(self):
        r = run(True)
        self.assertIsNone(r["theme"])
        self.assertEqual(r["label"], "切換淺色")
        r = run(False)
        self.assertIsNone(r["theme"])
        self.assertEqual(r["label"], "切換深色")

    def test_stored_dark_forces_dark_on_a_light_os(self):
        r = run(False, "dark")
        self.assertEqual((r["theme"], r["label"]), ("dark", "切換淺色"))
        self.assertEqual(r["early"]["data-theme"], "dark")  # set before the page draws

    def test_stored_light_forces_light_on_a_dark_os(self):
        r = run(True, "light")  # an old stored value keeps working
        self.assertEqual((r["theme"], r["label"]), ("light", "切換深色"))
        self.assertEqual(r["early"]["data-theme"], "light")

    def test_a_click_flips_and_stores(self):
        r = run(False, clicks=1)
        self.assertEqual((r["theme"], r["stored"], r["label"]), ("dark", "dark", "切換淺色"))
        r = run(True, clicks=1)
        self.assertEqual((r["theme"], r["stored"], r["label"]), ("light", "light", "切換深色"))
        r = run(False, clicks=2)
        self.assertEqual((r["theme"], r["stored"]), ("light", "light"))

    def test_blocked_storage_still_switches_for_the_page(self):
        r = run(True, blocked=True, clicks=1)
        self.assertEqual((r["theme"], r["label"], r["stored"]), ("light", "切換深色", None))

    def test_button_says_which_theme_a_click_gives(self):
        # The narrow header shows only an icon, chosen in CSS from data-next (2026-12-04).
        self.assertEqual(run(os_dark=False)["next"], "dark")
        self.assertEqual(run(os_dark=True)["next"], "light")
        self.assertEqual(run(os_dark=False, clicks=1)["next"], "light")

    def test_garbage_stored_value_is_ignored(self):
        self.assertIsNone(run(False, "purple")["theme"])


if __name__ == "__main__":
    unittest.main()

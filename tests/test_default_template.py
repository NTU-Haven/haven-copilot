"""The product drafts with PIE3 (議題式會談紀錄), and opens only PIE3, unless HAVEN_DEFAULT_TEMPLATE / HAVEN_TEMPLATES say otherwise.

The rest of the suite runs with SOAP as its default (tests/helpers.py), because it was written
against SOAP's sections; these tests switch the product default back on."""

import os
import subprocess
import sys
import unittest
from pathlib import Path

from helpers import ServerCase

from haven import config, templates
from haven.agents.writer import NoteWriter
from haven.transcript import load_transcript

REPO = Path(__file__).resolve().parent.parent


class ProductDefaultTest(unittest.TestCase):
    def _run(self, code, **extra):
        env = {k: v for k, v in os.environ.items() if k not in ("HAVEN_DEFAULT_TEMPLATE", "HAVEN_TEMPLATES")}
        env.update(extra)
        return subprocess.run([sys.executable, "-c", code], cwd=REPO, env=env, capture_output=True, text=True)

    def test_config_default_is_pie3_and_only_pie3_is_open_when_unset(self):
        out = self._run("from haven import templates; print(templates.default_id(), templates.enabled_ids(), templates.config_problems())")
        self.assertEqual(out.stdout.strip(), "PIE3 ('PIE3',) []", out.stderr)

    def test_start_up_check_names_unknown_ids_and_a_closed_default(self):
        code = "from haven import templates; print(templates.config_problems())"
        self.assertIn("NOPE", self._run(code, HAVEN_TEMPLATES="PIE3,NOPE").stdout)
        closed = self._run(code, HAVEN_DEFAULT_TEMPLATE="QUAL").stdout  # a stale deploy setting
        self.assertIn("QUAL", closed)
        self.assertIn("not in HAVEN_TEMPLATES", closed)
        self.assertEqual(self._run(code, HAVEN_TEMPLATES="PIE3,SOAP").stdout.strip(), "[]")

    def test_writer_uses_the_configured_default(self):
        saved = config.DEFAULT_TEMPLATE
        config.DEFAULT_TEMPLATE = "QUAL"
        try:
            note = NoteWriter().run(load_transcript("C001-S03"))
        finally:
            config.DEFAULT_TEMPLATE = saved
        self.assertEqual(note.template, "QUAL")
        self.assertEqual(tuple(note.sections), tuple(templates.get("QUAL").keys))


class ApiDefaultTest(ServerCase, unittest.TestCase):
    """The product setting: PIE3 is the default and the only open template."""

    def setUp(self):
        saved = (config.DEFAULT_TEMPLATE, config.ENABLED_TEMPLATES)
        config.DEFAULT_TEMPLATE, config.ENABLED_TEMPLATES = "PIE3", ("PIE3",)
        self.addCleanup(lambda: (setattr(config, "DEFAULT_TEMPLATE", saved[0]), setattr(config, "ENABLED_TEMPLATES", saved[1])))

    def test_process_without_a_template_drafts_pie3(self):
        status, r = self.call("/api/sessions/C002-S05/process", {"discard_edits": True})
        self.assertEqual(status, 200, r)
        self.assertEqual(r["note"]["template"], "PIE3")
        status, r = self.call("/api/sessions/C002-S05/open", {})
        self.assertEqual(status, 200, r)
        self.assertEqual(r["note"]["template"], "PIE3")
        self.assertTrue(r["template"]["enabled"])

    def test_templates_api_lists_only_open_templates(self):
        status, body = self.call("/api/templates")
        self.assertEqual([t["id"] for t in body], ["PIE3"])
        config.ENABLED_TEMPLATES = ("PIE3", "SOAP")
        status, body = self.call("/api/templates")
        self.assertEqual([t["id"] for t in body], ["PIE3", "SOAP"])

    def test_a_closed_or_unknown_template_is_refused_for_a_new_draft(self):
        status, r = self.call("/api/sessions/C002-S05/process?template=SOAP", {"discard_edits": True})
        self.assertEqual(status, 400, r)
        self.assertTrue(r["message_zh"])
        status, r = self.call("/api/sessions/C002-S05/process?template=NOPE", {"discard_edits": True})
        self.assertEqual(status, 400, r)

    def test_a_draft_of_a_closed_template_still_opens_and_refreshes(self):
        config.ENABLED_TEMPLATES = ("PIE3", "SOAP")
        status, r = self.call("/api/sessions/C002-S05/process?template=SOAP", {"discard_edits": True})
        self.assertIn(status, (200, 202), r)
        config.ENABLED_TEMPLATES = ("PIE3",)
        status, r = self.call("/api/sessions/C002-S05/open", {})
        self.assertEqual(status, 200, r)
        self.assertEqual(r["note"]["template"], "SOAP")
        self.assertFalse(r["template"]["enabled"])
        self.assertTrue(r["template"]["fields"])


if __name__ == "__main__":
    unittest.main()

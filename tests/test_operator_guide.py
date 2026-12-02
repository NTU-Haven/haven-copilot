"""Ticket 11 (clinic security): the operator guide covers every registered health check."""

import unittest
from pathlib import Path

from haven import health

ROOT = Path(__file__).resolve().parent.parent
GUIDE = ROOT / "docs" / "deploy" / "clinic-operator.md"


class OperatorGuideTest(unittest.TestCase):
    def test_every_health_check_is_explained(self):
        text = GUIDE.read_text(encoding="utf-8")
        missing = [cid for cid in health.CHECKS if f"`{cid}`" not in text]
        self.assertEqual(missing, [], f"add a section for these checks to {GUIDE.name}")

    def test_no_forbidden_claim_and_laws_flagged(self):
        for p in (GUIDE, ROOT / "docs" / "deploy" / "clinic.md"):
            t = p.read_text(encoding="utf-8")
            self.assertNotIn("不保留錄音", t)
            self.assertNotIn("keeps no recording", t)
        self.assertIn("待核對", GUIDE.read_text(encoding="utf-8"))

    def test_checklist_links_to_chapters(self):
        t = (ROOT / "docs" / "deploy" / "clinic.md").read_text(encoding="utf-8")
        self.assertIn("## 11. Hand-over checklist", t)
        self.assertNotIn("TODO(ticket", t)


if __name__ == "__main__":
    unittest.main()

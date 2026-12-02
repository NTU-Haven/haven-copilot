"""Ticket 05 (clinic security): restore --verify, real restore, restore_verify_age."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from helpers import IsolatedData

from haven import backup, config, health  # noqa: E402

try:
    import cryptography  # noqa: F401
    HAVE_CRYPTO = True
except ImportError:
    HAVE_CRYPTO = False

REPO = Path(__file__).resolve().parent.parent
BACKUP = str(REPO / "scripts" / "backup.py")
RESTORE = str(REPO / "scripts" / "restore.py")
HAVEN_PASS = "haven-pass-for-test"
NOTE_TEXT = "個案這週睡得比較好"

SEED = f"""
import json
from haven import crypto, store
crypto.start()
store.audit("upload", "C001-S01")
store.sign_note("C001-S01", {{"sentences": [{{"text": {NOTE_TEXT!r}}}]}}, "dr-wang", note_sha256="ab" * 32)
store.audit("export", "C001-S01")
"""

READ = """
import json
from haven import crypto, store
crypto.start()
print(json.dumps(store.get_signed_note("C001-S01"), ensure_ascii=False))
print(json.dumps(store.verify_audit()))
"""


def py(code: str, data: Path, **env):
    e = dict(os.environ, HAVEN_DATA_DIR=str(data), PYTHONUTF8="1", HAVEN_ENCRYPT="1", HAVEN_PASSPHRASE=HAVEN_PASS)
    e.update(env)
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", env=e, cwd=str(REPO))


def script(path: str, args, data: Path, **env):
    e = dict(os.environ, HAVEN_DATA_DIR=str(data), PYTHONUTF8="1", **env)
    return subprocess.run([sys.executable, path, *args], capture_output=True, text=True, encoding="utf-8", env=e)


@unittest.skipUnless(HAVE_CRYPTO, "needs the cryptography package")
class RestoreTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.base = Path(cls._tmp.name)
        cls.data = cls.base / "data"
        (cls.data / "sessions").mkdir(parents=True)
        (cls.data / "sessions" / "C001-S01.json").write_text(json.dumps({"segments": []}), encoding="utf-8")
        (cls.data / "clients.json").write_text("[]", encoding="utf-8")
        seeded = py(SEED, cls.data)
        assert seeded.returncode == 0, seeded.stderr
        init = script(BACKUP, ["init"], cls.data)
        assert init.returncode == 0, init.stderr
        cls.phrase = next(l.split("：", 1)[1].strip() for l in init.stdout.splitlines() if l.startswith("備份通行碼"))
        cls.dest = cls.base / "usb"
        cls.dest.mkdir()
        made = script(BACKUP, ["run", "--dest", str(cls.dest)], cls.data)
        assert made.returncode == 0, made.stderr
        cls.archive = next((cls.dest / backup.BACKUP_DIR).glob("*.havenbak"))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def verify(self, archive=None, phrase=None):
        return script(RESTORE, ["--verify", str(archive or self.archive)], self.data,
                      HAVEN_RESTORE_PASSPHRASE=phrase or self.phrase)

    def temp_leftovers(self):
        return list((self.data / "tmp").glob("*")) if (self.data / "tmp").exists() else []

    def test_good_archive_verifies_and_leaves_no_temp_dir(self):
        out = self.verify()
        self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
        self.assertEqual(self.temp_leftovers(), [])
        st = json.loads((self.data / "backup_status.json").read_text(encoding="utf-8"))
        self.assertTrue(st["last_verify_at"])

    def test_wrong_passphrase_fails_with_reason(self):
        before = backup.read_status  # noqa: F841
        out = self.verify(phrase="AAAAA-BBBBB-CCCCC-DDDDD-EEEEE-FFFFF")
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("decrypt_failed", out.stderr)
        self.assertEqual(self.temp_leftovers(), [])

    def test_one_flipped_byte_fails_with_reason(self):
        bad = self.base / "bad" / "haven-20260101-000000.havenbak"
        bad.parent.mkdir(exist_ok=True)
        raw = bytearray(self.archive.read_bytes())
        raw[len(raw) // 2] ^= 1
        bad.write_bytes(bytes(raw))
        (bad.parent / (bad.name + ".manifest.json")).write_bytes(Path(str(self.archive) + ".manifest.json").read_bytes())
        out = self.verify(bad)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("sha256_mismatch", out.stderr)
        self.assertEqual(self.temp_leftovers(), [])

    def test_manifest_count_mismatch_fails(self):
        d = self.base / "cnt"
        d.mkdir(exist_ok=True)
        arch = d / self.archive.name
        arch.write_bytes(self.archive.read_bytes())
        m = json.loads(Path(str(self.archive) + ".manifest.json").read_text(encoding="utf-8"))
        m["counts"]["signed_notes"] += 5
        (d / (arch.name + ".manifest.json")).write_text(json.dumps(m), encoding="utf-8")
        out = self.verify(arch)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("counts_mismatch", out.stderr)

    def test_missing_manifest_fails(self):
        d = self.base / "nomf"
        d.mkdir(exist_ok=True)
        arch = d / self.archive.name
        arch.write_bytes(self.archive.read_bytes())
        out = self.verify(arch)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("manifest_missing", out.stderr)

    def test_restore_into_non_empty_dir_is_refused(self):
        target = self.base / "full"
        target.mkdir(exist_ok=True)
        (target / "something").write_text("x", encoding="utf-8")
        out = script(RESTORE, [str(self.archive), "--into", str(target)], self.data, HAVEN_RESTORE_PASSPHRASE=self.phrase)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("not_empty", out.stderr)
        self.assertEqual([p.name for p in target.iterdir()], ["something"])

    def test_restore_into_empty_dir_then_haven_reads_signed_notes(self):
        target = self.base / "newmachine"
        target.mkdir(exist_ok=True)
        out = script(RESTORE, [str(self.archive), "--into", str(target)], self.data, HAVEN_RESTORE_PASSPHRASE=self.phrase)
        self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
        self.assertTrue((target / "sessions" / "C001-S01.json").exists())
        read = py(READ, target)
        self.assertEqual(read.returncode, 0, read.stderr)
        first, second = read.stdout.strip().splitlines()[-2:]
        self.assertIn(NOTE_TEXT, first)
        self.assertTrue(json.loads(second)["ok"])
        # and with a wrong Haven passphrase it stays locked
        wrong = py(READ, target, HAVEN_PASSPHRASE="nope")
        self.assertNotEqual(wrong.returncode, 0)

    def test_restore_into_missing_dir_is_created(self):
        target = self.base / "brandnew" / "data"
        out = script(RESTORE, [str(self.archive), "--into", str(target)], self.data, HAVEN_RESTORE_PASSPHRASE=self.phrase)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue((target / "haven.db").exists())

    def test_restore_with_wrong_passphrase_leaves_target_empty(self):
        target = self.base / "stillempty"
        target.mkdir(exist_ok=True)
        out = script(RESTORE, [str(self.archive), "--into", str(target)], self.data,
                     HAVEN_RESTORE_PASSPHRASE="AAAAA-BBBBB-CCCCC-DDDDD-EEEEE-FFFFF")
        self.assertNotEqual(out.returncode, 0)
        self.assertEqual(list(target.iterdir()), [])


class RestoreVerifyAgeTest(unittest.TestCase):
    def setUp(self):
        self.ctx = IsolatedData()
        self.ctx.__enter__()
        self.addCleanup(self.ctx.__exit__, None, None, None)
        health.reset()
        self.addCleanup(health.reset)

    def ago(self, **delta):
        return (datetime.now(timezone.utc).astimezone() - timedelta(**delta)).isoformat(timespec="seconds")

    def status(self, **kw):
        (config.DATA_DIR / "backup_status.json").write_text(json.dumps(kw), encoding="utf-8")

    def level(self, needs=True):
        health.reset()
        with mock.patch.object(backup, "needs_backup", return_value=needs):
            r = health.CHECKS["restore_verify_age"][0]()
        return r["level"] if r else None

    def test_ages(self):
        self.status(last_success_at=self.ago(hours=2), last_verify_at=self.ago(days=3))
        self.assertEqual(self.level(), "ok")
        self.status(last_success_at=self.ago(hours=2), last_verify_at=self.ago(days=91))
        self.assertEqual(self.level(), "warn")

    def test_never_verified_once_a_backup_exists_warns(self):
        self.status(last_success_at=self.ago(hours=2), last_verify_at=None)
        self.assertEqual(self.level(), "warn")

    def test_not_applicable_without_backup(self):
        self.status()
        self.assertIsNone(self.level())
        self.assertIsNone(self.level(needs=False))

    def test_verify_writes_status_that_turns_check_ok(self):
        self.status(last_success_at=self.ago(hours=2), last_verify_at=self.ago(days=200))
        self.assertEqual(self.level(), "warn")
        backup.update_status(last_verify_at=backup._now())
        self.assertEqual(self.level(), "ok")


if __name__ == "__main__":
    unittest.main()

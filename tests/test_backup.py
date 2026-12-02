"""Ticket 04 (clinic security): encrypted nightly backup, recovery sheet, retention, backup_age."""

import json
import os
import sqlite3
import subprocess
import sys
import tarfile
import io
import tempfile
import threading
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
SCRIPT = str(REPO / "scripts" / "backup.py")
SECRET_TEXT = "我最近睡不著覺而且很怕開會"
SECRET_USER = "wangxiaoming"
SECRET_ALIAS = "阿綠小姐"


def make_data(base: Path) -> Path:
    """A small data dir with a db, a transcript, accounts, clients, audio, tmp, a log and a CA key."""
    d = base / "data"
    (d / "sessions").mkdir(parents=True)
    (d / "audio").mkdir()
    (d / "tmp").mkdir()
    (d / "tls").mkdir()
    (d / "sessions" / "C001-S01.json").write_text(json.dumps({"segments": [{"id": 1, "text": SECRET_TEXT}]}, ensure_ascii=False), encoding="utf-8")
    (d / "users.json").write_text(json.dumps([{"username": SECRET_USER, "name": "王"}]), encoding="utf-8")
    (d / "clients.json").write_text(json.dumps([{"id": "C001", "alias": SECRET_ALIAS}], ensure_ascii=False), encoding="utf-8")
    (d / "key.json").write_text(json.dumps({"salt": "AAAA", "check": "enc1:x"}), encoding="utf-8")
    (d / "tls" / "cert.pem").write_text("CERT", encoding="utf-8")
    (d / "tls" / "key.pem").write_text("SERVERKEY", encoding="utf-8")
    (d / "tls" / "ca-key.pem").write_text("CAKEY-MUST-NOT-APPEAR", encoding="utf-8")
    (d / "audio" / "a.wav").write_bytes(b"RIFFAUDIO-MUST-NOT-APPEAR")
    (d / "tmp" / "upload.part").write_bytes(b"TMP-MUST-NOT-APPEAR")
    (d / "haven.log").write_text("LOG-MUST-NOT-APPEAR", encoding="utf-8")
    con = sqlite3.connect(d / "haven.db")
    con.executescript("CREATE TABLE signed_notes (session_id TEXT, note TEXT);"
                      "CREATE TABLE audit_log (id INTEGER PRIMARY KEY, hash TEXT);"
                      "CREATE TABLE pairs (a INTEGER, b INTEGER);")
    con.execute("INSERT INTO signed_notes VALUES ('C001-S01', ?)", (SECRET_TEXT,))
    con.execute("INSERT INTO audit_log (hash) VALUES ('h1'), ('h2'), ('lasthash')")
    con.commit()
    con.close()
    return d


def run(args, data: Path, **env):
    e = dict(os.environ, HAVEN_DATA_DIR=str(data), PYTHONUTF8="1", HAVEN_SUPPORT_CONTACT="王先生 0900-000-000", **env)
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, encoding="utf-8", env=e)


def scrub(archive: Path) -> bytes:
    return archive.read_bytes()


@unittest.skipUnless(HAVE_CRYPTO, "needs the cryptography package")
class BackupRunTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.data = make_data(self.base)
        self.dest = self.base / "usb"
        self.dest.mkdir()
        init = run(["init"], self.data)
        self.assertEqual(init.returncode, 0, init.stderr)
        self.sheet = init.stdout

    def passphrase(self) -> str:
        for line in self.sheet.splitlines():
            if line.startswith("備份通行碼"):
                return line.split("：", 1)[1].strip()
        self.fail("no passphrase on the sheet")

    def backup_now(self):
        out = run(["run", "--dest", str(self.dest)], self.data)
        self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
        archives = sorted(self.dest.rglob("*.havenbak"))
        return archives[-1]

    def test_recovery_sheet_is_traditional_chinese_and_complete(self):
        for needle in ("備份通行碼", "Haven 通行碼", "還原", "王先生 0900-000-000"):
            self.assertIn(needle, self.sheet)
        self.assertTrue(self.passphrase())

    def test_only_the_public_key_is_on_the_machine(self):
        phrase = self.passphrase()
        keyfile = self.data / "backup_key.json"
        pub = json.loads(keyfile.read_text(encoding="utf-8"))
        self.assertIn("public", pub)
        for p in self.data.rglob("*"):
            if p.is_file():
                self.assertNotIn(phrase.encode(), p.read_bytes(), p)
        self.assertFalse(any("private" in k or "secret" in k for k in pub))
        # and the real private key (re-derived) appears nowhere in the data dir
        priv = backup.derive_private_bytes(phrase, __import__("base64").b64decode(pub["salt"]))
        for p in self.data.rglob("*"):
            if p.is_file():
                self.assertNotIn(priv, p.read_bytes(), p)

    def test_archive_has_no_plaintext_and_decrypts_with_the_passphrase(self):
        archive = self.backup_now()
        raw = scrub(archive)
        for secret in (SECRET_TEXT, SECRET_USER, SECRET_ALIAS, "SERVERKEY", "C001"):
            self.assertNotIn(secret.encode("utf-8"), raw)
        manifest = json.loads(Path(str(archive) + ".manifest.json").read_text(encoding="utf-8"))
        for secret in (SECRET_TEXT, SECRET_USER, SECRET_ALIAS):
            self.assertNotIn(secret, json.dumps(manifest, ensure_ascii=False))
        tar = backup.open_archive(archive, self.passphrase())
        names = tarfile.open(fileobj=io.BytesIO(tar), mode="r:gz").getnames()
        self.assertIn("haven.db", names)
        self.assertIn("sessions/C001-S01.json", names)
        for want in ("users.json", "clients.json", "key.json", "tls/cert.pem", "tls/key.pem"):
            self.assertIn(want, names)
        with self.assertRaises(backup.BackupError):
            backup.open_archive(archive, "wrong-phrase")

    def test_no_audio_tmp_log_or_ca_key(self):
        archive = self.backup_now()
        tar = backup.open_archive(archive, self.passphrase())
        names = tarfile.open(fileobj=io.BytesIO(tar), mode="r:gz").getnames()
        for name in names:
            for bad in ("audio", "tmp", "log", "ca-key"):
                self.assertNotIn(bad, name)
        for marker in (b"AUDIO-MUST", b"TMP-MUST", b"LOG-MUST", b"CAKEY-MUST"):
            self.assertNotIn(marker, tar)

    def test_manifest_fields(self):
        archive = self.backup_now()
        m = json.loads(Path(str(archive) + ".manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(m["audit_last_hash"], "lasthash")
        self.assertEqual(m["counts"]["sessions"], 1)
        self.assertEqual(m["counts"]["signed_notes"], 1)
        self.assertEqual(m["counts"]["audit_rows"], 3)
        import hashlib
        self.assertEqual(m["sha256"], hashlib.sha256(archive.read_bytes()).hexdigest())
        for k in ("created_at", "haven_version", "format"):
            self.assertIn(k, m)

    def test_status_file_after_success(self):
        self.backup_now()
        st = json.loads((self.data / "backup_status.json").read_text(encoding="utf-8"))
        self.assertTrue(st["last_success_at"])
        self.assertTrue(st["last_success_drive"])
        self.assertIn("last_verify_at", st)

    def test_no_drive_records_failure_and_exits_non_zero(self):
        out = run(["run"], self.data, HAVEN_BACKUP_LABEL_DIR=str(self.base / "nolabels"), HAVEN_BACKUP_MOUNTS=str(self.base / "nomounts"))
        self.assertNotEqual(out.returncode, 0)
        st = json.loads((self.data / "backup_status.json").read_text(encoding="utf-8"))
        self.assertEqual(st["last_failure_code"], "no_drive")
        self.assertTrue(st["last_failure_at"])

    def test_not_initialised_is_a_failure(self):
        (self.data / "backup_key.json").unlink()
        out = run(["run", "--dest", str(self.dest)], self.data)
        self.assertNotEqual(out.returncode, 0)
        st = json.loads((self.data / "backup_status.json").read_text(encoding="utf-8"))
        self.assertEqual(st["last_failure_code"], "not_initialised")

    def test_init_refuses_to_overwrite(self):
        again = run(["init"], self.data)
        self.assertNotEqual(again.returncode, 0)


class DiscoveryTest(unittest.TestCase):
    def test_finds_mounted_labelled_drives(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "labels").mkdir()
            mnt = t / "mnt a"
            mnt.mkdir()
            dev = t / "sdb1"
            dev.write_text("")
            try:
                os.symlink(dev, t / "labels" / "HAVEN-BACKUP-A")
            except (OSError, NotImplementedError):
                self.skipTest("no symlinks here")
            (t / "mounts").write_text(f"{dev.resolve()} {str(mnt).replace(' ', chr(92) + '040')} ext4 rw 0 0\n", encoding="utf-8")
            found = backup.find_drives(labels_dir=t / "labels", mounts_file=t / "mounts")
            self.assertEqual([(l, p) for l, p in found], [("HAVEN-BACKUP-A", mnt)])

    def test_unmounted_label_is_not_found(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "labels").mkdir()
            (t / "mounts").write_text("", encoding="utf-8")
            self.assertEqual(backup.find_drives(labels_dir=t / "labels", mounts_file=t / "mounts"), [])

    def test_picks_the_drive_with_the_older_backup(self):
        with tempfile.TemporaryDirectory() as t:
            a, b = Path(t, "a"), Path(t, "b")
            for d in (a, b):
                (d / backup.BACKUP_DIR).mkdir(parents=True)
            (a / backup.BACKUP_DIR / "haven-20261201-020000.havenbak").write_bytes(b"x")
            (b / backup.BACKUP_DIR / "haven-20261125-020000.havenbak").write_bytes(b"x")
            chosen = backup.choose_drive([("HAVEN-BACKUP-A", a), ("HAVEN-BACKUP-B", b)])
            self.assertEqual(chosen[0], "HAVEN-BACKUP-B")


class RetentionTest(unittest.TestCase):
    def test_exactly_14_daily_and_12_monthly(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            end = datetime(2026, 12, 2, 2, 0, tzinfo=timezone.utc)
            for i in range(500):
                when = end - timedelta(days=i)
                stem = f"haven-{when:%Y%m%d-%H%M%S}"
                (d / f"{stem}.havenbak").write_bytes(b"x")
                (d / f"{stem}.havenbak.manifest.json").write_text("{}")
            # a second backup on the same day: only the later one counts for that day
            (d / "haven-20261202-030000.havenbak").write_bytes(b"x")
            (d / "haven-20261202-030000.havenbak.manifest.json").write_text("{}")
            kept = backup.prune(d)
            left = sorted(p.name for p in d.glob("*.havenbak"))
            self.assertEqual(len(left), 26)
            self.assertEqual(len(kept), 26)
            self.assertEqual(len(list(d.glob("*.manifest.json"))), 26)
            self.assertIn("haven-20261202-030000.havenbak", left)
            self.assertNotIn("haven-20261202-020000.havenbak", left)
            days = {n[6:14] for n in left}
            self.assertIn("20261119", days)       # 14th daily
            self.assertIn("20261118", days)       # November's newest backup outside the daily window
            self.assertNotIn("20261117", days)    # neither daily nor a month's newest
            months = {n[6:12] for n in left}
            self.assertEqual(len(months), 13)     # this month, last month... 12 monthly + current

    def test_fewer_backups_than_the_limit_are_all_kept(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            for i in range(5):
                (d / f"haven-2026120{i + 1}-020000.havenbak").write_bytes(b"x")
            backup.prune(d)
            self.assertEqual(len(list(d.glob("*.havenbak"))), 5)


class SnapshotTest(unittest.TestCase):
    def test_snapshot_is_consistent_while_writing(self):
        with tempfile.TemporaryDirectory() as t:
            db = Path(t) / "haven.db"
            con = sqlite3.connect(db)
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("CREATE TABLE pairs (a INTEGER, b INTEGER)")
            con.commit()
            con.close()
            stop = threading.Event()

            def writer():
                c = sqlite3.connect(db, timeout=30)
                n = 0
                while not stop.is_set():
                    n += 1
                    with c:
                        c.execute("INSERT INTO pairs VALUES (?, ?)", (n, n))
                        c.execute("INSERT INTO pairs VALUES (?, ?)", (n, n))
                c.close()

            th = threading.Thread(target=writer)
            th.start()
            try:
                snaps = []
                for i in range(5):
                    out = Path(t) / f"snap{i}.db"
                    backup.snapshot_db(db, out)
                    snaps.append(out)
            finally:
                stop.set()
                th.join()
            for s in snaps:
                c = sqlite3.connect(s)
                self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                bad = c.execute("SELECT COUNT(*) FROM (SELECT a FROM pairs GROUP BY a HAVING COUNT(*) != 2)").fetchone()[0]
                self.assertEqual(bad, 0)
                c.close()


class BackupAgeHealthTest(unittest.TestCase):
    def setUp(self):
        self.ctx = IsolatedData()
        self.ctx.__enter__()
        self.addCleanup(self.ctx.__exit__, None, None, None)
        health.reset()
        self.addCleanup(health.reset)

    def status(self, **kw):
        (config.DATA_DIR / "backup_status.json").write_text(json.dumps(kw), encoding="utf-8")

    def ago(self, **delta):
        return (datetime.now(timezone.utc).astimezone() - timedelta(**delta)).isoformat(timespec="seconds")

    def level(self, lan=True):
        health.reset()
        with mock.patch.object(backup, "needs_backup", return_value=lan):
            r = health.CHECKS["backup_age"][0]()
        return r["level"] if r else None

    def test_ages(self):
        self.status(last_success_at=self.ago(hours=20), last_success_drive="HAVEN-BACKUP-A")
        self.assertEqual(self.level(), "ok")
        self.status(last_success_at=self.ago(days=3), last_success_drive="HAVEN-BACKUP-A")
        self.assertEqual(self.level(), "warn")
        self.status(last_success_at=self.ago(days=8), last_success_drive="HAVEN-BACKUP-A")
        self.assertEqual(self.level(), "critical")

    def test_no_drive_failure_shows_up(self):
        self.status(last_failure_at=self.ago(hours=1), last_failure_code="no_drive")
        self.assertEqual(self.level(), "critical")  # never succeeded
        self.status(last_success_at=self.ago(days=3), last_failure_at=self.ago(hours=1), last_failure_code="no_drive")
        self.assertEqual(self.level(), "warn")

    def test_never_backed_up(self):
        self.assertEqual(self.level(lan=True), "critical")
        self.assertIsNone(self.level(lan=False))  # a demo or single-user laptop: not applicable


if __name__ == "__main__":
    unittest.main()

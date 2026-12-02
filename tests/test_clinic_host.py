"""Ticket 03 (clinic security): firewall script, systemd templates, firewall and disk_encryption checks."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from helpers import ServerCase  # noqa: F401  (puts the repo on sys.path)

from haven import config, health  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "clinic_firewall.py"
sys.path.insert(0, str(ROOT / "scripts"))
import clinic_firewall as fw  # noqa: E402


def run_main(argv, runner=None):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = fw.main(argv, runner=runner or (lambda a: None))
    return code, out.getvalue(), err.getvalue()


class FirewallScriptTest(unittest.TestCase):
    def test_dry_run_prints_the_whole_ruleset(self):
        code, out, _ = run_main(["--cidr", "192.168.7.0/24", "--port", "9443", "--dry-run"])
        self.assertEqual(code, 0)
        self.assertIn("192.168.7.0/24", out)
        self.assertIn("tcp dport 9443", out)
        self.assertIn('meta skuid "_apt" tcp dport { 80, 443 }', out)
        self.assertIn("policy drop", out)
        self.assertNotIn("dport 22 ", out)
        self.assertNotIn("dport 22\n", out)

    def test_outbound_policy_is_drop_and_only_listed_exceptions(self):
        _, out, _ = run_main(["--cidr", "10.0.0.0/24", "--dry-run"])
        output = out.split("chain output")[1]
        self.assertIn("policy drop", output)
        self.assertEqual(output.count("meta skuid"), 1)

    def test_bad_or_missing_cidr_exits_non_zero_with_a_reason(self):
        for argv in ([], ["--cidr", "banana"], ["--cidr", "192.168.1.5/24"], ["--cidr", "8.8.8.0/24"],
                     ["--cidr", "10.0.0.0/8"], ["--cidr", "0.0.0.0/0"]):
            code, out, err = run_main(argv + ["--dry-run"])
            self.assertEqual(code, 2, argv)
            self.assertEqual(out, "")
            self.assertIn("clinic_firewall:", err)

    def test_bad_port_is_refused(self):
        for port in ("22", "0", "70000", "x"):
            code, _, err = run_main(["--cidr", "192.168.1.0/24", "--port", port, "--dry-run"])
            self.assertEqual(code, 2, port)
            self.assertTrue(err)

    def test_script_runs_as_a_program(self):
        p = subprocess.run([sys.executable, str(SCRIPT), "--cidr", "nope", "--dry-run"], capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)

    def test_apply_writes_conf_status_and_enables_boot_load(self):
        calls = []
        with tempfile.TemporaryDirectory() as d:
            conf, status = os.path.join(d, "nftables.conf"), os.path.join(d, "haven", "fw.json")
            code, _, _ = run_main(["--cidr", "192.168.1.0/24", "--conf", conf, "--status-file", status], runner=calls.append)
            self.assertEqual(code, 0)
            text = Path(conf).read_text(encoding="utf-8")
            data = json.loads(Path(status).read_text(encoding="utf-8"))
            self.assertEqual(data["ruleset_sha256"], fw.digest(text))
            self.assertIn("applied_at", data)
        self.assertEqual(calls[0][:2], ["nft", "-c"])  # syntax check first
        self.assertIn(["systemctl", "enable", "--now", "nftables"], calls)

    def test_failed_apply_writes_no_status_file(self):
        def boom(args):
            raise subprocess.CalledProcessError(1, args)
        with tempfile.TemporaryDirectory() as d:
            status = os.path.join(d, "fw.json")
            code, _, err = run_main(["--cidr", "192.168.1.0/24", "--conf", os.path.join(d, "n.conf"),
                                     "--status-file", status], runner=boom)
            self.assertEqual(code, 1)
            self.assertFalse(os.path.exists(status))


class UnitTemplatesTest(unittest.TestCase):
    def unit(self, name):
        return (ROOT / "docs" / "deploy" / "systemd" / name).read_text(encoding="utf-8")

    def test_every_unit_runs_as_haven_and_restarts_on_failure(self):
        for name in ("haven.service", "haven-vllm.service", "haven-whisper.service"):
            text = self.unit(name)
            self.assertIn("\nUser=haven\n", text, name)
            self.assertIn("\nRestart=on-failure\n", text, name)

    def test_haven_starts_after_the_model_services(self):
        text = self.unit("haven.service")
        after = next(l for l in text.splitlines() if l.startswith("After="))
        for s in ("haven-vllm.service", "haven-whisper.service"):
            self.assertIn(s, after)


class FirewallCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.status = Path(self.tmp.name) / "fw.json"

    def check(self, host, active="active", with_file=True):
        if with_file:
            self.status.write_text(json.dumps({"applied_at": "x", "ruleset_sha256": "y"}), encoding="utf-8")
        code = 0 if active == "active" else 3
        with mock.patch.object(config, "HOST", host), \
                mock.patch.object(config, "FIREWALL_STATUS_FILE", self.status), \
                mock.patch.object(health, "run_cmd", lambda a: (code, active + "\n")):
            return health.firewall()

    def test_absent_in_loopback_mode(self):
        self.assertIsNone(self.check("127.0.0.1", with_file=False))

    def test_critical_in_lan_mode_without_status_file(self):
        r = self.check("192.168.1.20", with_file=False)
        self.assertEqual(r["level"], "critical")

    def test_critical_when_nftables_is_not_active(self):
        self.assertEqual(self.check("192.168.1.20", active="inactive")["level"], "critical")

    def test_critical_when_systemctl_is_missing(self):
        def missing(a):
            raise FileNotFoundError(a[0])
        self.status.write_text("{}", encoding="utf-8")
        with mock.patch.object(config, "HOST", "0.0.0.0"), mock.patch.object(config, "FIREWALL_STATUS_FILE", self.status), \
                mock.patch.object(health, "run_cmd", missing):
            self.assertEqual(health.firewall()["level"], "critical")

    def test_ok_when_active_and_status_file_exists(self):
        self.assertEqual(self.check("192.168.1.20")["level"], "ok")

    def test_start_up_warning_text_only_when_critical(self):
        with mock.patch.object(config, "HOST", "192.168.1.20"), \
                mock.patch.object(config, "FIREWALL_STATUS_FILE", self.status.with_name("none.json")), \
                mock.patch.object(health, "run_cmd", lambda a: (0, "active\n")):
            self.assertIn("firewall", health.firewall_warning())
        with mock.patch.object(config, "HOST", "127.0.0.1"):
            self.assertEqual(health.firewall_warning(), "")


class DiskEncryptionCheckTest(unittest.TestCase):
    def check(self, platform, findmnt=(0, "/dev/mapper/root\n"), lsblk=(0, "crypt\npart\ndisk\n")):
        def run(args):
            return findmnt if args[0] == "findmnt" else lsblk
        with mock.patch.object(health, "platform", platform), mock.patch.object(health, "run_cmd", run):
            return health.disk_encryption()

    def test_absent_off_linux(self):
        self.assertIsNone(self.check("win32"))
        self.assertIsNone(self.check("darwin"))

    def test_ok_with_a_crypt_layer(self):
        self.assertEqual(self.check("linux")["level"], "ok")

    def test_warn_without_a_crypt_layer(self):
        self.assertEqual(self.check("linux", lsblk=(0, "part\ndisk\n"))["level"], "warn")

    def test_absent_when_it_cannot_tell(self):
        self.assertIsNone(self.check("linux", findmnt=(1, "")))
        self.assertIsNone(self.check("linux", findmnt=(0, "overlay\n")))
        self.assertIsNone(self.check("linux", lsblk=(1, "")))

    def test_absent_when_a_tool_is_missing(self):
        def missing(a):
            raise FileNotFoundError(a[0])
        with mock.patch.object(health, "platform", "linux"), mock.patch.object(health, "run_cmd", missing):
            self.assertIsNone(health.disk_encryption())


if __name__ == "__main__":
    unittest.main()

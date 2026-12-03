"""Ticket 08 (clinic security): the internal CA, CA-issued server certificates and cert_expiry."""

import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from haven import config, health

REPO = Path(__file__).resolve().parent.parent
SCRIPT = str(REPO / "scripts" / "make_cert.py")


def run(*args):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, encoding="utf-8")


def handshake(server_cert, server_key, ca_cert, host):
    """TLS handshake over loopback; the client trusts only ca_cert and checks ``host``."""
    sctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    sctx.load_cert_chain(server_cert, server_key)
    ls = socket.socket()
    ls.bind(("127.0.0.1", 0))
    ls.listen(1)

    def serve():
        try:
            conn, _ = ls.accept()
            with sctx.wrap_socket(conn, server_side=True) as s:
                s.recv(1)
        except OSError:
            pass

    threading.Thread(target=serve, daemon=True).start()
    cctx = ssl.create_default_context(cafile=ca_cert)
    try:
        with socket.create_connection(ls.getsockname(), timeout=5) as raw:
            with cctx.wrap_socket(raw, server_hostname=host) as s:
                s.send(b"x")
                return True
    finally:
        ls.close()


@unittest.skipUnless(shutil.which("openssl"), "needs the openssl command")
class InternalCaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.usb = cls.tmp / "usb"
        cls.usb.mkdir()
        cls.data = cls.tmp / "data" / "tls"
        cls.ca_key, cls.ca_cert = cls.usb / "ca.key", cls.usb / "ca.pem"
        r = run("--create-ca", "--ca-key", str(cls.ca_key), "--ca-cert", str(cls.ca_cert))
        assert r.returncode == 0, r.stderr
        r = run("--issue", "--ca-key", str(cls.ca_key), "--ca-cert", str(cls.ca_cert), "--out", str(cls.data),
                "127.0.0.1", "haven.local")
        assert r.returncode == 0, r.stderr
        cls.cert, cls.key = cls.data / "cert.pem", cls.data / "key.pem"

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_verifies_against_the_ca_for_ip_and_name(self):
        self.assertTrue(handshake(str(self.cert), str(self.key), str(self.ca_cert), "127.0.0.1"))
        self.assertTrue(handshake(str(self.cert), str(self.key), str(self.ca_cert), "haven.local"))

    def test_localhost_is_always_in_the_certificate(self):
        # The main PC opens https://localhost:<port> for unlock and the admin pages; issued
        # above for 127.0.0.1 and haven.local only.
        self.assertTrue(handshake(str(self.cert), str(self.key), str(self.ca_cert), "localhost"))

    def test_wrong_name_is_refused(self):
        with self.assertRaises(ssl.SSLCertVerificationError):
            handshake(str(self.cert), str(self.key), str(self.ca_cert), "other.example")

    def test_server_cert_is_short_lived_and_not_self_signed(self):
        nb, na = health.cert_validity(str(self.cert))
        self.assertLessEqual(na - nb, timedelta(days=366))
        self.assertGreater(na - nb, timedelta(days=360))
        ca_nb, ca_na = health.cert_validity(str(self.ca_cert))
        self.assertGreater(ca_na - ca_nb, timedelta(days=3600))
        issuer = subprocess.run(["openssl", "x509", "-noout", "-issuer", "-subject", "-in", str(self.cert)],
                                capture_output=True, text=True).stdout
        lines = dict(line.split("=", 1) for line in issuer.strip().splitlines())
        self.assertNotEqual(lines["issuer"].strip(), lines["subject"].strip())
        self.assertNotIn(b"CA:TRUE", subprocess.run(["openssl", "x509", "-noout", "-text", "-in", str(self.cert)],
                                                    capture_output=True).stdout)

    def test_ca_key_exists_only_at_the_given_path(self):
        self.assertTrue(self.ca_key.exists())
        self.assertEqual(sorted(p.name for p in self.data.iterdir()), ["ca.pem", "cert.pem", "key.pem"])
        secret = self.ca_key.read_bytes().strip()
        for p in self.tmp.rglob("*"):
            if p.is_file() and p != self.ca_key:
                self.assertNotIn(secret, p.read_bytes(), str(p))

    def test_issue_without_the_ca_key_fails(self):
        r = run("--issue", "--ca-key", str(self.usb / "missing.key"), "--ca-cert", str(self.ca_cert),
                "--out", str(self.tmp / "o2"), "10.0.0.5")
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((self.tmp / "o2" / "cert.pem").exists())

    def test_ca_key_default_is_never_the_data_dir(self):
        r = run("--create-ca")
        self.assertNotEqual(r.returncode, 0)  # the vendor must name the USB path


@unittest.skipUnless(shutil.which("openssl"), "needs the openssl command")
class CertExpiryCheckTest(unittest.TestCase):
    def make(self, tmp, days):
        cert, key = Path(tmp) / "c.pem", Path(tmp) / "k.pem"
        conf = Path(tmp) / "c.cnf"
        conf.write_text("[req]\ndistinguished_name=dn\nprompt=no\n[dn]\nCN=x\n")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", str(days),
                        "-keyout", str(key), "-out", str(cert), "-config", str(conf)], check=True, capture_output=True)
        return str(cert)

    def test_no_tls_is_left_out(self):
        with mock.patch.object(config, "TLS_CERT", ""):
            self.assertIsNone(health.cert_expiry())

    def test_twenty_days_warns(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(config, "TLS_CERT", self.make(t, 20)):
            r = health.cert_expiry()
        self.assertEqual(r["level"], "warn")
        self.assertIn(r["value"]["days_left"], (19, 20))

    def test_long_validity_is_ok(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(config, "TLS_CERT", self.make(t, 200)):
            self.assertEqual(health.cert_expiry()["level"], "ok")

    def test_expired_is_critical_with_injected_reader(self):
        past = datetime.now(timezone.utc) - timedelta(days=2)
        with mock.patch.object(config, "TLS_CERT", "x.pem"), \
                mock.patch.object(health, "cert_validity", lambda p: (past - timedelta(days=365), past)):
            self.assertEqual(health.cert_expiry()["level"], "critical")

    def test_unreadable_cert_warns(self):
        with mock.patch.object(config, "TLS_CERT", "/nonexistent.pem"):
            self.assertEqual(health.cert_expiry()["level"], "warn")

    def test_registered(self):
        self.assertIn("cert_expiry", health.CHECKS)


if __name__ == "__main__":
    unittest.main()

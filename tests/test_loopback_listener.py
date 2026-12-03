"""On a LAN address (HAVEN_HOST=192.168.1.20, docs/deploy/clinic.md) Haven also listens on
127.0.0.1, so the main PC itself can unlock after a restart and open the admin pages.

Before this, the main PC reaching its own LAN address arrived from that address, never from
loopback, so unlock answered 404 and the admin pages 403 everywhere."""

import socket
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

from helpers import IsolatedData

from haven import config, server
from haven.orchestrator import Orchestrator


def lan_address() -> str | None:
    """This machine's own non-loopback IPv4 address, or None (no network)."""
    try:
        u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        u.connect(("10.255.255.255", 1))  # no packet is sent; it only picks the outgoing address
        ip = u.getsockname()[0]
        u.close()
    except OSError:
        return None
    return None if ip.startswith("127.") or ip == "0.0.0.0" else ip


def free_port_on(address: str) -> int:
    s = socket.socket()
    s.bind((address, 0))
    port = s.getsockname()[1]
    s.close()
    return port


class NeedsLoopbackListenerTest(unittest.TestCase):
    def test_only_a_lan_address_gets_a_second_listener(self):
        self.assertTrue(server.needs_loopback_listener("192.168.1.20"))
        for host in ("127.0.0.1", "localhost", "::1", "0.0.0.0", "::"):
            self.assertFalse(server.needs_loopback_listener(host), host)

    def test_loopback_host_makes_one_server(self):
        servers = server.make_servers("127.0.0.1", 0)
        try:
            self.assertEqual(len(servers), 1)
        finally:
            for s in servers:
                s.server_close()


class LanAddressTest(unittest.TestCase):
    """Real sockets on this machine's own LAN address."""

    @classmethod
    def setUpClass(cls):
        cls.ip = lan_address()
        if cls.ip is None:
            raise unittest.SkipTest("no LAN address on this machine")
        cls.data = IsolatedData().__enter__()
        cls.saved = config.HOST, config.PORT, server.ORCH
        config.HOST, config.PORT = cls.ip, free_port_on(cls.ip)
        server.ORCH = Orchestrator(use_llm=False)
        try:
            cls.servers = server.make_servers(config.HOST, config.PORT)
        except OSError as e:
            cls._restore()
            raise unittest.SkipTest(f"cannot listen on {cls.ip}: {e}")
        for s in cls.servers:
            threading.Thread(target=s.serve_forever, daemon=True).start()

    @classmethod
    def _restore(cls):
        config.HOST, config.PORT, server.ORCH = cls.saved
        cls.data.__exit__()

    @classmethod
    def tearDownClass(cls):
        for s in cls.servers:
            s.shutdown()
            s.server_close()
        cls._restore()

    def status(self, url: str, host: str) -> int:
        req = urllib.request.Request(url, headers={"Host": host})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    def test_two_listeners_on_the_same_port(self):
        self.assertEqual([s.server_address for s in self.servers],
                         [(self.ip, config.PORT), ("127.0.0.1", config.PORT)])

    def test_this_pc_is_trusted_only_through_localhost(self):
        # /metrics answers only a connection from this machine itself (trust.trusted_loopback).
        via_lan = self.status(f"http://{self.ip}:{config.PORT}/metrics", f"{self.ip}:{config.PORT}")
        via_localhost = self.status(f"http://127.0.0.1:{config.PORT}/metrics", f"localhost:{config.PORT}")
        self.assertEqual((via_lan, via_localhost), (404, 200))

    def test_proxy_headers_still_refused_on_localhost(self):
        req = urllib.request.Request(f"http://127.0.0.1:{config.PORT}/metrics",
                                     headers={"Host": f"localhost:{config.PORT}", "X-Forwarded-For": "10.0.0.9"})
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(e.exception.code, 404)


class ServeStartsTheLoopbackListenerTest(unittest.TestCase):
    def test_serve_runs_every_server(self):
        started = []
        loopback_up = threading.Event()

        class Fake:
            def __init__(self, name):
                self.name = name

            def serve_forever(self):
                started.append(self.name)
                if self.name == "lan":  # the main thread: wait for the loopback thread, then stop
                    loopback_up.wait(5)
                    raise KeyboardInterrupt
                loopback_up.set()

        with IsolatedData(), \
                mock.patch.object(server, "make_servers", return_value=[Fake("lan"), Fake("loopback")]), \
                mock.patch.object(server, "lan_warning", return_value=""), \
                mock.patch.object(server.health, "firewall_warning", return_value=""), \
                mock.patch.object(server, "ORCH", None), \
                mock.patch.object(config, "HOST", "192.168.1.20"), \
                mock.patch("builtins.print"):
            server.serve()
        self.assertEqual(sorted(started), ["lan", "loopback"])


if __name__ == "__main__":
    unittest.main()

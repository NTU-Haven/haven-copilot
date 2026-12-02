"""Ticket 07: connection cap and POST token buckets."""
import json
import socket
import unittest
import urllib.error
import urllib.request
from unittest import mock

from helpers import ServerCase, H
from haven import accounts, config, ratelimit, server


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def raw_post(base, path, headers=None, body=b"{}"):
    req = urllib.request.Request(base + path, data=body, headers=dict(H, **(headers or {})), method="POST")
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, dict(r.headers), json.load(r)
    except urllib.error.HTTPError as e:
        with e:
            return e.code, dict(e.headers), json.load(e)


class LimitCase(ServerCase):
    def setUp(self):
        self.clock = Clock()
        patches = [mock.patch.object(ratelimit, "clock", self.clock),
                   mock.patch.object(config, "POST_PER_MINUTE", 3),
                   mock.patch.object(config, "UPLOAD_PER_MINUTE", 5),
                   mock.patch.object(config, "MAX_CONNECTIONS", 64)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        ratelimit.reset()


class PostLimitTest(LimitCase, unittest.TestCase):
    def test_over_the_limit_is_429_then_recovers(self):
        for _ in range(3):
            self.assertNotEqual(raw_post(self.base, "/api/nothing")[0], 429)
        status, headers, body = raw_post(self.base, "/api/nothing")
        self.assertEqual(status, 429)
        self.assertGreaterEqual(int(headers["Retry-After"]), 1)
        self.assertIn("error", body)
        self.assertTrue(body["message_zh"])
        self.assertEqual(ratelimit.refusals()["post"], 1)
        self.clock.now += 21  # 3 per minute: one token per 20 s
        self.assertNotEqual(raw_post(self.base, "/api/nothing")[0], 429)

    def test_chunks_still_upload_when_posts_are_used_up(self):
        for _ in range(4):
            raw_post(self.base, "/api/nothing")
        self.assertEqual(raw_post(self.base, "/api/nothing")[0], 429)
        for path in ("/api/recordings/ABC/chunk", "/api/recordings/ABC/finish", "/api/upload"):
            self.assertNotEqual(raw_post(self.base, path)[0], 429, path)

    def test_upload_bucket_has_its_own_limit(self):
        for _ in range(5):
            self.assertNotEqual(raw_post(self.base, "/api/upload")[0], 429)
        self.assertEqual(raw_post(self.base, "/api/upload")[0], 429)
        self.assertEqual(ratelimit.refusals()["upload"], 1)

    def test_gets_are_not_limited(self):
        for _ in range(10):
            self.assertEqual(self.call("/api/status")[0], 200)

    def test_two_users_behind_a_proxy_have_separate_buckets(self):
        proxy = {"X-Forwarded-For": "10.0.0.5"}
        tokens = {}
        for name in ("a", "b"):
            tokens[name] = f"tok-{name}"
        users = {tokens[n]: {"username": n} for n in tokens}
        with mock.patch.object(accounts, "session_user", lambda t: users.get(t)):
            def post(name):
                return raw_post(self.base, "/api/nothing", dict(proxy, Cookie=f"{accounts.COOKIE}={tokens[name]}"))[0]
            for _ in range(3):
                post("a")
            self.assertEqual(post("a"), 429)
            self.assertNotEqual(post("b"), 429)

    def test_source_key(self):
        self.assertEqual(server.rate_source("192.168.1.9", {}, "tok", {"u": 1}), "ip:192.168.1.9")
        self.assertEqual(server.rate_source("127.0.0.1", {"X-Real-IP": "x"}, "tok", {"u": 1}), "tok:tok")
        self.assertEqual(server.rate_source("127.0.0.1", {"X-Real-IP": "x"}, None, None), "ip:127.0.0.1")


class ConnectionCapTest(LimitCase, unittest.TestCase):
    def test_over_the_cap_gets_503_and_close(self):
        with mock.patch.object(config, "MAX_CONNECTIONS", 1):
            holder = socket.create_connection(("127.0.0.1", config.PORT))
            try:
                holder.sendall(b"GET /api/sta")  # occupies the one slot
                for _ in range(50):
                    if ratelimit._ACTIVE >= 1:
                        break
                    self.clock.now += 0
                    import time
                    time.sleep(0.02)
                s = socket.create_connection(("127.0.0.1", config.PORT), timeout=5)
                try:
                    data = b""
                    while True:
                        chunk = s.recv(4096)
                        if not chunk:
                            break
                        data += chunk
                finally:
                    s.close()
                head, _, body = data.partition(b"\r\n\r\n")
                self.assertIn(b" 503 ", head.split(b"\r\n")[0])
                answer = json.loads(body)
                self.assertIn("error", answer)
                self.assertTrue(answer["message_zh"])
                self.assertEqual(ratelimit.refusals()["connections"], 1)
            finally:
                holder.close()
        # the slot is released once the holder is gone
        for _ in range(100):
            if ratelimit._ACTIVE == 0:
                break
            import time
            time.sleep(0.05)
        self.assertEqual(self.call("/api/status")[0], 200)


if __name__ == "__main__":
    unittest.main()

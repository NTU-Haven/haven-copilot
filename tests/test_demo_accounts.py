"""reset_demo.py --accounts makes the demo admin and therapists from the seed file."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from helpers import IsolatedData

from haven import accounts  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
SEED = json.loads((REPO / "scripts" / "demo_accounts.json").read_text(encoding="utf-8"))["users"]


def run_reset(data, *flags):
    env = dict(os.environ, HAVEN_DATA_DIR=str(data.dir), HAVEN_LLM="demo", PYTHONUTF8="1")
    return subprocess.run([sys.executable, str(REPO / "scripts" / "reset_demo.py"), "--no-example", *flags],
                          capture_output=True, text=True, encoding="utf-8", env=env)


class DemoAccountsTest(unittest.TestCase):
    def test_accounts_flag_makes_the_seed_accounts_and_assignments(self):
        with IsolatedData() as data:
            out = run_reset(data, "--accounts")
            self.assertEqual(out.returncode, 0, out.stderr)
            users = {u["username"]: u for u in json.loads((data.dir / "users.json").read_text(encoding="utf-8"))}
            self.assertEqual(set(users), {u["username"] for u in SEED})
            for u in SEED:
                self.assertEqual(users[u["username"]]["role"], u["role"])
                self.assertEqual(users[u["username"]]["display_name"], u["display_name"])
            self.assertEqual({u["role"] for u in SEED}, {"admin", "therapist"})
            clients = {c["id"]: c for c in json.loads((data.dir / "clients.json").read_text(encoding="utf-8"))}
            for u in SEED:
                for cid in u["clients"]:
                    self.assertEqual(clients[cid].get("therapist_user"), u["username"])
            for u in SEED:  # the seed passwords really sign in, and are never printed
                self.assertNotIn(u["password"], out.stdout + out.stderr)
            self.assertIn("demo_accounts.json", out.stdout)
            accounts.reset()
            try:
                _, user = accounts.sign_in(SEED[1]["username"], SEED[1]["password"], "127.0.0.1")
                self.assertEqual(user["username"], SEED[1]["username"])
            finally:
                accounts.reset()

    def test_without_the_flag_no_account_is_made(self):
        with IsolatedData() as data:
            out = run_reset(data)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertFalse((data.dir / "users.json").exists())


if __name__ == "__main__":
    unittest.main()

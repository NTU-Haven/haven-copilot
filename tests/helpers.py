"""Shared test set-up: a throwaway copy of the demo data and an in-process server."""

import json
import re
import os
import shutil
import socket
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

os.environ["HAVEN_LLM"] = "demo"
# Most tests were written against SOAP (its R section, score lines, the demo's planted P
# sentence). The product default is PIE (config.DEFAULT_TEMPLATE); test_default_template
# checks that. Tests that want SOAP drafts by default get it here.
os.environ["HAVEN_DEFAULT_TEMPLATE"] = "SOAP"
# The product opens only PIE (HAVEN_TEMPLATES); the suite opens every template.
os.environ["HAVEN_TEMPLATES"] = "PIE,QUAL,SOAP,DAP,SAFE_SOAP"

from haven import config, server  # noqa: E402
config.DEFAULT_TEMPLATE = "SOAP"  # in case haven.config was imported before this module
config.ENABLED_TEMPLATES = ("PIE", "QUAL", "SOAP", "DAP", "SAFE_SOAP")
# The suite posts far more than a clinic does from one address: rate limits are off unless a
# test (test_ratelimit.py) sets them.
config.POST_PER_MINUTE = config.UPLOAD_PER_MINUTE = 0
from haven.orchestrator import Orchestrator  # noqa: E402

REPO_DATA = Path(__file__).resolve().parent.parent / "data"
H = {"X-Haven": "1", "Content-Type": "application/json"}


_saved_aids: list[bool] = []


def clinical_aids_on():
    """Turns on HAVEN_CLINICAL_AIDS (risk scan and gate, R quotes, score lines, outcome,
    Case Memory; off by default). Modules that test those features use
    ``setUpModule = clinical_aids_on`` and ``tearDownModule = clinical_aids_restore``."""
    _saved_aids.append(config.CLINICAL_AIDS)
    config.CLINICAL_AIDS = True


def clinical_aids_restore():
    config.CLINICAL_AIDS = _saved_aids.pop()


class IsolatedData:
    """Points config at a temp copy of data/sessions and clients.json, with an empty
    database, so a test can sign, upload or add sessions without touching the repo."""

    def __enter__(self):
        self.saved = (config.DATA_DIR, config.SESSIONS_DIR, config.CLIENTS_FILE, config.DB_FILE)
        self.dir = Path(tempfile.mkdtemp(prefix="haven-test-"))
        shutil.copytree(REPO_DATA / "sessions", self.dir / "sessions")
        shutil.copy(REPO_DATA / "clients.json", self.dir / "clients.json")
        config.DATA_DIR, config.SESSIONS_DIR = self.dir, self.dir / "sessions"
        config.CLIENTS_FILE, config.DB_FILE = self.dir / "clients.json", self.dir / "test.db"
        return self

    def __exit__(self, *exc):
        config.DATA_DIR, config.SESSIONS_DIR, config.CLIENTS_FILE, config.DB_FILE = self.saved
        shutil.rmtree(self.dir, ignore_errors=True)

    def add_session(self, session_id: str, lines: list[tuple[str, str]], client_id: str = "C001", session_no: int = 9, source: str = "script"):
        """Writes a transcript; ``lines`` are (speaker, text)."""
        segments = [{"id": i, "start": float(i), "end": float(i + 1), "speaker": who, "text": text, "speaker_source": source}
                    for i, (who, text) in enumerate(lines, start=1)]
        payload = {"session_id": session_id, "client_id": client_id, "session_no": session_no, "date": "2026-11-12",
                   "simulated": True, "segments": segments}
        (config.SESSIONS_DIR / f"{session_id}.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


# The demo's old clients.json BSRS-5 history, as questionnaires of ticket 05: (session no, five items, item 6).
LEGACY_BSRS5 = {
    "C001": [(1, [2, 2, 2, 2, 1], 0), (2, [2, 2, 2, 2, 2], 0), (3, [2, 2, 2, 2, 2], 1), (4, [3, 3, 3, 2, 2], 2)],
    "C002": [(1, [3, 3, 2, 2, 1], 0), (3, [2, 2, 2, 1, 1], 0), (5, [1, 1, 1, 1, 1], 0)],
}


def seed_bsrs5(data: "IsolatedData", client_id: str, rows=None, user: str = "") -> None:
    """Saves BSRS-5 questionnaires through assessments.save (clients.json scores are not read
    any more). A session with no transcript yet gets a small one so it has a number and a date."""
    from haven import assessments, config as cfg
    for no, items, item6 in rows or LEGACY_BSRS5[client_id]:
        sid = f"{client_id}-S{no:02d}"
        if not (cfg.SESSIONS_DIR / f"{sid}.json").exists():
            data.add_session(sid, [("client", "今天還可以。")], client_id=client_id, session_no=no)
        assessments.save(client_id, sid, "BSRS5", {"items": items, "suicide_item": item6}, None, user)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ServerCase:
    """Mixin for unittest.TestCase: starts the real Handler on a free port over isolated data."""

    llm = None

    @classmethod
    def setUpClass(cls):
        cls.data = IsolatedData().__enter__()
        cls.saved_port, cls.saved_orch = config.PORT, server.ORCH
        config.PORT = free_port()
        server.ORCH = Orchestrator(llm=cls.llm, use_llm=False)
        cls.httpd = server.HavenHTTPServer(("127.0.0.1", config.PORT), server.Handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{config.PORT}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        config.PORT, server.ORCH = cls.saved_port, cls.saved_orch
        cls.data.__exit__()

    @classmethod
    def call(self, path, body=None, headers=None, method=None):
        body = self._with_base(path, body)
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, headers=H if headers is None else headers,
                                     method=method or ("POST" if data is not None else "GET"))
        try:
            with urllib.request.urlopen(req) as r:
                status, answer = r.status, json.load(r)
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.load(e)
        if status == 202 and re.fullmatch(r"/api/sessions/[^/?]+/process(\?.*)?", path) and "job_id" in answer:
            return self._settled(answer["job_id"], headers)
        return status, answer

    @classmethod
    def _settled(self, job_id, headers=None):
        """A regenerate is a background job (202, ticket 05/07). Most tests only care about
        the draft, so this waits for the job: (200, session view) on success, (job status, job)
        otherwise. A test about the 202 itself calls the route with its own request."""
        from haven import jobs
        job = jobs.wait(job_id)
        if job["status"] != "succeeded":
            return job["status"], job
        req = urllib.request.Request(f"{self.base}/api/sessions/{job['session_id']}", headers=H if headers is None else headers)
        with urllib.request.urlopen(req) as r:
            return r.status, json.load(r)

    @classmethod
    def _with_base(cls, path, body):
        """/sign and /process of an existing draft need base_revision (ticket 07). Most tests are
        not about that, so the current revision is filled in unless the test sets the key itself
        (``"base_revision": None`` sends none)."""
        import re
        from haven import store
        m = re.fullmatch(r"/api/sessions/([^/?]+)/(sign|process)(\?.*)?", path)
        if not m or not isinstance(body, dict) or "base_revision" in body:
            return body
        result = store.get_result(m.group(1).upper())
        return dict(body, base_revision=result.get("revision", 0)) if result else body

    @classmethod
    def draft(self, sid):
        """Opens a session and returns the note as the UI would send it back."""
        status, r = self.call(f"/api/sessions/{sid}/open", {})
        assert status == 200, r
        return r, {"template": r["note"]["template"], "sections": {
            k: [{"text": s["text"], "evidence": s["evidence"], "source": s["source"]} for s in v]
            for k, v in r["note"]["sections"].items()}}

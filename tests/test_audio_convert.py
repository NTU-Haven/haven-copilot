"""Formats the speech-to-text server cannot read (m4a, webm) are converted to WAV first.

On the B70 (2026-11-28) vLLM answered an iPhone .m4a with "400 Invalid or unsupported audio
file". HAVEN_CONVERT_CMD names a converter (stdin → WAV on stdout); here it is a small Python
script standing in for ffmpeg."""

import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from helpers import IsolatedData

from haven import audio_convert, config, files, transcript

REPLY = {"text": "最近睡得還好。", "segments": [{"start": 0.0, "end": 2.0, "text": "最近睡得還好。"}]}
FAKE_WAV = b"RIFF" + b"\x00" * 60  # enough bytes to look like a WAV header and some audio


class Seen(BaseHTTPRequestHandler):
    bodies: list = []

    def do_POST(self):
        Seen.bodies.append(self.rfile.read(int(self.headers["Content-Length"])))
        data = json.dumps(REPLY, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


class ConvertTest(unittest.TestCase):
    def setUp(self):
        self.data = IsolatedData()
        self.data.__enter__()
        self.addCleanup(self.data.__exit__)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Seen)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        saved = (config.ASR_BACKEND, config.ASR_URL, config.ASR_REFINE, config.CONVERT_CMD)
        self.addCleanup(lambda: setattr_all(saved))
        config.ASR_BACKEND, config.ASR_URL, config.ASR_REFINE = "openai", f"http://127.0.0.1:{self.srv.server_port}", False
        Seen.bodies = []
        tmp = Path(tempfile.mkdtemp())
        self.converter = tmp / "fake_ffmpeg.py"
        self.converter.write_text("import sys\nsys.stdin.buffer.read()\nsys.stdout.buffer.write(%r)\n" % FAKE_WAV, encoding="utf-8")
        self.failing = tmp / "broken_ffmpeg.py"
        self.failing.write_text("import sys\nsys.exit(1)\n", encoding="utf-8")
        self.m4a = tmp / "recap.m4a"
        self.m4a.write_bytes(b"\x00\x00\x00\x20ftypM4A original-bytes")

    def run_asr(self, path):
        return transcript.transcribe_audio(path, "T-S01", "C001", 1, "2026-11-28")

    def test_m4a_is_converted_and_the_wav_is_sent_then_removed(self):
        config.CONVERT_CMD = f'"{sys.executable}" "{self.converter}"'
        t = self.run_asr(self.m4a)
        self.assertEqual([s.text for s in t.segments], ["最近睡得還好。"])
        body = Seen.bodies[0]
        self.assertIn(FAKE_WAV, body)
        self.assertNotIn(b"original-bytes", body)
        self.assertIn(b'filename="audio.wav"', body)
        self.assertEqual(list(files.temp_dir().glob("convert-*")), [])  # the working copy is gone
        self.assertTrue(self.m4a.exists())  # the original stays (it is the playback copy)

    def test_without_a_converter_the_message_names_the_formats(self):
        config.CONVERT_CMD = ""
        with self.assertRaises(audio_convert.FormatError) as ctx:
            self.run_asr(self.m4a)
        self.assertIn("mp3", ctx.exception.zh)
        self.assertEqual(Seen.bodies, [])  # nothing sent

    def test_a_failing_converter_is_a_format_error_and_leaves_no_file(self):
        config.CONVERT_CMD = f'"{sys.executable}" "{self.failing}"'
        with self.assertRaises(audio_convert.FormatError):
            self.run_asr(self.m4a)
        self.assertEqual(list(files.temp_dir().glob("convert-*")), [])
        self.assertEqual(Seen.bodies, [])

    def test_native_formats_are_sent_as_they_are(self):
        config.CONVERT_CMD = f'"{sys.executable}" "{self.failing}"'  # would fail if it ran
        ogg = self.m4a.with_suffix(".ogg")
        ogg.write_bytes(b"OggS original-bytes")
        self.run_asr(ogg)
        self.assertIn(b"original-bytes", Seen.bodies[0])


def setattr_all(saved):
    config.ASR_BACKEND, config.ASR_URL, config.ASR_REFINE, config.CONVERT_CMD = saved


if __name__ == "__main__":
    unittest.main()

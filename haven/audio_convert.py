"""Converts a recording the speech-to-text server cannot read into 16 kHz mono WAV.

vLLM decodes audio with libsndfile: WAV, FLAC, MP3 and Ogg (Vorbis/Opus) work, but on the
B70 (2026-11-28) an iPhone .m4a came back "400 Invalid or unsupported audio file", and
Chrome's browser recordings are WebM. The B70 host has no ffmpeg; the vLLM container does.

``HAVEN_CONVERT_CMD`` names a command that reads the recording on stdin and writes WAV on
stdout (for the B70: ``bash scripts/ffmpeg-in-container.sh``, which runs the container's
ffmpeg through ``docker exec``). Unset, nothing is converted and such a file is refused with a
message that says which formats work. The converted file is a temporary working copy in
data/tmp (0600), removed after transcription; the original stays the playback copy.
Only for the OpenAI-compatible server: faster-whisper reads these formats itself.
"""

from __future__ import annotations

import contextlib
import os
import shlex
import subprocess
import tempfile
from pathlib import Path

from . import config, files

# libsndfile reads these; everything else needs converting first.
NATIVE = {".wav", ".flac", ".mp3", ".ogg", ".opus"}
CONVERT_TIMEOUT = 600.0
FORMATS_ZH = "wav、mp3、ogg、flac"


class FormatError(Exception):
    """A recording the server cannot read and that could not be converted."""

    def __init__(self, message: str, zh: str):
        super().__init__(message)
        self.zh = zh


def needs_conversion(path: Path) -> bool:
    return config.ASR_BACKEND == "openai" and path.suffix.lower() not in NATIVE


@contextlib.contextmanager
def readable(path: Path):
    """Yields a path the speech-to-text server can read: ``path`` itself, or a temporary WAV
    converted from it (removed when the block ends, also on failure)."""
    if not needs_conversion(path):
        yield path
        return
    cmd = config.CONVERT_CMD.strip()
    if not cmd:
        raise FormatError(f"{path.suffix} is not read by the speech-to-text server and HAVEN_CONVERT_CMD is not set",
                          f"語音轉寫服務不能直接讀取 {path.suffix} 檔，這台主機也沒有設定轉檔。請改用 {FORMATS_ZH} 格式上傳。")
    fd, out = tempfile.mkstemp(suffix=".wav", prefix="convert-", dir=files.temp_dir())
    out_path = Path(out)
    try:
        with open(path, "rb") as src, os.fdopen(fd, "wb") as dst:
            try:
                done = subprocess.run(shlex.split(cmd), stdin=src, stdout=dst, stderr=subprocess.PIPE,
                                      timeout=CONVERT_TIMEOUT, check=False)
            except (OSError, subprocess.TimeoutExpired) as e:
                raise FormatError(f"conversion did not run: {type(e).__name__}",
                                  f"轉檔失敗（{path.suffix}）。請改用 {FORMATS_ZH} 格式上傳。") from None
        if done.returncode != 0 or out_path.stat().st_size < 44:  # 44 bytes: a WAV header and no audio
            raise FormatError(f"conversion failed with exit code {done.returncode}",
                              f"這個錄音檔無法轉檔（{path.suffix}），可能已損壞或不是錄音。請改用 {FORMATS_ZH} 格式上傳。")
        yield out_path
    finally:
        with contextlib.suppress(OSError):
            out_path.unlink()

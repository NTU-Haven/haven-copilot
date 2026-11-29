#!/bin/bash
# HAVEN_CONVERT_CMD for the B70: reads a recording on stdin, writes 16 kHz mono WAV on stdout,
# using the ffmpeg inside the vLLM Whisper container (the host has no ffmpeg). See haven/audio_convert.py.
#
#   HAVEN_CONVERT_CMD="bash scripts/ffmpeg-in-container.sh"   (scripts/b70-haven.sh sets it)
#
# The recording is copied into the container's /tmp for ffmpeg to read (an .m4a needs a seekable
# file) and removed when ffmpeg ends. The same container already receives the audio to transcribe it.
# HAVEN_FFMPEG_CONTAINER picks another container (default vllm-asr).
exec docker exec -i "${HAVEN_FFMPEG_CONTAINER:-vllm-asr}" sh -c \
  'f=$(mktemp); trap "rm -f \"$f\"" EXIT; cat > "$f" && ffmpeg -hide_banner -loglevel error -nostdin -i "$f" -vn -ac 1 -ar 16000 -f wav pipe:1'

[13:41:47] step 1 ok: environment in docs/deploy/b70-dual-20261204-1341/environment.txt, image vllm/vllm-openai-xpu@sha256:e2ab50957fc309d3fb110e6331ab8bfb7dd4f0074df41cbbf0bc3c64c8bc0e52
[13:41:47] starting vllm-asr: openai/whisper-large-v3-turbo as whisper on card 1, :8001, util 0.12, args: --max-model-len 448
[13:43:54]   vllm-asr answering on :8001 after 120 s
[13:43:54] starting vllm-qwen3-asr: Qwen/Qwen3-ASR-1.7B as qwen3-asr on card 1, :8002, util 0.3, args: --max-model-len 8192
[13:46:01]   vllm-qwen3-asr answering on :8002 after 120 s
[13:46:01] starting vllm-haven: Qwen/Qwen3-32B-AWQ as qwen3-32b-awq on card 0, :8000, util 0.9, args: --max-model-len 32768 --kv-cache-dtype fp8
[13:48:08]   vllm-haven answering on :8000 after 120 s
[13:48:30] step 4: requests in docs/deploy/b70-dual-20261204-1341/requests.txt
[13:48:31] step 5: card memory recorded
[13:48:31] summary: docs/deploy/b70-dual-20261204-1341.md (logs in docs/deploy/b70-dual-20261204-1341/)

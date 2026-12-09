# Intel Arc Pro B70 硬體整合與模型部署配置

本文只引用 repo 內既有的 log 與結果檔。所有實機紀錄來自主辦方提供的 Intel 雲端主機（JupyterLab 存取，無 SSH），時間為 2026-11-07～2026-12-01。

## 1. 整合方式一句話

**Haven（Python 標準函式庫）不直接操作 GPU。** 三個模型各跑在一個 `vllm/vllm-openai-xpu:v0.26.0` 容器裡，由 vLLM 的 XPU 後端（oneAPI／Level Zero，`xe` 核心驅動）在 Arc Pro B70 上推論；Haven 以 OpenAI 相容 HTTP 呼叫 `127.0.0.1` 上的這三個服務（`haven/llm.py` `OpenAICompatLLM`，所有連線經 `assert_local` 限制在 loopback／RFC1918）。所以在 Haven 的 Python 程式裡找不到 IPEX 或 XPU 程式碼，這是設計，不是遺漏。

## 2. 實機環境（2026-11-27 紀錄）

來源：[deploy/b70-dual-20261127-1733/environment.txt](deploy/b70-dual-20261127-1733/environment.txt)

| 項目 | 值 |
| --- | --- |
| GPU | 2× `Intel(R) Arc(TM) Pro B70 Graphics`（`xpu-smi discovery`，PCI 0000:17:00.0、0000:ba:00.0） |
| OS／kernel | Ubuntu 26.04.1 LTS，7.0.0-34-generic，`xe.ko` 驅動 |
| GPU runtime 套件 | intel-opencl-icd／libze-intel-gpu1 26.22.38646.7，libze1 1.28.6，xpu-smi 2.0.0 |
| Docker | 29.8.1 |
| 推論映像檔 | `vllm/vllm-openai-xpu@sha256:e2ab50957fc309d3fb110e6331ab8bfb7dd4f0074df41cbbf0bc3c64c8bc0e52`（v0.26.0，[image-digest.txt](deploy/b70-dual-20261127-1733/image-digest.txt)） |

## 3. 模型與部署配置

| 服務 | 模型（Hugging Face id） | 埠 | 雙卡版型（2026-11-27 起使用） | 單卡版型（batch 9／10 量測時） |
| --- | --- | --- | --- | --- |
| 紀錄模型 | `Qwen/Qwen3-32B-AWQ`（4-bit） | 8000 | card 0，util 0.9，context 32768，fp8 KV cache | card 0，util 0.8，context 32768，fp8 KV cache |
| 語音轉寫 | `openai/whisper-large-v3-turbo` | 8001 | card 1，util 0.12，`--max-model-len 448` | card 0，util 0.12 |
| 轉寫用字修正（`HAVEN_ASR_REFINE`） | `Qwen/Qwen3-ASR-1.7B` | 8002 | card 1，util 0.3 | 當時未使用 |
| Haven | – | 8765 | – | – |

共同參數（`scripts/b70-vllm.sh`）：`--dtype=bfloat16 --enforce-eager --async-scheduling --block-size 64`，容器內先 `source /opt/intel/oneapi/setvars.sh`，`--device /dev/dri`，以 `ZE_AFFINITY_MASK` 指定卡。`OFFLINE=1`（`HF_HUB_OFFLINE`、`TRANSFORMERS_OFFLINE`）、`PRIVILEGED=0`、`VLLM_NO_USAGE_STATS=1`、`DO_NOT_TRACK=1`。完整容器指令列在 [deploy/b70-dual-20261127-1733.md](deploy/b70-dual-20261127-1733.md)「Container command lines」。

Haven 端的呼叫設定：Qwen3 以 `chat_template_kwargs.enable_thinking=False` 呼叫，`_parse_json` 去掉 `<think>` 區塊；長逐字稿每 60 段一份、同時 4 份（`HAVEN_WRITE_PARALLEL`）。

為什麼要 32 GB：單卡版型下 Whisper 與 Qwen3-32B-AWQ 同卡，權重 18.14 GiB，整卡峰值 30.8 GiB（batch 9）。4 間晤談室同時處理 49.5 分鐘逐字稿時，每份切成 60 段，所以 32k context 的 KV cache 夠用（RESULTS.md batch 9 段落）。

## 4. 部署腳本

| 腳本 | 用途 |
| --- | --- |
| [scripts/b70-deploy.sh](../scripts/b70-deploy.sh) | 依 `LAYOUT=dual|single` 啟動三個 vLLM 容器，並寫一份部署紀錄 `docs/deploy/b70-<layout>-<time>.md`（驅動、`xpu-smi`、image digest、每個服務一次請求、記憶體、容器指令） |
| [scripts/b70-vllm.sh](../scripts/b70-vllm.sh) | 啟動單一 vLLM XPU 容器（被 deploy 呼叫） |
| [scripts/b70-haven.sh](../scripts/b70-haven.sh) | 在 B70 上啟動 Haven，設定 JupyterLab proxy 需要的 `HAVEN_HOSTNAMES` 等 |
| [scripts/b70-batch9.sh](../scripts/b70-batch9.sh)、[b70-batch10.sh](../scripts/b70-batch10.sh) | 量測批次：benchmark、verifier eval，並以 `xpu-smi --query-gpu=timestamp,utilization.gpu,power.draw,memory.used` 每秒取樣到 `monitor.csv` |
| [scripts/ffmpeg-in-container.sh](../scripts/ffmpeg-in-container.sh) | 借 vLLM 容器內的 ffmpeg 把 m4a／webm 轉成 WAV（`HAVEN_CONVERT_CMD`） |

操作手冊：[deploy/b70.md](deploy/b70.md)。

## 5. 硬體證據索引

| 要驗證的事 | 檔案 | 內容 |
| --- | --- | --- |
| 機器上真的是 B70 | [environment.txt](deploy/b70-dual-20261127-1733/environment.txt) | `xpu-smi discovery` 兩張 B70、驅動套件、kernel module |
| 三個模型用 XPU 映像檔、指定到哪張卡 | [b70-dual-20261127-1733.md](deploy/b70-dual-20261127-1733.md)「Container command lines」 | 每個容器的 `VLLM_TARGET_DEVICE=xpu`、`ZE_AFFINITY_MASK`、oneAPI `setvars.sh` 與 vLLM 參數。（同目錄的 `vllm-*-start.log` 只記了容器 id，沒有啟動輸出） |
| 每張卡用了多少記憶體 | [xpu-smi-card0.txt](deploy/b70-dual-20261127-1733/xpu-smi-card0.txt)、[xpu-smi-card1.txt](deploy/b70-dual-20261127-1733/xpu-smi-card1.txt) | card 0：29,161 MiB（89%）；card 1：18,672 MiB（57%） |
| 每個服務能回應 | [requests.txt](deploy/b70-dual-20261127-1733/requests.txt) | chat 0.69 秒；Whisper 處理 46 分鐘錄音 8.9 秒、553 段；Qwen3-ASR 11.0 秒 |
| 功耗與記憶體時間序列 | [b70-batch10/*/monitor.csv](b70-batch10/)、[b70-batch9/*/](b70-batch9/) | 每秒取樣；閒置約 57 W，起草時約 230 W |
| 端到端（真實模型，雙卡） | [release-gate/2026-11-28-result.md](release-gate/2026-11-28-result.md)、[xpu-20261128-0934.log](release-gate/xpu-20261128-0934.log) | 46 分鐘錄音 3 分 27 秒（QUAL）；峰值 29,697／18,672 MiB（29.0／18.2 GiB） |
| 端到端（PIE3，雙卡） | [release-gate/2026-12-04-result.md](release-gate/2026-12-04-result.md)、[xpu-20261204-1348.log](release-gate/xpu-20261204-1348.log)、[deploy/b70-dual-20261204-1341.md](deploy/b70-dual-20261204-1341.md) | 46 分鐘錄音 5 分 13 秒；峰值 29,539／18,672 MiB（28.8／18.2 GiB） |
| 量測步驟與時間線 | `b70-batch*/*/steps.md`、`timeline.md`、`summary.md` | 每一步的指令與起訖時間 |
| vLLM 伺服器端 log | `b70-batch10/*/qwen3-32b-awq-server-tail.log`、`whisper-server-tail.log` | 各批次最後 30 行左右：請求來源 127.0.0.1、吞吐量、KV cache 使用率 |
| 網路連線（依 process 列出） | [b70-batch10/20261117-0236/net-by-process.md](b70-batch10/20261117-0236/net-by-process.md) | 對外連線都屬於雲端主機自己的服務，沒有來自 vLLM、Whisper 或 Haven 的 |

## 6. 尚未在硬體上驗證

| 項目 | 狀態 |
| --- | --- |
| PIE3 議題式紀錄（目前產品預設）在 B70 上的端到端與 golden set | **已做**（2026-12-04，雙卡，`qwen3-32b-awq`，[release-gate/2026-12-04-result.md](release-gate/2026-12-04-result.md)）：端到端 5 分 13 秒、4 間同時 190.6 秒、GPU 記憶體、golden set 自動檢查；golden set 的人工審閱仍 **Pending** |
| 12-02～12-03 的新功能（量表、儀表板、caseload、UX round 3）在 B70 上的操作 | BSRS-5 量表抽屜與儀表板議題表在 2026-12-04 的流程中用過；心理師評估量表、caseload、研究 CSV 仍 **Pending** |
| 拔網路線的封包擷取 | **Pending**（只有依 process 列 socket） |
| 診所內網 LAN 模式（HTTPS、多台筆電）在 B70 上 | **Pending**（B70 上只跑過 JupyterLab proxy 路徑） |
| `--net=host`、`--ipc=host` 尚未移除；映像檔在腳本裡仍以 tag 指定 | 已知，記錄在 `scripts/b70-vllm.sh` 開頭 |

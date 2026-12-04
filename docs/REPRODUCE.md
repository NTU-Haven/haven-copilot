# 部署、環境設定與重現指南

三種環境，由輕到重。每一段寫明「這樣做能重現什麼、不能重現什麼」。所有設定都是 `HAVEN_*` 環境變數，集中在 [haven/config.py](../haven/config.py)，完整表格見 [details.md「設定」](details.md#設定)。

## 0. 需求

| 項目 | 需要什麼 |
| --- | --- |
| Haven 核心 | Python 3.10+，只用標準函式庫（不需 `pip install`） |
| 選用：靜態加密（`HAVEN_ENCRYPT=1`） | `pip install cryptography` |
| 選用：筆電上轉寫 | `pip install -r requirements-asr.txt`（faster-whisper、opencc） |
| 選用：B70 全套 | Linux、Intel GPU 驅動（`xe`）、Docker、`vllm/vllm-openai-xpu:v0.26.0`，見 [HARDWARE.md](HARDWARE.md) |

## 1. Demo 模式（任何電腦，不需 GPU）

```bash
HAVEN_LLM=demo python3 scripts/reset_demo.py     # 建立模擬個案與 demo 資料（舊 haven.db 改名保留）
HAVEN_LLM=demo python3 -m haven                  # http://127.0.0.1:8765
```

PowerShell 先設 `$env:PYTHONUTF8 = '1'` 與 `$env:HAVEN_LLM = 'demo'`。

- **能重現**：整個 UI 流程（審閱、查核攔句、修改逐字稿、簽核、匯出、量表、儀表板、caseload）、伺服器端所有規則。
- **不能重現**：模型的撰寫品質與速度。Demo 用規則引擎直接引用逐字稿。
- `reset_demo.py --no-seed`：只有原始三場示範，不建立 seed 資料。
- 不想動到 repo 的 `data/`（`data/clients.json` 有被 git 追蹤，上傳會改到它）：把 `data/clients.json` 與 `data/sessions/*.json` 複製到暫存目錄，設 `HAVEN_DATA_DIR=<該目錄>` 後再執行上面兩行。正式使用時 `HAVEN_DATA_DIR` 一律指向 repo 外。
- 帳號與權限示範：`python3 scripts/reset_demo.py --accounts` 建立一位管理者（`admin`）與兩位心理師（`wang`、`lin`），C001 指派給 `wang`、C002 指派給 `lin`。帳密在 [scripts/demo_accounts.json](../scripts/demo_accounts.json)，僅供示範。以 `wang` 登入看不到 C002，直接開它的網址得到 404；`admin` 調閱個案紀錄需填理由，授權有時限並寫入稽核紀錄。不帶 `--accounts` 時不建立也不移除帳號；要回到免登入的 demo，刪除 `data/users.json`。這些變更不要 commit。

## 2. 筆電本機模型

```bash
ollama pull qwen2.5:7b
HAVEN_LLM=ollama HAVEN_MODEL=qwen2.5:7b python3 -m haven
```

能重現真實 LLM 撰寫與查核；品質與速度不等於 B70 上的 Qwen3-32B（筆電量測見 [RESULTS.md](RESULTS.md) Laptop 一節，2026-11-03，修正前）。

## 3. Intel Arc Pro B70 全套

```bash
bash scripts/b70-deploy.sh                       # 雙卡；單卡：LAYOUT=single bash scripts/b70-deploy.sh
HAVEN_LLM=openai HAVEN_LLM_URL=http://127.0.0.1:8000 HAVEN_MODEL=qwen3-32b-awq \
HAVEN_ASR=openai HAVEN_ASR_URL=http://127.0.0.1:8001 HAVEN_ASR_MODEL=whisper \
HAVEN_ASR_REFINE=1 \
python3 -m haven
```

- 第一次在新機器上要 `OFFLINE=0` 下載權重到 `~/hf`；之後用預設的離線模式。
- 部署腳本會寫一份 `docs/deploy/b70-<layout>-<time>.md`，可和 [2026-11-27 的紀錄](deploy/b70-dual-20261127-1733.md) 比對。
- 主辦方主機只能經 JupyterLab proxy 存取：用 `bash scripts/b70-haven.sh`，細節與陷阱見 [deploy/b70.md §3b](deploy/b70.md) 與 [solutions/loopback-trust.md](solutions/loopback-trust.md)。

## 4. 測試

```bash
python3 -m unittest discover -s tests -v                       # 全部；測試強制 HAVEN_LLM=demo
python3 -m unittest discover -s tests -p test_signing.py       # 單一檔案（必須經 discover -s tests）
```

Windows 已知現象：5 個檢查 POSIX 檔案權限（0600／0700）的測試在 NTFS 上失敗；沒裝 `cryptography`／`opencc` 時相關測試 skip。2026-12-04 的實跑結果：[test-results/2026-12-04.md](test-results/2026-12-04.md)。

## 5. 重現量測

| 量測 | 指令 | 輸出 | 需要 |
| --- | --- | --- | --- |
| 各 agent 耗時、多間晤談室並行 | `python3 scripts/benchmark.py --repeat 3 --rooms 4` | `docs/benchmarks/<label>.md/.json/-review.csv` | 模型伺服器 |
| Verifier 回歸 | `python3 scripts/verifier_eval.py` | `docs/verifier-eval/` | 無（規則層）；有模型時含 LLM 層 |
| Golden set 品質 | `python3 scripts/golden_eval.py --template PIE3 --label <label>` | `docs/golden/<label>-<time>.md/.json` | 模型伺服器 |
| ASR 字元錯誤率 | `python3 scripts/asr_eval.py`（說明見 [asr-eval/README.md](asr-eval/README.md)） | `docs/asr-eval/` | Whisper 伺服器與錄音檔 |
| 端到端驗收 | [release-gate/README.md](release-gate/README.md) 的步驟 | `docs/release-gate/<date>-result.md` | B70 |

注意：
- `golden_eval.py` 不帶 `--template` 時用 QUAL，而產品只開放 PIE3，會得到 `TemplateNotEnabled`（2026-12-04 規則引擎乾跑確認）。要跑 PIE3 一律加 `--template PIE3`；要跑 QUAL 比較時另設 `HAVEN_TEMPLATES=PIE3,QUAL`。
- `benchmark.py` 用預設範本（PIE3），但輸出檔不記錄範本與 commit，量測時要另外記下。
- 用來量測 ASR 的 46 分鐘合成錄音（`L50-tts.ogg`）不在 repo 內。
- 模型 revision 沒有固定（以 Hugging Face id 指定），映像檔 digest 已記錄於部署紀錄。

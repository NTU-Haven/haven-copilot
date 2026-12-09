# 證據索引

「要驗證 X，就看這個檔案。」每一列是一項主張、它的證據等級、以及可直接打開的程式碼、測試、log 或結果檔。等級定義見 [README](../README.md#評審快速導覽)：**B70 實測**、**自動測試**、**Pending**。

程式版本：本索引對應 `main` @ `ae6e1e1`（2026-12-04）。B70 證據的 commit 寫在各列。

## A. 硬體整合（Intel Arc Pro B70）

| # | 主張 | 等級 | 證據 |
| --- | --- | --- | --- |
| A1 | 部署機器有兩張 Arc Pro B70，`xe` 驅動 | B70 實測 | [deploy/b70-dual-20261127-1733/environment.txt](deploy/b70-dual-20261127-1733/environment.txt) |
| A2 | 三個模型以 vLLM 0.26.0 XPU 映像檔執行，映像檔 digest 有記錄 | B70 實測 | [deploy/b70-dual-20261127-1733.md](deploy/b70-dual-20261127-1733.md)（Container command lines）、[image-digest.txt](deploy/b70-dual-20261127-1733/image-digest.txt) |
| A3 | 雙卡配置：Qwen3-32B card 0、Whisper + Qwen3-ASR card 1 | B70 實測（f32b9f6） | [xpu-smi-card0.txt](deploy/b70-dual-20261127-1733/xpu-smi-card0.txt)、[xpu-smi-card1.txt](deploy/b70-dual-20261127-1733/xpu-smi-card1.txt)、[requests.txt](deploy/b70-dual-20261127-1733/requests.txt) |
| A4 | 單卡同時放 Whisper 與 Qwen3-32B，峰值 30.8 GiB | B70 實測（9829a27） | [b70-batch9/20261114-0742/summary.md](b70-batch9/20261114-0742/summary.md) |
| A5 | 功耗與記憶體每秒取樣 | B70 實測 | [b70-batch10/20261116-1803/monitor.csv](b70-batch10/20261116-1803/monitor.csv)；取樣程式 [scripts/b70-batch10.sh](../scripts/b70-batch10.sh) |
| A6 | Haven 以 OpenAI 相容 HTTP 呼叫 vLLM，Python 端沒有 XPU 程式碼 | 程式碼 | [haven/llm.py](../haven/llm.py) `OpenAICompatLLM` |
| A7 | 部署與啟動腳本 | 程式碼 + B70 實測 | [scripts/b70-deploy.sh](../scripts/b70-deploy.sh)、[b70-vllm.sh](../scripts/b70-vllm.sh)、[b70-haven.sh](../scripts/b70-haven.sh)；手冊 [deploy/b70.md](deploy/b70.md) |

## B. 端到端功能

| # | 主張 | 等級 | 證據 |
| --- | --- | --- | --- |
| B1 | 46 分鐘錄音經真實模型 3 分 27 秒可審閱 | B70 實測 | [release-gate/2026-11-28-result.md](release-gate/2026-11-28-result.md)、[xpu-20261128-0934.log](release-gate/xpu-20261128-0934.log) |
| B2 | 會後口述、iPhone m4a、Chrome webm 轉檔後轉寫 | B70 實測（a29da80） | 同上（C002-S07／S08、失敗與處理第 1 點）；[haven/audio_convert.py](../haven/audio_convert.py) |
| B3 | 簽核後錄音清除、匯出、他人個案 404、登出再登入狀態保留 | B70 實測（使用者操作回報） | 同上「流程檢查」 |
| B4 | 上傳 → 202 job → 輪詢；重啟後 job 標記 interrupted、可重試 | 自動測試 | [haven/jobs.py](../haven/jobs.py)；`tests/test_jobs.py` |
| B5 | PIE3 議題式紀錄（產生、合併、編輯結構、簽核規則、匯出） | 自動測試 | [haven/templates.py](../haven/templates.py)、[haven/agents/writer.py](../haven/agents/writer.py)、[web/issues.js](../web/issues.js)；`tests/test_pie3.py`、`test_pie3_rules.py`、`test_pie_merge.py`、`test_default_template.py` |
| B6 | PIE3 在 B70 上用真實模型：上傳 → 草稿 → 修正 → 確認紀錄 → 匯出（含 BSRS-5 抽屜、儀表板議題表） | B70 實測（2026-12-04，ae6e1e1；46 分鐘合成錄音 5 分 13 秒可審閱） | [release-gate/2026-12-04-result.md](release-gate/2026-12-04-result.md)、[2026-12-04-db-timings.txt](release-gate/2026-12-04-db-timings.txt)、[xpu-20261204-1348.log](release-gate/xpu-20261204-1348.log) |
| B7 | BSRS-5／心理師評估量表 | 自動測試 | [haven/assessments.py](../haven/assessments.py)、[web/assessments.js](../web/assessments.js)；`tests/test_assessments.py`、`test_clinician6.py`、`test_ux3_09.py`、`test_ux3_10.py` |
| B8 | 個案儀表板、議題 × 次數表、caseload 總覽 | 自動測試 | [haven/dashboard.py](../haven/dashboard.py)、[haven/caseload.py](../haven/caseload.py)；`tests/test_dashboard.py`、`test_caseload.py`、`test_demo_seed.py` |
| B9 | 研究用 CSV（HMAC 代碼、不含姓名與逐字稿） | 自動測試 | [haven/research.py](../haven/research.py)；`tests/test_research_csv.py` |
| B10 | Demo seed（3 位個案，簽核走真實路由） | 自動測試 | [scripts/demo_seed.py](../scripts/demo_seed.py)；`tests/test_demo_seed.py` |

## C. 查核與 Human-in-the-loop

| # | 主張 | 等級 | 證據 |
| --- | --- | --- | --- |
| C1 | 規則層攔下數字、時間、代名詞、否定、風險錯誤 | 自動測試 + eval | [haven/agents/verifier.py](../haven/agents/verifier.py)；[verifier-eval/rules-only.md](verifier-eval/rules-only.md)；`tests/test_verifier_writer.py` |
| C2 | 含模型層：30/30 錯句攔下、1/18 對句誤攔 | B70 實測（回歸題） | [verifier-eval/b70-qwen3-32b-awq-20261116-1803.md](verifier-eval/b70-qwen3-32b-awq-20261116-1803.md)；題目 [data/verifier_eval/cases.json](../data/verifier_eval/cases.json) |
| C3 | 簽核由伺服器重新查核，忽略瀏覽器送來的狀態 | 自動測試 | [haven/signing.py](../haven/signing.py)、`server.Handler._sign`；`tests/test_signing.py` |
| C4 | 判斷性欄位不送模型 | 自動測試 | `templates.py` 的 `ai_mode="human_only"`；`tests/test_pie3.py`、`test_qual.py` |
| C5 | 逐字稿修改後須重新核對才可簽核 | 自動測試 + B70 實測流程 | [haven/transcript_edit.py](../haven/transcript_edit.py)；`tests/test_transcript_edit.py`；release gate |
| C6 | Golden set：必含事實引用、禁用詞自動檢查 | B70 實測（QUAL、PIE v2；AI 初審，非臨床審閱） | [golden/README.md](golden/README.md)、[golden/pie-v2-review-20261201.md](golden/pie-v2-review-20261201.md)；資料 `data/golden/` |
| C7 | 心理師臨床審閱 | **Pending** | review CSV 在 [benchmarks/](benchmarks/)（`*-review.csv`），尚未審閱 |

## D. 隱私與資安

| # | 主張 | 等級 | 證據 |
| --- | --- | --- | --- |
| D1 | 只連 loopback／內網，不走 proxy、不跟 redirect | 自動測試 | [haven/llm.py](../haven/llm.py) `assert_local`；`tests/test_privacy.py` |
| D2 | B70 量測期間沒有來自 vLLM／Whisper／Haven 的對外連線（依 process 列 socket） | B70 實測 | [b70-batch10/20261117-0236/net-by-process.md](b70-batch10/20261117-0236/net-by-process.md) |
| D3 | 拔網路線的封包擷取 | **Pending** | – |
| D4 | `X-Haven` header、Host 檢查、CSP | 自動測試 | [haven/server.py](../haven/server.py)；`tests/test_privacy.py`、`test_security_acceptance.py` |
| D5 | 帳號與個案隔離 | 自動測試 + B70 實測流程 | [haven/accounts.py](../haven/accounts.py)；`tests/test_own_client.py`、`test_accounts.py` |
| D6 | 靜態加密、locked mode | 自動測試（需 `cryptography`） | [haven/crypto.py](../haven/crypto.py)、[haven/unlock.py](../haven/unlock.py)；`tests/test_encryption.py`、`test_locked_mode.py` |
| D7 | Hash-chain 稽核，改列或刪列可偵測 | 自動測試 | [haven/store.py](../haven/store.py) `verify_audit`、[scripts/verify_audit.py](../scripts/verify_audit.py)；`tests/test_privacy.py` |
| D8 | 錄音生命週期 | 自動測試 + B70 實測流程 | [haven/audio.py](../haven/audio.py)、[haven/playback.py](../haven/playback.py)；`tests/test_audio.py`、`test_playback.py` |
| D9 | git 只追蹤模擬資料 | 自動測試 | [.gitignore](../.gitignore)、[scripts/pre_commit_check.py](../scripts/pre_commit_check.py) |

## E. 效能（數字與但書見 [BENCHMARK.md](BENCHMARK.md)）

| # | 主張 | 等級 | 證據 |
| --- | --- | --- | --- |
| E1 | 46 分鐘合成錄音到草稿 4.4 分鐘（單卡） | B70 實測（9c8a857，SOAP） | [b70-batch10/20261117-0236/summary.md](b70-batch10/20261117-0236/summary.md) |
| E2 | 4 間晤談室同時 148.5 s | B70 實測（a91c85e，SOAP，單卡） | [benchmarks/b70-qwen3-32b-awq-L50-4rooms-20261116-1803.md](benchmarks/b70-qwen3-32b-awq-L50-4rooms-20261116-1803.md) |
| E2b | PIE3：4 間晤談室同時 190.6 s | B70 實測（ae6e1e1，PIE3，雙卡） | [benchmarks/b70-qwen3-32b-awq-pie3-L50-4rooms-20261204-1355.md](benchmarks/b70-qwen3-32b-awq-pie3-L50-4rooms-20261204-1355.md) |
| E2c | PIE3 golden set 自動檢查（必含事實 58/61） | B70 實測（ae6e1e1），未經人工審閱 | [golden/b70-qwen3-32b-pie3-20261204-134917.md](golden/b70-qwen3-32b-pie3-20261204-134917.md) |
| E3 | 字元錯誤率 7.5%（合成語音） | B70 實測 | [asr-eval/b70-whisper-L50-tts-20261117-0236.md](asr-eval/b70-whisper-L50-tts-20261117-0236.md) |
| E4 | 每次量測的原始 log 與步驟 | B70 實測 | `b70-batch9/*/`、`b70-batch10/*/`（`steps.md`、`timeline.md`、`*.out`、`monitor.csv`） |

## F. 測試與截圖

| # | 項目 | 狀態 | 證據 |
| --- | --- | --- | --- |
| F1 | 全部自動測試（Windows 11，2026-12-04） | 已執行 | [test-results/2026-12-04.md](test-results/2026-12-04.md) |
| F2 | 在 Linux、裝齊 `cryptography`／`opencc` 的完整測試 | **Pending** | – |
| F3 | 現行 UI 產品截圖（demo 模式，6 張） | 已擷取（2026-12-04） | [screenshots/](screenshots/)；嵌入於 [README](../README.md#畫面) |
| F4 | Demo 影片 | **Pending**（有腳本 [video-script.md](video-script.md)，release gate 的備援影片不在 repo） | – |

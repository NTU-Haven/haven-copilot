# 效能與品質量測報告

本報告是評審版的架構：每一列標明日期、程式版本、範本與來源檔。數字只從 repo 內的結果檔抄出，不換算、不外推；完整明細、定義與每次量測的但書見 [RESULTS.md](RESULTS.md)。尚未量測的項目標 **Pending**，不填任何數字。

## 1. 量測環境

| 項目 | 值 |
| --- | --- |
| 硬體 | Intel Arc Pro B70 32GB（主辦方雲端主機，2 張；batch 9／10 只用 1 張，release gate 用 2 張） |
| 推論 | vLLM 0.26.0 XPU 容器（[HARDWARE.md](HARDWARE.md)） |
| 模型 | Qwen3-32B-AWQ（紀錄、說話者、查核），whisper-large-v3-turbo（轉寫），Qwen3-ASR-1.7B（release gate 起） |
| 素材 | 全部是模擬劇本。「錄音」是 C002-L50 劇本以 macOS 合成語音朗讀（46 分鐘，不在 repo 內），不是真人晤談 |
| 量測工具 | `scripts/benchmark.py`、`verifier_eval.py`、`golden_eval.py`、`asr_eval.py`；功耗與記憶體用 `xpu-smi` 每秒取樣 |

## 2. 指標定義

- **草稿時間**：writer + verifier，從已完成的逐字稿開始，不含轉寫。
- **錄音到草稿**：轉寫 + 說話者 + 草稿，或 release gate 的 job 建立到完成。
- **通過查核**：被標為有依據的句子比例。**不是準確率**：未通過的句子可能是真錯，也可能是被誤攔的正確句，兩者尚未由心理師區分。
- **Verifier 回歸**：團隊自寫的 48 句（30 錯、18 對），攔下幾句錯句、誤攔幾句對句。
- **功耗**：整張卡的 `power.draw`，不是整台機器。

## 3. 結果（現有）

### 3.1 速度與資源

| 指標 | 結果 | 日期／commit | 範本 | 版型 | 來源 |
| --- | --- | --- | --- | --- | --- |
| 46 分鐘錄音到可審閱草稿（job 建立 → 完成） | **5 分 13 秒**（轉寫＋說話者約 132 s，writer 149.1 s，verifier 31.9 s） | 2026-12-04，ae6e1e1 | **PIE3**（`results.template_id`） | 雙卡 | [release-gate/2026-12-04-result.md](release-gate/2026-12-04-result.md)、[2026-12-04-db-timings.txt](release-gate/2026-12-04-db-timings.txt) |
| 同上 | 3 分 27 秒（writer 61.1 s，verifier 15.5 s） | 2026-11-28，commit 未記錄（9c1b9b1 前後） | QUAL（當時程式預設，未另外記錄） | 雙卡 | [release-gate/2026-11-28-result.md](release-gate/2026-11-28-result.md) |
| 46 分鐘錄音到草稿（Whisper + 說話者 + 草稿） | 262 s（4.4 分） | 2026-11-17，9c8a857 | SOAP | 單卡 | [b70-batch10/20261117-0236/summary.md](b70-batch10/20261117-0236/summary.md) |
| 49.5 分鐘逐字稿草稿，1 間 | 98.1 s | 2026-11-16，a91c85e | 同上 | 單卡 | [benchmarks/b70-qwen3-32b-awq-L50-20261116-1803.md](benchmarks/b70-qwen3-32b-awq-L50-20261116-1803.md) |
| 同上，4 間同時 | 148.5 s | 同上 | 同上 | 單卡 | [benchmarks/b70-qwen3-32b-awq-L50-4rooms-20261116-1803.md](benchmarks/b70-qwen3-32b-awq-L50-4rooms-20261116-1803.md) |
| 4 間同時、旁邊同時轉寫錄音 | 133.9 s | 2026-11-17，9c8a857 | 同上 | 單卡 | [benchmarks/b70-qwen3-32b-awq-L50-4rooms-asrload-20261117-0236.md](benchmarks/b70-qwen3-32b-awq-L50-4rooms-asrload-20261117-0236.md) |
| 起草時功耗／峰值記憶體 | 228–241 W／30.6 GiB（閒置約 57 W） | 2026-11-16 | – | 單卡 | [b70-batch10/20261116-1803/monitor.csv](b70-batch10/20261116-1803/monitor.csv)、[summary.md](b70-batch10/20261116-1803/summary.md) |
| 49.5 分鐘逐字稿草稿，1 間／4 間同時 | 134.7 s／**190.6 s** | 2026-12-04，ae6e1e1 | **PIE3** | 雙卡 | [benchmarks/b70-qwen3-32b-awq-pie3-L50-4rooms-20261204-1355.md](benchmarks/b70-qwen3-32b-awq-pie3-L50-4rooms-20261204-1355.md) |
| 雙卡記憶體（全部載入） | card 0 29,161 MiB／card 1 18,672 MiB | 2026-11-27，f32b9f6；2026-12-04 相同 | – | 雙卡 | [deploy/b70-dual-20261127-1733.md](deploy/b70-dual-20261127-1733.md)、[deploy/b70-dual-20261204-1341.md](deploy/b70-dual-20261204-1341.md) |
| 雙卡起草期間峰值（記憶體／功耗） | card 0 29,539 MiB、264–304 W；card 1 18,672 MiB | 2026-12-04 | PIE3 | 雙卡 | [release-gate/xpu-20261204-1348.log](release-gate/xpu-20261204-1348.log) |

（範本欄的依據：benchmark 與 release gate 的輸出檔都不記錄範本。2026-12-04 的 PIE3 端到端取自 `results.template_id`；同日 benchmark 的 PIE3 來自 commit ae6e1e1 的預設範本。batch 10 的 SOAP 來自 commit a91c85e 的 `Orchestrator.process_session(template="SOAP")` 預設；release gate 的 QUAL 來自 9c1b9b1／a29da80 的 `HAVEN_DEFAULT_TEMPLATE` 預設，前提是當時沒有另外設定該變數。）

### 3.2 轉寫

| 指標 | 結果 | 日期／commit | 來源 |
| --- | --- | --- | --- |
| Whisper 字元錯誤率，46 分鐘合成錄音（轉繁體後） | 7.5%，轉寫 9.6 s | 2026-11-17，9c8a857 | [asr-eval/b70-whisper-L50-tts-20261117-0236.md](asr-eval/b70-whisper-L50-tts-20261117-0236.md) |
| 說話者推測正確 | 530/553 段（96%），116 s | 同上 | 同上、[b70-batch10/20261117-0236/summary.md](b70-batch10/20261117-0236/summary.md) |
| 真人朗讀 23 秒片段 | 字元錯誤率 14.1% | 2026-11-10（修正前） | [asr-eval/b70-whisper-turbo-real-voices.md](asr-eval/b70-whisper-turbo-real-voices.md) |
| Whisper vs Qwen3-ASR 比較 | 見評估文件 | 2026-11-27 | [specs/asr-qwen3-evaluation.md](specs/asr-qwen3-evaluation.md)、[asr-eval/](asr-eval/) |

### 3.3 品質（回歸與自動檢查，不是臨床準確率）

| 指標 | 結果 | 日期／版本 | 範本 | 來源 |
| --- | --- | --- | --- | --- |
| Verifier 回歸（含模型層，擴充後 73 句） | 44/47 錯句攔下（94%），2/26 對句誤攔（8%） | 2026-12-04，verifier 2026.12-2 | – | [verifier-eval/b70-qwen3-32b-awq-20261204-1401.md](verifier-eval/b70-qwen3-32b-awq-20261204-1401.md) |
| Verifier 回歸（含模型層） | 30/30 錯句攔下，1/18 對句誤攔 | 2026-11-16，rules 2026.11-5 之後 | – | [verifier-eval/b70-qwen3-32b-awq-20261116-1803.md](verifier-eval/b70-qwen3-32b-awq-20261116-1803.md) |
| Verifier 回歸（只有規則層） | 28/30，2/18 | 2026-11-12 | – | [verifier-eval/rules-only.md](verifier-eval/rules-only.md) |
| 49.5 分鐘逐字稿通過查核，9 次 | 74–94%，中位數 80% | 2026-11-16 | 同 3.1 | [b70-batch10/20261116-1803/summary.md](b70-batch10/20261116-1803/summary.md) |
| Golden set 必含事實被引用 | 58/61；200 句中 verifier 支持 175、弱 8、無依據 17（12 句是佔位句「待心理師填寫」）；標籤「不可寫入」樣式命中 7 處 | 2026-12-04，ae6e1e1 | **PIE3** | [golden/b70-qwen3-32b-pie3-20261204-134917.md](golden/b70-qwen3-32b-pie3-20261204-134917.md)（只有自動檢查，人工審閱表未填） |
| Golden set 必含事實被引用 | 61/61 | 2026-12-01，6f5f38a | PIE v2 | [golden/pie-v2-review-20261201.md](golden/pie-v2-review-20261201.md) |
| Golden set 未引用的禁用詞（診斷、風險分級、分數） | 0 | 同上 | PIE v2、QUAL | 同上 |
| Golden set 必含事實被引用 | 48/61 | 2026-12-01 | QUAL | [golden/b70-qwen3-32b-qual-base-20261201-155243.md](golden/b70-qwen3-32b-qual-base-20261201-155243.md) |

Golden set 的逐句審閱是由 Claude 做的初審，不是心理師；AC-01（臨床審閱通過）**尚未通過**。

## 4. Pending

| 項目 | 為什麼重要 | 需要 | 狀態 |
| --- | --- | --- | --- |
| PIE3 golden set 的逐句人工審閱 | 自動檢查只找出可疑處（2026-12-04 的 7 處標籤樣式命中都被 verifier 放行） | 審閱者 | **Pending** |
| 12-02～12-03 新功能（量表、儀表板、caseload）在 B70 上操作 | 只在規則引擎下驗證 | B70 | **Pending** |
| 心理師審閱 review CSV（區分真錯與誤攔） | 才能把「通過查核」變成準確率 | 臨床審閱者 | **Pending** |
| 真人錄音 ≥ 10 分鐘 | 7.5% 來自乾淨的合成語音 | 錄音素材 | **Pending** |
| 拔網路線的封包擷取 | 「0 對外連線」目標 | B70 | **Pending** |
| 台語 | 未評估，Haven 不宣稱支援 | – | **Pending** |

## 5. 新增一次量測時要記錄的欄位

日期（UTC）、`git rev-parse --short HEAD`、範本 id（`HAVEN_DEFAULT_TEMPLATE` 或 `--template`）、`VERIFIER_VERSION`、版型（single／dual）、模型與 util、素材（場次 id、長度、合成或真人）、重複次數、來源檔路徑。`benchmark.py` 的輸出不含範本與 commit，要手動寫進結果檔或 RESULTS.md。

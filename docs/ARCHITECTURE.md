# 系統架構、資料流與程式碼索引

依據：`main` @ `ae6e1e1` 的程式碼。行號會隨修改移動，以函式名稱為準。更細的規則（每個欄位、每條路由）見 [AGENTS.md](../AGENTS.md) 的 Architecture 一節與 [details.md](details.md#運作方式)。

## 1. 元件

```mermaid
flowchart TB
    subgraph Browser[瀏覽器（原生 JS，嚴格 CSP）]
        APP[web/app.js 與各模組]
    end
    subgraph Haven[Haven：Python 標準函式庫，單一程序]
        SRV[haven/server.py<br/>ThreadingHTTPServer、路由、檢查]
        JOB[haven/jobs.py<br/>背景 worker]
        ORC[haven/orchestrator.py]
        AG[haven/agents/<br/>writer · verifier · speakers · risk · outcome]
        SIGN[haven/signing.py]
        STORE[(haven/store.py<br/>SQLite data/haven.db)]
        FILES[(data/sessions/*.json<br/>data/audio/)]
        LLM[haven/llm.py<br/>只連 loopback／RFC1918]
    end
    subgraph Models[模型伺服器（Intel Arc Pro B70，vLLM XPU 容器）]
        Q[Qwen3-32B-AWQ :8000]
        W[Whisper large-v3-turbo :8001]
        QA[Qwen3-ASR-1.7B :8002]
    end
    APP -- "HTTP，X-Haven: 1" --> SRV
    SRV --> JOB --> ORC --> AG
    SRV --> SIGN --> STORE
    AG --> STORE
    JOB --> FILES
    AG --> LLM
    JOB --> LLM
    LLM -- "OpenAI 相容 HTTP" --> Q & W & QA
```

重點：**Haven 本身不載入 GPU，也沒有 XPU／IPEX 程式碼。** GPU 推論全部在 vLLM XPU 容器內；Haven 透過 OpenAI 相容 HTTP 呼叫（`haven/llm.py` 的 `OpenAICompatLLM`）。硬體細節見 [HARDWARE.md](HARDWARE.md)。

## 2. 一次晤談的資料流

| 步驟 | 發生什麼 | 程式碼 |
| --- | --- | --- |
| 1. 上傳或錄音 | `POST /api/upload`，或 `/api/recordings` → `chunk` → `finish`；音檔寫入 `data/tmp/`，回 **202 + job id**；需勾選同意 | `haven/server.py` `Handler._post` |
| 2. 背景轉寫 | worker 執行 `_transcribe_job`：`audio.store_file` 移到 `data/audio/`；m4a／webm 先轉 WAV；Whisper 轉寫，`HAVEN_ASR_REFINE=1` 時以 Qwen3-ASR 用字替換、保留 Whisper 的段落 id 與時間 | `server._transcribe_job`、`haven/transcript.py`、`haven/audio_convert.py`、`haven/asr_refine.py` |
| 3. 說話者 | LLM 依內容標記心理師／個案（`speaker_source="model"`，畫面顯示「推測」）；會後口述跳過 | `haven/agents/speakers.py`、`haven/recap.py` |
| 4. 草稿 | writer 依範本的 `generate` 欄位寫作，`human_only` 欄位不送模型；長逐字稿每 60 段一份平行撰寫再合併 | `haven/orchestrator.py` `Orchestrator.process_session`、`haven/agents/writer.py`、`haven/templates.py` |
| 5. 查核 | 規則層（數字、時間詞、代名詞、風險詞與否定）→ 詞彙重疊 → 一次批次 LLM 檢查；結果以逐字稿 SHA-256 + `VERIFIER_VERSION` 快取 | `haven/agents/verifier.py` |
| 6. 審閱 | 頁面輪詢 `GET /api/jobs/<id>`；心理師修改句子、逐字稿、說話者、議題結構；每次儲存帶 `base_revision`，過期回 409 | `web/app.js`、`web/issues.js`、`haven/transcript_edit.py`、`server._check_revision` |
| 7. 簽核 | 伺服器重讀逐字稿、重新查核每一句，只信任句子文字、引用、確認旗標；寫入 `signed_notes`（只能插入）與稽核列，同一交易 | `server.Handler._sign`、`haven/signing.py`、`store.sign_note` |
| 8. 匯出 | 由已簽核紀錄產生 md／txt（不含逐字稿），記一筆 `exports` | `haven/export.py` |
| 9. 錄音清除 | 簽核時、72 小時 TTL、或手動；刪除失敗記為 `cleanup_failed` 並重試 | `haven/audio.py` |

## 3. 核心程式碼索引

| 主題 | 檔案（行數） | 看什麼 |
| --- | --- | --- |
| HTTP 伺服器與路由 | `haven/server.py`（1937） | `Handler._get`、`Handler._post`、`_sign`、`_sign_locked`、`_check_revision`、`_transcribe_job`、`_logged` |
| 背景 job | `haven/jobs.py`（246） | queued → running → succeeded／failed；重啟後標記 `interrupted`；重試 |
| 流程編排 | `haven/orchestrator.py`（254） | `process_session`、`refresh` |
| 草稿撰寫 | `haven/agents/writer.py`（489） | `SYSTEM_PROMPT`、`_parse_issues`、`_merge_issues`、規則引擎 `_rule_based`／`_rule_issues` |
| 逐句查核 | `haven/agents/verifier.py`（333） | `VERIFIER_VERSION`、`rule_check`、`unbacked_clause`、`Verifier` |
| 範本登錄 | `haven/templates.py`（380） | PIE3／PIE／QUAL／SOAP／DAP 定義、`ai_mode`、議題詞彙與上限 |
| 簽核規則 | `haven/signing.py`（295） | `note_from_payload`、`parse_issues`、`check_issue_structure`、`blocking_sentences`、`check` |
| 資料庫與稽核鏈 | `haven/store.py`（328） | `_row_hash`、`_audit`、`verify_audit`、`sign_note`（`AlreadySignedError`） |
| 模型連線 | `haven/llm.py`（335） | `assert_local`、`_checked_socket`、`_NoRedirect`、`OpenAICompatLLM`、`_parse_json` |
| 語音轉寫 | `haven/transcript.py`（244）、`haven/asr_refine.py`（254） | Whisper 呼叫、Qwen3-ASR 對齊 |
| 錄音生命週期與回放 | `haven/audio.py`（320）、`haven/playback.py`（181） | 狀態機、sweep、ticket、Range |
| 加密與解鎖 | `haven/crypto.py`（197）、`haven/unlock.py` | AES-256-GCM、scrypt、locked mode |
| 帳號與權限 | `haven/accounts.py`（255） | `may_open`、管理者限時調閱 |
| 量表、儀表板、caseload、研究 CSV | `haven/assessments.py`、`dashboard.py`、`caseload.py`、`research.py` | 驗證規則、資料形狀 |
| 主機健康檢查、備份 | `haven/health.py`、`haven/backup.py` | 系統狀態頁的檢查項目 |
| 前端 | `web/app.js`（3634）與 `web/issues.js`、`assessments.js`、`dashboard.js`、`caseload.js` 等 | 所有文字以 `el()` 插入，沒有 inline script |

## 4. 測試對應

`tests/` 共 73 個測試檔（`python -m unittest discover -s tests`）。對應關係：

| 主題 | 測試檔 |
| --- | --- |
| 簽核與伺服器端重新查核 | `test_signing.py`、`test_attestation.py`、`test_bulk_keep.py` |
| Verifier 與 writer | `test_verifier_writer.py`、`test_agents.py` |
| PIE3 議題式紀錄 | `test_pie3.py`、`test_pie3_rules.py`、`test_pie_merge.py`、`test_default_template.py` |
| 隱私與安全 | `test_privacy.py`、`test_safety.py`、`test_security_acceptance.py`、`test_loopback_trust.py`、`test_own_client.py`、`test_server_robust.py` |
| 錄音與回放 | `test_audio.py`、`test_playback.py`、`test_audio_convert.py` |
| 加密、locked mode、備份 | `test_encryption.py`、`test_locked_mode.py`、`test_backup.py`、`test_restore.py` |
| 量表、儀表板、caseload、研究 CSV | `test_assessments.py`、`test_clinician6.py`、`test_dashboard.py`、`test_caseload.py`、`test_research_csv.py`、`test_demo_seed.py` |
| UI 流程 | `test_ui.py`、`test_ux3_01.py`～`test_ux3_10.py` |

最近一次執行結果：[test-results/2026-12-04.md](test-results/2026-12-04.md)。

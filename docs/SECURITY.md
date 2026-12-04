# 隱私、資安與 Human-in-the-loop 設計

本文是給評審的摘要與索引。完整描述在 [details.md「安全與隱私」](details.md#安全與隱私)，診所網路部署在 [details.md「診所網路」](details.md#診所網路)。每一項都列出實作位置與測試；「B70 實測」表示 2026-11-28 release gate 也在實機上操作過。

Haven **不宣稱**：在本機運作就合法、通過任何法規認證、或勾選同意即可免除其他義務。法條（心理師法第 25 條、個資法第 6 條）在文件中都標「待核對」。

## 1. 資料不離開診所

| 設計 | 實作 | 測試 |
| --- | --- | --- |
| 對模型與轉寫伺服器的連線只允許 loopback 或 RFC1918；名稱先解析並逐一檢查，再連到檢查過的位址；不走 proxy、不跟隨 redirect、沒有 ftp／file／data handler | `haven/llm.py` `assert_local`、`_checked_socket`、`_build_opener` | `tests/test_privacy.py`（`test_redirects_are_not_followed`、`test_connection_goes_to_the_address_that_was_checked` 等） |
| 拒絕雲端模型名稱（Ollama `-cloud`）、詢問 Ollama 模型是否遠端 | `assert_local_model` | `test_cloud_model_names_are_refused`、`test_ollama_model_served_remotely_is_refused` |
| 模型容器離線執行、關閉使用統計 | `scripts/b70-vllm.sh`：`OFFLINE=1`、`VLLM_NO_USAGE_STATS=1`、`DO_NOT_TRACK=1` | B70 實測（batch 10、部署紀錄的容器環境變數） |
| 狀態列顯示實際連線對象，不是標語 | `/api/status` | `test_status_reports_real_state` |

限制：只檢查第一跳；模型伺服器之後怎麼做 Haven 看不到。拔網路線的封包擷取 **Pending**；目前只有依 process 列 socket 的紀錄（[net-by-process.md](b70-batch10/20261117-0236/net-by-process.md)）。

## 2. Web 與存取控制

| 設計 | 實作 | 測試 |
| --- | --- | --- |
| 預設只綁 127.0.0.1；檢查 `Host`（防 DNS rebinding）；每個 `/api/*` 都要 `X-Haven: 1`；GET 不改狀態 | `haven/server.py` | `test_privacy.py`（`test_every_api_get_needs_the_header`、`test_get_does_not_draft_a_note`） |
| 嚴格 CSP、無 inline script／style；所有文字以 text 插入 | `web/app.js` `el()` | `test_ui_has_nothing_the_policy_would_block`、`test_headers_on_pages_api_and_errors` |
| 帳號：有使用者時必須登入；只能開自己的個案，其他一律 404；管理者調閱需限時授權與理由 | `haven/accounts.py` `may_open` | `test_own_client.py`、`test_accounts.py`；B70 實測（心理師 B 看不到 C002） |
| 從代理轉來的請求不視為本機（unlock、admin、`/metrics` 拒絕） | `haven/trust.py` `trusted_loopback` | `test_loopback_trust.py`；見 [solutions/loopback-trust.md](solutions/loopback-trust.md) |
| LAN 模式必須同時有帳號、TLS、`HAVEN_HOSTNAMES`、`HAVEN_ENCRYPT=1`，否則拒絕啟動 | `server.lan_problems` | `test_accounts.py`、`test_locked_mode.py` |
| 存取 log 不記 query、body、帳號或任何 id | `haven/accesslog.py` | `test_accesslog.py` |

## 3. 靜態資料

| 設計 | 實作 | 測試 |
| --- | --- | --- |
| 資料目錄 0700、檔案 0600 | `haven/files.py` `write_private` | `test_privacy.py`（在 Windows NTFS 上這幾個權限測試會失敗，是平台差異） |
| `HAVEN_ENCRYPT=1`：逐字稿、紀錄、草稿、查核快取以 AES-256-GCM 加密；金鑰由 passphrase 經 scrypt 衍生，只在記憶體 | `haven/crypto.py` | `test_encryption.py`（需 `cryptography`） |
| 斷電重開後以 locked mode 啟動，只能在本機解鎖；5 次錯誤暫停 5 分鐘 | `haven/unlock.py` | `test_locked_mode.py` |
| 原始錄音：限時保存（簽核時、72 小時 TTL、手動），刪除失敗會重試；回放用 10 分鐘 ticket | `haven/audio.py`、`haven/playback.py` | `test_audio.py`、`test_playback.py`；B70 實測（簽核後 audio 變 `deleted`） |
| git 只追蹤模擬資料；pre-commit 檢查拒絕資料庫、錄音、金鑰、非模擬逐字稿 | `.gitignore`、`scripts/pre_commit_check.py` | `test_gitignore_covers_what_haven_writes`、`test_pre_commit_check` |

限制：加密預設關閉；**原始錄音不在加密範圍內**，需全碟加密；刪除是一般刪除，不是安全抹除；帳號只有密碼，沒有第二因素。

## 4. 防止模型寫錯：Human-in-the-loop

設計原則：AI 只產生草稿；**每一句都要能追溯到逐字稿**；判斷性欄位只由人寫；簽核由伺服器決定。

| 環節 | 實作 | 測試 |
| --- | --- | --- |
| 每句引用逐字稿段落，逐句查核（規則 → 詞彙重疊 → 本機 LLM） | `haven/agents/verifier.py` | `test_verifier_writer.py`；`scripts/verifier_eval.py`（[verifier-eval/](verifier-eval/)） |
| 未通過的句子在心理師修改、刪除或確認前不能簽核 | `signing.blocking_sentences` | `test_signing.py` |
| 心理師觀察、評估與概念化、後續計畫是 `human_only`，**不送模型**；後續計畫的佔位文字未改寫前不能簽核 | `haven/templates.py`、`haven/human_fields.py` | `test_pie3.py`、`test_qual.py` |
| 簽核時伺服器重讀逐字稿、重新查核；忽略瀏覽器送來的 `status`／`support` | `server._sign`、`signing.note_from_payload` | `test_signing.py`、`test_pie3.py` `Pie3EditStructureApiTest` |
| 逐字稿改過後，引用它的句子標示「來源已修改」；心理師按「我已依目前逐字稿核對」前拒絕簽核（409 `needs_review`） | `haven/transcript_edit.py` | `test_transcript_edit.py` |
| 說話者由 LLM 推測，標「推測」直到心理師確認 | `haven/agents/speakers.py` | `test_agents.py` |
| 草稿同時編輯以 revision 保護（過期 409） | `server._check_revision` | `test_transcript_edit.py`、`test_logout_save.py` |
| 簽核後唯讀，只能新增補充紀錄；簽核與稽核列同一交易；稽核鏈可驗證 | `store.sign_note`、`store.verify_audit`、`scripts/verify_audit.py` | `test_privacy.py`（`test_3_changing_a_row_breaks_the_chain` 等） |
| 提示注入：逐字稿以 JSON 字串送模型，系統提示宣告其為資料；引用「像指令的行」的句子需心理師確認 | `writer.py`、`verifier.py` | `test_every_system_prompt_says_the_transcript_is_data`、`test_sentence_citing_an_instruction_line_waits_for_the_therapist` |
| 預設不做 AI 風險評估、診斷或治療建議；臨床輔助（風險線索、成效、Case Memory）預設關閉 | `config.CLINICAL_AIDS` | `test_clinical_aids.py` |

稽核紀錄只存 id 與計數，不存臨床內容。

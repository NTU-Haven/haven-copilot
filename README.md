# Haven 心港：在診所本機運作的心理師 AI 紀錄助手

**ASUS UGen AI League Hackathon · Workplace AI · Battlefield Thunderstorm（ASUS UGen Intel Arc Pro B70 32GB）**

Haven 把一次晤談的錄音（或心理師會後口述）轉成紀錄草稿：語音轉文字、推測說話者、依範本撰寫，**每一句都引用逐字稿行號並逐句查核**，最後由心理師確認簽核。模型跑在診所內的一台機器上（實測平台：Intel Arc Pro B70 + vLLM XPU），Haven 的程式只連到本機或診所內網的模型伺服器。

> 本 repo 的所有資料都是團隊撰寫的**模擬晤談**，不含任何真實個案資訊。

## 評審快速導覽

| 想查核 | 看這裡 |
| --- | --- |
| 每一項主張的證據（程式碼、測試、log、結果檔） | [docs/EVIDENCE.md](docs/EVIDENCE.md) |
| 系統架構、資料流、核心程式碼索引 | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Intel Arc Pro B70 硬體整合、模型部署配置 | [docs/HARDWARE.md](docs/HARDWARE.md) |
| 安裝、部署、重現步驟 | [docs/REPRODUCE.md](docs/REPRODUCE.md) |
| 隱私、資安、Human-in-the-loop | [docs/SECURITY.md](docs/SECURITY.md) |
| 效能與品質量測（含 Pending） | [docs/BENCHMARK.md](docs/BENCHMARK.md)（數據明細：[docs/RESULTS.md](docs/RESULTS.md)） |
| 已知限制與技術決策 | [docs/LIMITATIONS.md](docs/LIMITATIONS.md) |
| 完整技術文件（設定、各模組細節、完整限制清單） | [docs/details.md](docs/details.md) |

**證據等級**（全部文件共用）：
- **B70 實測**：在 Arc Pro B70 上用真實模型跑過，repo 內有 log 或結果檔。
- **自動測試**：有程式碼與自動測試（規則引擎 `HAVEN_LLM=demo`），沒有真實模型的結果檔。
- **Pending（待補）**：尚未執行或尚未取得結果，不引用任何數字。

## 功能與驗證狀態

| 功能 | 等級 | 依據 |
| --- | --- | --- |
| 上傳／瀏覽器錄音 → 背景 job → 轉寫 → 說話者 → 草稿 → 簽核 → 匯出 | B70 實測 | [release-gate/2026-11-28-result.md](docs/release-gate/2026-11-28-result.md)（46 分鐘合成錄音 3 分 27 秒可審閱） |
| 會後口述（recap）、m4a／webm 轉檔 | B70 實測 | 同上，C002-S07／S08 |
| Whisper large-v3-turbo + Qwen3-ASR 對齊混合 | B70 實測 | [asr-eval/](docs/asr-eval/)、release gate（552 段中 543 段採用 Qwen3-ASR 用字） |
| Qwen3-32B-AWQ 撰寫 + 逐句查核（verifier） | B70 實測（SOAP／QUAL／PIE v2 範本） | [benchmarks/](docs/benchmarks/)、[b70-batch10/](docs/b70-batch10/)、[golden/](docs/golden/) |
| 伺服器端重新查核才可簽核、簽核後唯讀、補充紀錄、hash-chain 稽核 | B70 實測流程 + 自動測試 | release gate 流程檢查表；`tests/test_signing.py` |
| 帳號與個案隔離（他人個案 404） | B70 實測流程 + 自動測試 | release gate；`tests/test_own_client.py` |
| 原始錄音限時保存、回放 ticket、自動清除 | B70 實測流程 + 自動測試 | release gate；`tests/test_audio.py`、`tests/test_playback.py` |
| **PIE3 議題式紀錄（目前產品預設範本）** | B70 實測流程（2026-12-04）+ 自動測試 | [release-gate/2026-12-04-result.md](docs/release-gate/2026-12-04-result.md)（端到端時間、4 間同時、golden set 自動檢查）；`tests/test_pie3.py`、`tests/test_pie_merge.py`；golden set 未經人工審閱 |
| BSRS-5／心理師評估量表、個案儀表板、caseload 總覽、研究用 CSV | 自動測試 | `tests/test_assessments.py`、`test_clinician6.py`、`test_dashboard.py`、`test_caseload.py`、`test_research_csv.py` |
| HTTPS／LAN 模式、靜態加密、locked mode、備份還原 | 自動測試 | `tests/test_encryption.py`、`test_locked_mode.py`、`test_clinic_host.py`、`test_backup.py` |
| 臨床輔助（風險線索、成效、Case Memory），預設關閉 | 自動測試 | `tests/test_clinical_aids.py`、`test_risk_recall.py` |
| 斷網封包擷取、真人錄音、台語、心理師臨床審閱 | Pending | 見 [docs/LIMITATIONS.md](docs/LIMITATIONS.md) |

B70 實測的最後一次是 2026-12-04：用 PIE3 與 `qwen3-32b-awq` 從上傳走到確認紀錄、匯出，中間也用到 BSRS-5 量表抽屜與儀表板議題表（[結果](docs/release-gate/2026-12-04-result.md)）。46 分鐘合成錄音 5 分 13 秒可審閱，同一輪也量了 4 間同時起草與 PIE3 golden set（自動檢查，尚未人工審閱）。心理師評估量表、caseload 總覽與研究用 CSV 仍**只在規則引擎與自動測試下驗證過**。

## 主要量測結果（Arc Pro B70）

每個數字的來源檔、日期與 commit 見 [docs/BENCHMARK.md](docs/BENCHMARK.md)。全部是合成語音或模擬劇本，每項各跑一次。前兩列是現行預設範本 PIE3（2026-12-04，雙卡）；其餘為 SOAP／QUAL，範本與轉寫無關的列照舊。

| 指標 | 結果 | 但書 |
| --- | --- | --- |
| 46 分鐘錄音到可審閱草稿（PIE3） | 5 分 13 秒（writer 149 秒、verifier 32 秒） | 合成語音朗讀的劇本；雙卡 |
| 4 間晤談室同時起草 49.5 分鐘逐字稿（PIE3） | 190.6 秒 | 從已完成的逐字稿開始；雙卡 |
| 同上，舊範本 | 46 分鐘錄音 4.4 分鐘（SOAP，單卡，11-17）、3 分 27 秒（QUAL，雙卡，11-28）；4 間同時 148.5 秒（SOAP，單卡，11-16） | PIE3 的 writer 比較慢 |
| 峰值記憶體／功耗（單卡，Whisper + Qwen3-32B） | 30.8 GiB／約 230 W | 整張卡的 `xpu-smi` 取樣 |
| 字元錯誤率 | 7.5% | 合成語音、轉繁體後；真人朗讀 23 秒片段 14.1% |
| Verifier 攔下錯句／誤攔正確句 | 30/30／1/18 | 團隊自己寫的題目，屬回歸測試 |

## 快速開始（不需要 GPU）

Python 3.10 以上，核心只用標準函式庫。在 repo 根目錄執行，開 http://127.0.0.1:8765 。

```powershell
$env:PYTHONUTF8 = '1'
$env:HAVEN_LLM = 'demo'
python scripts/reset_demo.py
python -m haven
```

```bash
HAVEN_LLM=demo python3 scripts/reset_demo.py
HAVEN_LLM=demo python3 -m haven
```

`reset_demo.py` 建立 3 位模擬個案、4–6 次會談、量表紀錄與部分已簽核紀錄（舊資料庫改名保留）。Demo 模式用規則引擎直接引用逐字稿產生草稿，**它的速度與品質不代表模型的結果**。B70 部署、筆電本機模型與測試指令見 [docs/REPRODUCE.md](docs/REPRODUCE.md)。

### 3 分鐘 Demo 流程

1. 首頁「待簽核的會談」開啟 **小安** 的 **第 4 次**（C001-S04）。草稿是 PIE3 議題卡片，每句後面有引用的逐字稿行號。
2. 〔逐字稿〕在右側打開逐字稿抽屜。
3. 示範用錯句「安排下週五提前會談。」被攔下：時間詞「下週」不在引用的逐字稿中。改寫後重新查核。
4. 修改一行逐字稿：引用它的句子標示「來源已修改，請重新核對」，按 **我已依目前逐字稿核對** 前，伺服器拒絕簽核。
5. 狀態列顯示可以簽核後，輸入姓名、勾選並按 **確認並簽核**。簽核後唯讀，只能匯出或新增補充紀錄。
6. 個案頁的〔量表趨勢〕開啟儀表板；首頁有 caseload 總覽。

### 畫面

以下截圖都在 demo 模式（規則引擎、模擬資料）下擷取，2026-12-04，commit `17a70aa`，1440×900。畫面中的個案與心理師皆為化名的模擬資料。

| | |
| --- | --- |
| ![首頁：待簽核的會談與個案總覽](docs/screenshots/01-home.png)<br/>**首頁**：待簽核的會談、個案總覽（BSRS-5 與心理師評估最新分數） | ![審閱頁：示範錯句被攔下](docs/screenshots/02-review.png)<br/>**審閱頁**：PIE3 議題卡片，每句附引用行號；示範錯句「下週五」被攔下並說明原因 |
| ![逐字稿抽屜](docs/screenshots/03-transcript-drawer.png)<br/>**逐字稿抽屜**：逐行時間、說話者，可直接修改 | ![量表抽屜](docs/screenshots/04-scales-drawer.png)<br/>**量表抽屜**：BSRS-5（選填，不簽入紀錄） |
| ![已確認的紀錄](docs/screenshots/05-signed-note.png)<br/>**已確認的紀錄**：唯讀，只能新增補充紀錄 | ![量表趨勢](docs/screenshots/06-dashboard.png)<br/>**量表趨勢**：個案的 BSRS-5 總分與第 6 題 |

## 運作方式

```mermaid
flowchart LR
    IN[上傳錄音／瀏覽器錄音／會後口述<br/>需勾選同意] --> ASR[語音轉文字<br/>Whisper + Qwen3-ASR]
    ASR --> SPK[推測說話者<br/>本機 LLM]
    SPK --> W[依範本撰寫草稿<br/>每句引用逐字稿]
    W --> V[逐句查核<br/>規則＋本機 LLM]
    V --> UI[心理師檢閱<br/>修正逐字稿、聽回錄音]
    UI --> SIGN[伺服器端重新查核<br/>確認紀錄]
    SIGN --> EXP[匯出 Markdown／純文字<br/>不含逐字稿]
```

- **範本**：預設 PIE3「議題式會談紀錄」。模型依議題寫 P（個案陳述）／I（心理師處遇）／E（個案回應）與安全相關敘述；心理師觀察、評估與概念化、後續計畫**只由心理師撰寫，不會送給模型**。
- **查核**：數字、時間詞、代名詞、風險詞與否定必須和引用的逐字稿一致，再比對詞彙重疊，最後由本機 LLM 檢查改寫句。未通過的句子在心理師修改、刪除或確認前無法簽核。
- **錄音**：原始錄音保留一段時間供聽回，在紀錄確認後、72 小時後（測試用設定，未經法規核對）或手動刪除時移除。錄音不在 `HAVEN_ENCRYPT` 加密範圍內，請搭配全碟加密。

## 安全邊界

- **預設不做 AI 風險評估、診斷或治療建議。** 風險線索、量表結果警示與 Case Memory 預設關閉（`HAVEN_CLINICAL_AIDS=1` 才開），且只是詞彙比對。
- **Haven 只產生草稿。** 心理師檢閱並簽核後才成為紀錄。
- **Haven 不宣稱**：在本機運作就合法、通過任何法規認證，或勾選同意即可免除其他義務。法條引用（心理師法第 25 條、個資法第 6 條）皆標「待核對：須以全國法規資料庫現行條文確認」。

## 團隊與授權

**NTU心港**，兩位成員，參加 ASUS UGen AI League 2026：產品與臨床概念、軟硬體開發。

授權：尚未決定（repo 目前沒有 LICENSE 檔）。

## 參考資料

- 心理師法第 25 條（待核對：須以全國法規資料庫現行條文確認）
- 個人資料保護法第 6 條（待核對：須以全國法規資料庫現行條文確認）
- Lambert, M. J., Whipple, J. L., & Kleinstäuber, M. (2018). Collecting and delivering progress feedback: A meta-analysis of routine outcome monitoring. *Psychotherapy, 55*(4).
- Olson, K. D., et al. (2025). Use of ambient AI scribes to reduce administrative burden and professional burnout. *JAMA Network Open, 8*(10), e2534976. https://doi.org/10.1001/jamanetworkopen.2025.34976

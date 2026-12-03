# Haven 心港：在診所本機運作的心理師 AI 紀錄助手

**ASUS UGen AI League Hackathon · Workplace AI · Battlefield Thunderstorm（ASUS UGen Intel Arc Pro B70 32GB）**

Haven 把一次晤談的錄音（或心理師會後口述）轉成一份紀錄草稿：語音轉文字、推測說話者、依範本撰寫紀錄，**每一句都標出引用的逐字稿行號並逐句查核**，最後由心理師確認簽核。預設所有運算都在診所內的一台機器上完成，Haven 自己的程式只把晤談內容送到本機（或設定好的診所內網）模型伺服器，不呼叫任何雲端服務。

> 本 repo 的所有資料都是團隊撰寫的**模擬晤談**，不含任何真實個案資訊。

完整的英文技術文件（設定、隱私防護、部署、量測方法、限制）在 [docs/details.md](docs/details.md)。

## 為什麼要在本機

- **隱私就是產品本身。** 健康與醫療資料屬個資法第 6 條的特種個資（待核對：須以全國法規資料庫現行條文確認）。法律並未禁止雲端工具，但診所若使用雲端服務，等於把最敏感的紀錄交給（通常在國外的）第三方處理，小型診所沒有法務能評估這件事。目前已知的心理師 AI 紀錄工具（Upheal、Mentalyc、Eleos Health、Blueprint）都是雲端服務（依 2026 年 10 月各家官網判讀，未向廠商確認）。
- **紀錄要保存很久。** 心理師法第 25 條是我們參考的紀錄保存依據（待核對：須以全國法規資料庫現行條文確認）。寫錯或捏造的內容會一直留在紀錄裡，所以每一句都必須能追溯到逐字稿。
- **一張卡要裝下整個系統。** 32 GB 的意義不在「模型越大越好」，而是語音轉文字、紀錄模型、多場 50 分鐘晤談的上下文必須同時放在同一張卡上。

## 快速開始

需要 Python 3.10 以上；Demo 只用標準函式庫。請在 repo 根目錄執行，開啟 http://127.0.0.1:8765 ，`Ctrl+C` 停止。

**Demo 模式（不需要模型和 GPU）**，PowerShell：

```powershell
$env:PYTHONUTF8 = '1'
$env:HAVEN_LLM = 'demo'
python scripts/reset_demo.py
python -m haven
```

bash：

```bash
HAVEN_LLM=demo python3 scripts/reset_demo.py
HAVEN_LLM=demo python3 -m haven
```

`reset_demo.py` 會把三場模擬晤談重設成未簽核的乾淨狀態（舊資料庫只是改名保留，不會刪除）。沒有模型時，Haven 用規則引擎直接引用逐字稿產生草稿。

| 情境 | 指令 |
| --- | --- |
| 筆電上用本機模型 | 安裝 [Ollama](https://ollama.com)，`ollama pull qwen2.5:7b`，再 `HAVEN_LLM=ollama HAVEN_MODEL=qwen2.5:7b python3 -m haven` |
| Arc Pro B70 全套 | `LAYOUT=single bash scripts/b70-deploy.sh`，再 `HAVEN_LLM=openai HAVEN_MODEL=qwen3-32b-awq HAVEN_ASR=openai python3 -m haven` |
| 跑測試 | `python3 -m unittest discover -s tests -v` |

所有設定都是 `HAVEN_*` 環境變數，見 [docs/details.md](docs/details.md#configuration)。

## 運作方式

```mermaid
flowchart LR
    IN[上傳錄音／瀏覽器錄音／會後口述<br/>需勾選同意] --> ASR[語音轉文字<br/>Whisper]
    ASR --> SPK[推測說話者<br/>本機 LLM]
    SPK --> W[依範本撰寫草稿<br/>每句引用逐字稿]
    W --> V[逐句查核<br/>規則＋本機 LLM]
    V --> UI[心理師檢閱<br/>修正逐字稿、聽回錄音]
    UI --> SIGN[伺服器端重新查核<br/>確認紀錄]
    SIGN --> EXP[匯出 Markdown／純文字<br/>不含逐字稿]
```

- **範本**：預設為 PIE（單次晤談質化紀錄 v2）。晤談內容、作業與約定、安全相關敘述由模型起草；心理師觀察、評估與概念化、後續計畫只由心理師撰寫，**不會送給模型**。
- **查核**：數字、時間詞、代名詞、風險詞與否定必須和引用的逐字稿一致，再比對詞彙重疊，最後由本機 LLM 檢查改寫句。未通過的句子在心理師修改、刪除或確認前，無法簽核。
- **錄音**：原始錄音保留一段時間供心理師聽回，在紀錄確認後、72 小時後（測試用設定，未經法規核對）或手動刪除時移除。錄音不在 `HAVEN_ENCRYPT` 的加密範圍內，請搭配全碟加密。
- **模型**：B70 上用 vLLM 執行 Qwen3-32B-AWQ（4-bit）與 whisper-large-v3-turbo，筆電上用 Ollama qwen2.5:7b 與 faster-whisper。

## Demo 流程

1. 首頁「待簽核的會談」開啟 **小安** 的 **第 4 次**（C001-S04）。草稿排成一張紙，每句後面都有引用的逐字稿行號。
2. 〔逐字稿〕在右側打開逐字稿抽屜。
3. 頁緣列出所有待處理處（`Alt+↓`／`Alt+↑` 切換）。示範用的錯句「安排下週五提前會談。」被攔下，原因是時間詞「下週」不在引用的逐字稿中。改成「下次會談提前到這週五。」即可通過。
4. 在抽屜裡修改一行逐字稿：引用它的句子會標示「來源已修改，請重新核對」，按下 **我已依目前逐字稿核對** 前，伺服器拒絕簽核。
5. 狀態列顯示「可以簽核」後，在紙的最下方輸入姓名、勾選並按 **確認並簽核**。簽核後的紀錄唯讀，只能匯出或新增補充紀錄。

錄音上傳、帳號與權限的示範見 [docs/details.md](docs/details.md#demo-walkthrough)。

## 主要成果（Arc Pro B70，單卡）

| 指標 | 結果 | 但書 |
| --- | --- | --- |
| 46 分鐘錄音到草稿 | 4.4 分鐘 | 合成語音朗讀的劇本，非真實晤談錄音 |
| 4 間晤談室同時起草 | 149 秒 | 從已完成的逐字稿開始 |
| 峰值記憶體／功耗 | 30.8 GiB／約 230 W | Whisper 與 Qwen3-32B 同卡 |
| 字元錯誤率 | 7.5% | 合成語音、轉繁體後；真人朗讀的 23 秒片段為 14.1% |
| Verifier 攔下錯句／誤攔正確句 | 30/30／1/18 | 測試題由團隊自己撰寫，屬回歸測試，不是獨立準確率 |

完整數據與定義見 [docs/RESULTS.md](docs/RESULTS.md)。

## 安全邊界

- **預設不做 AI 風險評估、診斷或治療建議。** 風險線索、檢核清單、量表結果與 Case Memory 預設關閉（`HAVEN_CLINICAL_AIDS=1` 才會開啟），而且只是詞彙比對，「沒有偵測到」不等於「沒有風險」。
- **Haven 只產生草稿。** 心理師檢閱並簽核後才成為紀錄；不會對個案輸出任何內容，也不分析表情。
- **Haven 不宣稱**：在本機運作就合法、通過任何法規認證，或勾選同意即可免除其他義務。

## 尚未完成與限制

- B70 上的真實端到端驗收（[docs/release-gate/README.md](docs/release-gate/README.md)）與模型品質 golden set（[docs/golden/README.md](docs/golden/README.md)）**尚未執行**。
- 尚未做斷網封包擷取、尚未有心理師的實際驗證，風險詞庫待心理師確認。
- 沒有聲學說話者分離：說話者由 LLM 依內容推測，需心理師確認。
- 沒有真實晤談錄音的測試，也未評估台語。
- 瀏覽器錄製的 webm 無法回放。
- 加密預設關閉；帳號只有密碼，沒有第二因素。

完整限制清單見 [docs/details.md](docs/details.md#limitations)。

## 更多文件

[docs/details.md](docs/details.md)（完整英文技術文件）· [docs/specs/haven-copilot-mvp.md](docs/specs/haven-copilot-mvp.md)（MVP 規格）· [docs/RESULTS.md](docs/RESULTS.md)（量測結果）· [docs/deploy/b70.md](docs/deploy/b70.md)（B70 部署）· [docs/consent-form.md](docs/consent-form.md)（同意書範本）· [docs/video-script.md](docs/video-script.md)（Demo 影片腳本）

## 團隊

**NTU心港**，兩位成員，參加 ASUS UGen AI League 2026：產品與臨床概念、軟硬體開發。

## 參考資料

- 心理師法第 25 條（待核對：須以全國法規資料庫現行條文確認）
- 個人資料保護法第 6 條（待核對：須以全國法規資料庫現行條文確認）
- Lambert, M. J., Whipple, J. L., & Kleinstäuber, M. (2018). Collecting and delivering progress feedback: A meta-analysis of routine outcome monitoring. *Psychotherapy, 55*(4).
- Olson, K. D., et al. (2025). Use of ambient AI scribes to reduce administrative burden and professional burnout. *JAMA Network Open, 8*(10), e2534976. https://doi.org/10.1001/jamanetworkopen.2025.34976

## 授權

公開發布前決定。

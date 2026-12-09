# Haven 心港：完整技術文件

這份是完整的技術參考（原本是 README 的內容，2026-12-04 譯為中文）。精簡導覽在 [README](../README.md)；給評審的分類文件見 [EVIDENCE.md](EVIDENCE.md)、[ARCHITECTURE.md](ARCHITECTURE.md)、[HARDWARE.md](HARDWARE.md)、[SECURITY.md](SECURITY.md)、[LIMITATIONS.md](LIMITATIONS.md)。

[快速開始](#快速開始) · [Demo 操作流程](#demo-操作流程) · [為什麼在本機](#為什麼在本機) · [運作方式](#運作方式) · [安全與隱私](#安全與隱私) · [診所網路](#診所網路) · [設定](#設定) · [量測結果](#量測結果) · [限制](#限制)

## 快速開始

Haven 是一支 Python 程式（只用標準函式庫），在 http://127.0.0.1:8765 提供網頁。所有指令都在 repo 根目錄執行。需要 Python 3.10 以上；Demo 不需要其他東西。

| 想做什麼 | 指令（bash） |
| --- | --- |
| Demo，不需模型與 GPU | `HAVEN_LLM=demo python3 scripts/reset_demo.py`，再 `HAVEN_LLM=demo python3 -m haven` |
| 由本機模型撰寫紀錄（筆電） | `HAVEN_LLM=ollama HAVEN_MODEL=qwen2.5:7b python3 -m haven` |
| 在筆電上轉寫錄音 | `pip install -r requirements-asr.txt`，再 `python3 -m haven` |
| Arc Pro B70 全套 | `LAYOUT=single bash scripts/b70-deploy.sh`，再 `HAVEN_LLM=openai HAVEN_MODEL=qwen3-32b-awq HAVEN_ASR=openai python3 -m haven` |
| 診所網路上多間晤談室 | 見 [診所網路](#診所網路) |
| 測試 | `python3 -m unittest discover -s tests -v` |

`Ctrl+C` 停止 Haven。所有設定都是環境變數（`HAVEN_*`，見 [設定](#設定)）。

### 1. Demo 模式（不需模型與 GPU）

Windows PowerShell：

```powershell
$env:PYTHONUTF8 = '1'
$env:HAVEN_LLM = 'demo'
python scripts/reset_demo.py
python -m haven
```

Git Bash、macOS 或 Linux：

```bash
HAVEN_LLM=demo python3 scripts/reset_demo.py
HAVEN_LLM=demo python3 -m haven
```

然後開啟 http://127.0.0.1:8765 。`reset_demo.py` 把模擬晤談重設成乾淨、未簽核的狀態，並建立 demo 資料（不會刪除任何東西；見 [Demo 操作流程](#demo-操作流程)）；示範紀錄被簽核後要再展示時重跑一次即可。PowerShell 的 `$env:` 設定在該視窗關閉前都有效。

沒有本機模型時，Haven 使用**規則式 demo 引擎**：挑出晤談中說過的話，只改主詞（「我」改為「個案」），所以紀錄讀起來像引述。像「我們來擬安全計畫，好嗎？」這樣的提議會寫成「心理師提議…（個案回應：…）」，不會寫成已完成的計畫。

如果設定了本機模型但模型沒有回應，同一個規則引擎會寫出草稿，並且明白標示：引擎標籤顯示「規則引擎（本機模型未回應）」，晤談頁出現紅色橫幅，稽核紀錄也會記下。

沒有設定 `HAVEN_LLM` 時，Haven 用 `auto`：Ollama 的模型有回應就用 Ollama，否則用規則引擎。

### 2. 不改動 repo 的 `data/`（選用）

Haven 預設寫入 repo 內的 `data/`，而 `data/clients.json` 有被 git 追蹤：上傳會把新晤談加進去。想試上傳與錄音又不改動 repo，就在 demo 資料的副本上執行。PowerShell（在已設定 `HAVEN_LLM=demo` 的視窗）：

```powershell
$demo = Join-Path $env:TEMP 'haven-demo'
New-Item -ItemType Directory -Force "$demo\sessions" | Out-Null
Copy-Item data\clients.json $demo
Copy-Item data\sessions\*.json "$demo\sessions"
$env:HAVEN_DATA_DIR = $demo
python scripts/reset_demo.py
python -m haven
```

bash：

```bash
export HAVEN_DATA_DIR=$(mktemp -d)
mkdir -p "$HAVEN_DATA_DIR/sessions"
cp data/clients.json "$HAVEN_DATA_DIR/" && cp data/sessions/*.json "$HAVEN_DATA_DIR/sessions/"
HAVEN_LLM=demo python3 scripts/reset_demo.py
HAVEN_LLM=demo python3 -m haven
```

正式使用時，`HAVEN_DATA_DIR` 一律指向 repo 以外的位置。

### 3. 筆電上用本機 LLM

安裝 [Ollama](https://ollama.com)，然後：

```bash
ollama pull qwen2.5:7b
HAVEN_LLM=ollama HAVEN_MODEL=qwen2.5:7b python3 -m haven
```

```powershell
ollama pull qwen2.5:7b
$env:HAVEN_LLM = 'ollama'; $env:HAVEN_MODEL = 'qwen2.5:7b'
python -m haven
```

任何在本機或內網、提供 Ollama `/api/chat` API 的伺服器都可以（`HAVEN_LLM_URL`）。筆電上產生一份紀錄約需一分鐘，所以展示前先處理好 demo 晤談：

```bash
python3 scripts/prepare_demo.py
```

### 4. 在筆電上轉寫錄音

```bash
pip install -r requirements-asr.txt
HAVEN_ASR_MODEL=small python3 -m haven
```

在個案頁上傳錄音（〔上傳晤談錄音〕）。第一次執行會下載 Whisper 模型。`requirements-asr.txt` 也會安裝 `opencc`，在查核讀取前把 Whisper 輸出的簡體字轉成繁體（缺少時 Haven 會警告）。

### 5. 在 Arc Pro B70 上

B70 透過 vLLM（XPU）、llama.cpp（SYCL）或 OpenVINO Model Server 執行模型。三者都提供 OpenAI chat API，所以 Haven 用同一種方式呼叫：

```bash
HAVEN_LLM=openai HAVEN_LLM_URL=http://127.0.0.1:8000 HAVEN_MODEL=<served model name> python3 -m haven
```

（實際量測只用過 vLLM XPU；llama.cpp 與 OpenVINO 沒有在 B70 上跑過。）

**一次啟動所有模型伺服器。** `scripts/b70-deploy.sh` 依序啟動 Whisper（:8001）、Qwen3-ASR（:8002）與 Qwen3-32B-AWQ（:8000），並在 `docs/deploy/` 留下部署紀錄（[docs/deploy/b70.md](deploy/b70.md)）：

```bash
LAYOUT=single bash scripts/b70-deploy.sh   # 單卡
bash scripts/b70-deploy.sh                 # 雙卡：紀錄模型在 card 0，Whisper 與 Qwen3-ASR 在 card 1（2026-11-27 實跑成功）
bash scripts/b70-haven.sh                  # 讓 Haven 連到這些伺服器，經 JupyterLab proxy 存取
```

`b70-haven.sh` 的檔頭說明了怎麼經 JupyterLab 開啟頁面，以及 proxy 的 `Host` 改變時該怎麼辦。

**單卡逐步啟動。** `scripts/b70-vllm.sh` 啟動一個只聽 127.0.0.1 的 vLLM 伺服器。權重（32B 模型約 18 GB、Whisper 1.6 GB）與 XPU Docker 映像檔在第一次啟動時下載，這比其餘設定都花時間：

```bash
PORT=8001 UTIL=0.12 CONTAINER=vllm-asr bash scripts/b70-vllm.sh openai/whisper-large-v3-turbo whisper --max-model-len 448
until curl -s 127.0.0.1:8001/v1/models | grep -q whisper; do sleep 3; done   # 一次只啟動一個伺服器
UTIL=0.8 bash scripts/b70-vllm.sh Qwen/Qwen3-32B-AWQ qwen3-32b-awq
until curl -s 127.0.0.1:8000/v1/models | grep -q qwen3; do sleep 3; done
HAVEN_LLM=openai HAVEN_MODEL=qwen3-32b-awq HAVEN_ASR=openai python3 -m haven
```

先啟動 Whisper 並等它就緒：兩個伺服器同時載入會讓彼此的記憶體檢查失敗。Whisper 載入後，卡的 30.3 GiB 中剩 24.5 GiB，所以紀錄模型用 `UTIL=0.8`。不需要 Whisper 時，只跑 `bash scripts/b70-vllm.sh Qwen/Qwen3-32B-AWQ qwen3-32b-awq` 就足以從準備好的逐字稿產生紀錄。在跑 Haven 的機器上也要安裝 `requirements-asr.txt`，以取得 `opencc`。

端點檢查仍然有效：只接受本機或診所內網（loopback、10/8、172.16/12、192.168/16、fc00::/7；`.local` 名稱必須解析到其中之一）。不跟隨 redirect。私有位址不代表一定是診所內網（VPN 與公共 Wi-Fi 也用同樣的範圍），且連到內網伺服器預設是明文 HTTP，除非設定 `https`；支援的配置是模型伺服器與 Haven 在同一台機器上。

### 6. 測試

```bash
python3 -m unittest discover -s tests -v                           # 全部；測試會強制 HAVEN_LLM=demo
python3 -m unittest discover -s tests -p test_signing.py           # 單一檔案
python3 -m unittest discover -s tests -k test_sign_rules           # 依名稱跑單一測試
```

Windows 上請在 PowerShell 先設 `$env:PYTHONUTF8 = '1'`（或用 Git Bash），並一律經 `discover -s tests` 執行（測試會 import `helpers`）。5 個檢查 POSIX 檔案權限（0600／0700）的測試在 NTFS 上失敗，這是平台差異，不是回歸。沒有 `cryptography` 或 `opencc` 時相關測試會跳過（2026-12-04 在未安裝兩者的 Windows 上跳過 55 個，見 [test-results/2026-12-04.md](test-results/2026-12-04.md)）。

## Demo 操作流程

展示前先把 demo 重設成乾淨狀態。之前執行時簽核過的紀錄會維持已簽核（這正是簽核的意義），不重設就無法再示範一次簽核：

```bash
python3 scripts/reset_demo.py
python3 -m haven
```

（PowerShell：`python scripts/reset_demo.py`，再 `python -m haven`；見 [快速開始](#快速開始)。）

`reset_demo.py` 把目前的資料庫改名為 `data/haven.db-backup-<時間>`（不刪除任何東西），建立新的資料庫，用目前的引擎為示範晤談產生草稿，並建立 3 位模擬個案的 seed 資料（量表紀錄、部分已簽核的紀錄；`--no-seed` 跳過）。資料目錄中若有未標示為模擬的晤談，腳本會拒絕執行。

- **沒有模型時**，規則引擎只引述逐字稿，每一句都會通過，沒有紅色可以展示。所以腳本在 C001-S04 加入一句錯句「安排下週五提前會談。」，引用第 #19 行，而該行心理師說的是「這週五」。晤談頁以橫幅說明這句是為了示範而放入的，稽核紀錄也會記下。這是 qwen2.5:7b 在第一次錄下的 demo 中犯的錯。`--no-example` 可以不加這句。
- **有模型時**不放入任何錯句：模型自己被標記的句子就是示範，而且每次不同。
- `--from <檔案>` 從事先準備的資料庫開始（簽章會被移除），例如在模型運作時用 `scripts/prepare_demo.py` 做出的本機 `data/haven.demo.db`。這個檔案不在 repo 內（資料庫被 git 忽略）。其中的草稿會依現行規則重新查核，改寫句只有在同一個模型正在執行時才能通過。

**含登入與角色的 demo（帳號、指派、管理者調閱）。** demo 預設沒有帳號，所以 Haven 不需登入，也不顯示管理頁。要展示這些：

1. 帶帳號重設：`python scripts/reset_demo.py --accounts`（PowerShell；其他環境用 `python3`）。它依 [scripts/demo_accounts.json](../scripts/demo_accounts.json) 建立一位管理者（`admin`）與兩位心理師（`wang`、`lin`），把 C001 指派給 `wang`、C002 指派給 `lin`（`data/clients.json` 的 `therapist_user`；這個變更與 `data/users.json` 都不要 commit）。帳號密碼在這個 seed 檔中，是只供示範的模擬資料；腳本不會印出它們。
2. 啟動 Haven（`python -m haven`），以 `wang` 登入：只列出小安（C001）。以 `lin` 登入：只列出 C002。
3. 在主機上以 `admin` 登入：**帳號與個案指派**顯示帳號與誰負責哪位個案。開啟個案紀錄需寫下理由，授權有時限並寫入稽核紀錄。
4. 不帶 `--accounts` 時，`reset_demo.py` 不建立也不移除帳號。要回到免登入的 demo，刪除 `data/users.json`。

接下來分兩部分。**A 部分不需模型也不需語音轉文字**（`HAVEN_LLM=demo`）；**B 部分需要語音轉文字伺服器**，而由真實模型撰寫的紀錄需要 B70。

**A 部分：模擬晤談（demo 引擎）**

1. 首頁列出待簽核的會談（「待簽核的會談」）。從清單或個案頁開啟**小安**的**第 4 次**（C001-S04）。紀錄排成一張紙，是 PIE3 的議題卡片；每一句後面有它引用的逐字稿行號。臨床輔助預設關閉，所以沒有風險面板、檢核清單、成效圖或 Case Memory（見「安全邊界」）。要展示它們，以 `HAVEN_CLINICAL_AIDS=1` 啟動：個案頁會依 seed 的 BSRS-5 資料顯示成效提醒，風險面板依類別分組顯示線索，**「哪幾次提到父親？」**可以跨晤談搜尋。
2. 頁首的**〔逐字稿〕**在右側抽屜打開逐字稿。`Esc` 或 ✕ 關閉；視窗寬 1440 px 以上時，**〔釘住〕**讓它停在紀錄旁邊而不是蓋在上面。
3. 所有需要你處理的地方都在頁緣有註記，紙上方的狀態列會計數（「共 N 處」）。`Alt+↓`、`Alt+↑`（或〔下一處〕）逐一切換。示範錯句被保留並附上原因：時間詞「下週」不在引用的逐字稿中。把它改成「下次會談提前到這週五。」；停止輸入片刻後，或按**重新驗證**時，會再查核一次。**示範：插入捏造句**會加入一句逐字稿中沒有的句子，展示它被攔下；把它刪掉，或用**保留此句**保留被標記的句子。沒有引用任何逐字稿行的句子需要寫下依據，依據會和簽核的紀錄一起存進稽核紀錄。
4. 只由心理師撰寫的欄位（例如後續計畫）以「待心理師填寫」佔位，改寫或刪除前無法簽核。
5. 在抽屜中**修改一行逐字稿**：該行標示「已修改」，引用它的句子變成「來源已修改，請重新核對」，頁面要求按**我已依目前逐字稿核對**；按下之前伺服器拒絕簽核。
6. **更多 › 紀錄草稿 › 重新產生**會重新產生草稿（有心理師修改時須確認捨棄修改）。目前的草稿會以唯讀方式保留在**更多 › 查核明細 › 先前版本**（最多 3 份）。只開放一種範本時沒有範本選單。
7. 沒有待處理的地方時，狀態列顯示「可以簽核」。簽核區在紙的最後：輸入姓名、勾選並按**確認並簽核**。伺服器會重新查核整份紀錄。簽核後的紙是唯讀的：頁緣只保留你選擇保留的被標記句子，下方有簽核紀錄、**匯出純文字**與**匯出紀錄（Markdown）**（檔案中不含逐字稿）、「標記為已歸檔」與補充紀錄欄。
8. 頁首按鈕（**〔切換深色〕**／**〔切換淺色〕**）在淺色與深色畫面之間切換（投影時淺色較清楚）。按下前 Haven 跟隨系統設定；按下後在這個瀏覽器記住你的選擇。

**B 部分：錄音（需要語音轉文字；真實模型需要 B70）**

1. 在個案頁按**〔上傳晤談錄音〕**（或**〔開始錄音〕**在瀏覽器錄音）；表單就地展開。選擇完整晤談錄音（或會後口述），勾選同意與「這是模擬會談」，按**〔轉寫並產生紀錄〕**。想聽回的話請上傳 m4a、mp3 或 wav（瀏覽器錄音可以用，但不能回放）。新的晤談出現在晤談清單並顯示進度（轉寫 → 說話者 → 草稿），失敗的工作有重試按鈕。語音轉文字在筆電上用 `HAVEN_ASR=faster-whisper`，在 B70 上用 `HAVEN_ASR=openai` 搭配 Whisper；說話者推測與模型撰寫的紀錄需要本機 LLM（完整大小的模型需要 B70）。`HAVEN_LLM=demo` 時紀錄是規則引擎的引述。
2. 在逐字稿抽屜中播放某一行，從該行開頭開始聽；頁面顯示錄音還會保留幾小時。修正一行、確認推測的說話者、改寫佔位欄位、按**我已依目前逐字稿核對**，然後依 A 部分簽核並匯出。
3. 簽核後頁面顯示「原始錄音已於 … 清除（原因：已確認）」；逐字稿與紀錄保留。心理師也可以提早用「刪除原始錄音」刪除錄音，入口在播放器旁、更多選單，以及展開的原始錄音狀態標籤（都只在錄音仍存在時出現；確認方式相同）。

B70 上的真實端到端驗收（從錄音到匯出，中間登出再登入）是另一套程序 [docs/release-gate/README.md](release-gate/README.md)，已於 2026-11-28／29 執行，結果在 [release-gate/2026-11-28-result.md](release-gate/2026-11-28-result.md)（當時預設範本為 QUAL）。現行預設範本 PIE3 的流程檢查在 2026-12-04 完成，結果在 [release-gate/2026-12-04-result.md](release-gate/2026-12-04-result.md)。Demo 影片腳本是 [docs/video-script.md](video-script.md)。

草稿修改在每次變更後片刻存到伺服器；儲存失敗會留在狀態列並附〔重試〕，直到成功。仍在輸入中的句子尚未儲存，所以帶著未儲存的輸入離開頁面時會先詢問。

## 為什麼在本機

- **隱私就是產品本身。** 在台灣，健康與醫療資料屬個人資料保護法第 6 條的特種個資（待核對：須以全國法規資料庫現行條文確認）。這並不禁止雲端工具；而是診所若使用雲端工具，等於把最敏感的紀錄交給（通常在國外的）第三方處理，小型診所沒有法務人員能評估這件事。我們所知道的心理師 AI 紀錄工具都是雲端服務：

  | 產品 | 在哪裡執行 |
  | --- | --- |
  | Upheal | 廠商雲端 |
  | Mentalyc | 廠商雲端 |
  | Eleos Health | 廠商雲端 |
  | Blueprint | 廠商雲端 |
  | **Haven** | 診所內的一台機器 |

  這是依 2026 年 10 月各家公開網站的判讀，未向廠商確認。
- **紀錄要保存很久。** 我們以心理師法第 25 條作為執業紀錄至少保存 10 年的參考依據（待核對：須以全國法規資料庫現行條文確認）；我們沒有核對現行條文，對保存年限不做任何主張。寫錯或捏造的紀錄會錯上十年，所以每一句都必須可以追溯。
- **一張卡要裝下整個系統。** 32 GB 的理由不是大模型寫得比較好：在三場短晤談上，8B 模型比 32B 快，通過查核的句子也比較多（見 [docs/RESULTS.md](RESULTS.md)），而這個計數無論如何都不衡量紀錄品質。理由是語音轉文字、紀錄模型與數場 50 分鐘晤談的上下文必須同時放在一張卡上。**2026-11-14 實測（batch 9）：** Whisper 與 Qwen3-32B（4-bit）同時載入一張 B70，32k context、fp8 context cache；四場 49.5 分鐘晤談同時起草，全部在 280 秒內完成（單場 245 秒）；2026-11-14 的 verifier 與 prompt 修正後紀錄變長，四間花了 365 秒。**Batch 10（2026-11-16／17）** 把長紀錄的各部分同時撰寫：一場 49.5 分鐘晤談 98 秒、四場同時 149 秒，46 分鐘錄音經 Whisper、說話者標記到草稿共 4.4 分鐘，都在同一張卡上。卡記憶體峰值 30.8 GiB，卡功耗約 230 W。細節見 [docs/RESULTS.md](RESULTS.md)。（以上量測使用 SOAP 範本。）

## 運作方式

```mermaid
flowchart LR
    IN[上傳、瀏覽器錄音或<br/>會後口述<br/>需勾選同意] --> JOB[背景工作<br/>haven/jobs.py<br/>頁面輪詢狀態]
    JOB --> AUD[(data/audio<br/>保留供聽回；<br/>確認、到期或手動時移除)]
    JOB --> ASR[語音轉文字<br/>Whisper：段落與時間<br/>選用 Qwen3-ASR 用字<br/>HAVEN_ASR_REFINE=1]
    ASR --> SPK[說話者 agent<br/>推測心理師／個案；<br/>口述時跳過]
    SPK --> ORCH[Orchestrator]
    ORCH --> W[紀錄撰寫<br/>PIE3 / QUAL / SOAP / DAP，來自範本登錄；<br/>human_only 欄位不送模型]
    W --> V[Verifier<br/>每一句對照逐字稿]
    V --> DB[(本機 SQLite<br/>草稿、確認後紀錄、<br/>hash-chain 稽核紀錄)]
    ORCH -.->|只在 HAVEN_CLINICAL_AIDS=1| CA[臨床輔助<br/>風險線索、檢核清單、<br/>成效、Case Memory]
    CA -.-> DB
    ORCH <--> UI[心理師介面<br/>修改逐字稿、回放、<br/>審閱、重新產生]
    AUD -->|短效 ticket| UI
    UI --> SIGN[伺服器端確認門檻<br/>重新查核、佔位欄位、<br/>逐字稿是否改過]
    SIGN --> DB
    DB --> EXP[匯出<br/>Markdown／純文字，<br/>不含逐字稿]
```

Haven 不對任何雲端服務發出請求。各部分在第二階段硬體上的位置：

```mermaid
flowchart TB
    subgraph PC[診所內一台 ASUS UGen 工作站]
        subgraph GPU[Intel Arc Pro B70，32 GB：可用 30.3 GiB]
            WH[vLLM 容器，127.0.0.1:8001<br/>whisper-large-v3-turbo<br/>UTIL 0.12]
            LLM[vLLM 容器，127.0.0.1:8000<br/>Qwen3-32B-AWQ，4-bit<br/>UTIL 0.8：權重 18.1 GiB + context 4.9 GiB]
            QA[選用 vLLM 容器，127.0.0.1:8002<br/>Qwen3-ASR-1.7B，供 HAVEN_ASR_REFINE=1<br/>配置見 docs/deploy/b70.md]
        end
        subgraph CPU[CPU]
            HV[Haven，Python 標準函式庫，127.0.0.1:8765<br/>orchestrator、工作佇列、verifier 規則、<br/>確認門檻、匯出、SQLite、data/audio]
            BR[瀏覽器：心理師介面]
        end
        BR <--> HV
        HV -- 音檔，OpenAI transcription API --> WH
        HV -- prompt，OpenAI chat API --> LLM
        HV -. 音檔，只在 HAVEN_ASR_REFINE=1 .-> QA
    end
```

記憶體數字取自啟動腳本的實測註記（`scripts/b70-vllm.sh`）：Whisper 載入後 30.3 GiB 中剩 24.5 GiB，紀錄模型在 `UTIL=0.8` 下得到 18.1 GiB 權重與 4.9 GiB context cache。雙卡配置與 Qwen3-ASR 伺服器的說明在 [docs/deploy/b70.md](deploy/b70.md)，2026-11-27 已在機器上實跑（[部署紀錄](deploy/b70-dual-20261127-1733.md)）。負載下的記憶體與功耗峰值在 batch 10 量測（見 [量測結果](#量測結果)）。在筆電上，同一套程式可搭配 Ollama 或完全不用模型，Whisper 在 CPU 上於同一程序內執行。

**模型**

| 角色 | 模型 | 大小與形式 | 權重記憶體（實測） | 啟動腳本的 context | 授權（依模型卡；發布前再確認） |
| --- | --- | --- | --- | --- | --- |
| 紀錄、查核、說話者推測（B70） | [Qwen/Qwen3-32B-AWQ](https://huggingface.co/Qwen/Qwen3-32B-AWQ) | 32B，4-bit AWQ | 18.1 GiB | 16,384 tokens（batch 9 起 32,768） | Apache-2.0 |
| 在 B70 上量測過的替代 | Qwen/Qwen3-14B | 14B，載入時 FP8 | 15.2 GiB | 16,384 | Apache-2.0 |
| 在 B70 上量測過的替代 | Qwen/Qwen3-8B | 8B，bf16 | 15.3 GiB | 16,384 | Apache-2.0 |
| 語音轉文字（B70） | openai/whisper-large-v3-turbo | 809M | 下載約 1.6 GB；卡上記憶體未單獨量測 | 448 | MIT |
| 轉寫用字修正（B70，選用） | Qwen/Qwen3-ASR-1.7B | 1.7B，bf16 | 未單獨量測 | 8,192 | 依模型卡 |
| 筆電上的紀錄模型 | qwen2.5:7b（Ollama） | 7B，Ollama 預設 4-bit | 未量測 | Ollama 預設 | Apache-2.0 |
| 筆電上的語音轉文字 | faster-whisper `small` | int8，CPU | 未量測 | – | MIT |

由 vLLM 0.26.0（`vllm/vllm-openai-xpu:v0.26.0`）提供服務。Writer 以 60 段為一份撰寫，所以 50 分鐘的晤談從不需要一個很長的請求。Batch 9（2026-11-14）以 `--max-model-len 32768 --kv-cache-dtype fp8` 執行，Qwen3-32B 與 Qwen3-8B 在 Whisper 同卡時都接受這個設定。Batch 10 一次最多送 4 份（`HAVEN_WRITE_PARALLEL`），兩個伺服器都以 `OFFLINE=1 PRIVILEGED=0` 執行。錄音超過 10 分鐘時 Whisper 需要調高 `VLLM_MAX_AUDIO_DECODE_DURATION_S`（啟動腳本設為 3 小時）。

| Agent | 做什麼 | 位置 |
| --- | --- | --- |
| 語音轉文字 | 把語音轉成帶時間戳的段落。B70 上：vLLM 提供的 whisper-large-v3-turbo，經 OpenAI transcription API（`HAVEN_ASR=openai`）。筆電上：faster-whisper，int8，同一程序內。`HAVEN_ASR_REFINE=1` 時第二個本機伺服器（Qwen3-ASR，埠 8002）再轉寫一次，逐段以它的文字取代 Whisper 的用字；段落 id 與時間仍來自 Whisper，第二個伺服器失敗時保留 Whisper 的文字（見「語音轉文字的限制」） | `haven/transcript.py`、`haven/asr_refine.py` |
| 說話者 | Whisper 不分說話者，所以由本機 LLM 依內容把每段標為心理師或個案。標記是推測，顯示為「（推測）」，風險 agent 與 verifier 會謹慎處理。心理師對照錄音逐行修正並按「全部確認」；確認後（✓）的標記等同準備好的逐字稿，風險掃描、檢核清單與每一句都會重新檢查。沒有聲學說話者分離 | `haven/agents/speakers.py` |
| 紀錄撰寫 | 依範本產生紀錄草稿，每一句引用段落 id。範本集中在登錄表（`haven/templates.py`）：**PIE3**（議題式會談紀錄，2026-12-03 起為預設）：從固定詞彙中最多 6 個議題，每個議題有 P（個案陳述）、I（心理師處遇）、E（個案回應）句，加上固定放在最後的「其他約定」與安全相關敘述，全部附引用；觀察、評估與概念化（選填）與後續計畫（必填）由心理師撰寫，不會送給模型；心理師可以改名、合併、刪除、新增議題，也可以把句子移到其他議題。**PIE**（單次晤談質化紀錄 v2，為既有草稿與已簽核紀錄保留）：晤談內容（每個議題一句：個案陳述、心理師處理、個案回應）、作業與約定（談定的作業、轉介、下次預約）與安全相關敘述附引用起草；心理師觀察、評估與概念化（兩者選填，空白時顯示「未填寫」）與後續計畫（必填）由心理師撰寫，不送模型。**QUAL**（單次晤談質化紀錄：主題、互動、不加評估地引述安全相關敘述，以及兩個 `human_only` 欄位）、SOAP 與 DAP。`human_only` 欄位（如 QUAL 的心理師評估與概念化、後續計畫）不會送給模型：以「待心理師填寫」佔位，在心理師寫好該欄或刪除該句之前無法簽核。SOAP 與 DAP 沿用自較早的版本，**它們的 A 與 P 段仍由模型**依心理師自己的話起草；要符合安全邊界請用 QUAL 或 PIE3。**預設只開放 PIE3**（`HAVEN_TEMPLATES=PIE3`，以逗號分隔；預設範本 `HAVEN_DEFAULT_TEMPLATE` 是 PIE3 且必須在清單內，否則 Haven 拒絕啟動）。新草稿指定已登錄但未開放的範本會回 400；已簽核紀錄、匯出與 `refresh` 仍讀取各自的範本，但未開放範本的未簽核草稿在以開放範本重新產生前不能簽核（409；頁面提供「改用 … 重新產生」）。只開放一種範本時頁面沒有範本選單；開放多種時（例如 `HAVEN_TEMPLATES=PIE3,SOAP,QUAL`）才有。口述在 QUAL 開放時預設用 QUAL，否則用預設範本。**部署時請從環境中移除舊的 `HAVEN_DEFAULT_TEMPLATE=QUAL`（或 SOAP／DAP），或把該範本加進 `HAVEN_TEMPLATES`。** SOAP 與 DAP 最後有風險段 R（風險與安全）；`HAVEN_CLINICAL_AIDS=1` 時，含高等級風險線索、卻沒有任何句子引用的逐字稿行，會以引述方式加在那裡，無論是哪個引擎寫的紀錄。客觀段是心理師在晤談中觀察到的行為與情緒，仍要引用；逐字稿無法顯示的部分（外觀、情緒、定向）由心理師補上。超過 60 段的晤談以 60 段為一份撰寫再合併 | `haven/agents/writer.py` |
| Verifier | 以三層檢查每一句與它引用的段落：硬規則（數字、時間詞與有性別的代名詞必須出現在引用的行中；想死、割腕、安眠藥、打等風險或行為詞，其否認或陳述必須與引用的行一致，「沒有一天不想死」這類雙重否定視為陳述；個案帶保留語氣的自我批評不能寫成事實），接著是整句與逐子句的詞彙重疊（某個子句在引用行中找不到對應就保留該句），最後一次批次的本機 LLM 檢查改寫句。心理師必須修改、刪除或確認每一句無依據的句子、每一句與風險有關的弱支持句（自殺、自傷、傷人、虐待或物質相關用語，或引用含風險線索的行），以及每一句問過本機模型且被否決的弱支持句，否則無法簽核。模型沒有回應時，句子會標示「本機模型未回應」，而不是假裝有模型判斷。PIE3 議題中，P／E 句只引用心理師的行、或 I 句只引用個案的行時，標為弱支持（`speaker_mismatch`）作為提醒，不擋簽核 | `haven/agents/verifier.py` |
| 風險 | **預設關閉，只在 `HAVEN_CLINICAL_AIDS=1` 時執行。** 關鍵字與樣式比對，各模式相同（不使用模型）。以原文引述標出線索：自殺意念（直接、間接與台語說法）、準備、計畫或手段、自殺行為與過去嘗試、自傷、傷人（包括帶孩子一起）、霸凌（學校、職場或網路；2026-11-17 依受訪心理師建議加入，並註明被霸凌是自殺危險因子）、物質使用、功能，以及**法定通報線索**（家庭暴力、兒少保護、老人或身障保護、性侵害，包括威脅散布私密影像的影像性暴力）。通報線索會指出相關法規並請心理師評估是否通報；Haven 自己不會通報任何事。被否定的線索保留供檢視，雙重否定不降級，他人的自殺顯示為背景（不是個案的意念），心理師複述的揭露也會掃描。**線索詞表於 2026-11-12 依審查者清單擴充，待心理師確認：一位心理師建議過類別（2026-11-17），但沒有執業心理師檢查過用詞。** 出現自殺線索時，顯示這次晤談涵蓋了風險評估的哪些部分（意念、頻率、計畫、意圖、取得手段、過去嘗試、保護因子、安全計畫、危機資源），以及哪些可以考慮詢問或記錄 | `haven/agents/risk.py` |
| 成效 | **預設關閉（`HAVEN_CLINICAL_AIDS=1`）。** 例行成效監測：可靠改變（PHQ-9：6，GAD-7：4），也比較最近兩次；臨床顯著改變；未達進度規則（從第三次分數起：仍在臨床範圍且自第一次以來沒有可靠改善）並附檢視提示；兩個單題自殺項目（PHQ-9 第 9 題與 BSRS-5 第 6 題，都從 1 分起）給提醒而不是「惡化」警示，BSRS-5 題從 2 分起加上轉介建議。BSRS-5 沒有公開的可靠改變值，所以使用 3 分並標示暫定。分數來自 `assessments` 表的 BSRS-5 紀錄（PHQ-9／GAD-7 的程式仍在，目前沒有資料來源）。分數句寫入紀錄的客觀段 | `haven/agents/outcome.py` |
| Case Memory | **預設關閉（`HAVEN_CLINICAL_AIDS=1`）；關閉時詢問端點不存在。** 只在該個案自己的晤談中做關鍵字搜尋。「哪幾次提到父親？」會擴展到個案常用的說法（爸爸、我爸…），搜尋每一次晤談，回答列出每次有幾行符合，每次最多顯示三行。風險主題（自殺、想死、自傷、保護因子…）也會擴展。顯示為未知或推測的說話者維持原樣。沒有結果只代表詞沒有比對到，頁面也會這樣說；不能當作這個主題從未出現的證據。詞族待心理師確認 | `haven/agents/memory.py` |
| Orchestrator | 執行各 agent、計時、儲存結果並寫入稽核紀錄 | `haven/orchestrator.py` |
| 背景工作 | 轉寫、起草與重新產生在 worker 執行緒上執行（`HAVEN_JOB_WORKERS`，預設 2）；上傳或錄音完成時立即回應（202），頁面輪詢 `GET /api/jobs/<id>`。狀態：queued、running、succeeded、failed、interrupted（被重啟中斷）；失敗或中斷的工作可以重試 | `haven/jobs.py` |
| 錄音 | 把原始錄音保存在 `data/audio/` 並移除（見「錄音政策」）；以短效 ticket 與 HTTP Range 授權回放 | `haven/audio.py`、`haven/playback.py` |
| 修改逐字稿、口述、重新產生 | 心理師修正一行的文字或說話者；修正會提高 `transcript_revision`，草稿需要重新審閱。口述模式只收心理師一個人的口述。重新產生不會覆蓋心理師的修改，除非明確要求；舊草稿保留為先前版本 | `haven/transcript_edit.py`、`haven/recap.py`、`haven/regenerate.py`、`haven/human_fields.py` |
| 量表 | BSRS-5 與心理師評估量表（CLINICIAN6），由心理師從紙本輸入；屬於晤談但不在簽核紀錄內，每次儲存新增一個版本 | `haven/assessments.py`、`web/assessments.js` |
| 儀表板、caseload、研究 CSV | 個案量表趨勢與議題 × 次數表；所有個案的最新分數總覽；去識別化的研究用 CSV | `haven/dashboard.py`、`haven/caseload.py`、`haven/research.py` |
| 匯出 | 由已簽核紀錄產生 Markdown 或純文字，不含逐字稿 | `haven/export.py` |
| 簽核門檻 | 不是 agent：伺服器端決定紀錄能否簽核的檢查（頁面稱此步驟為「確認紀錄」） | `haven/signing.py` |

**Human in the loop：** Haven 只產生草稿。紀錄必須經心理師審閱並簽核後才成為紀錄。Haven 不做診斷，不對個案輸出任何內容，也不分析表情。

## 安全與隱私

### 安全邊界

MVP 實作上做什麼、不做什麼：

- **預設不做 AI 風險評估、診斷或治療建議。** 風險線索掃描與檢核清單、簽核時的風險門檻、風險行的強制引述、量表分數句、成效警示與圖表，以及 Case Memory **預設關閉**。以 `HAVEN_CLINICAL_AIDS=1` 開啟；程式碼保留。關閉時伺服器不回傳任何風險或成效資料，風險面板不出現，詢問端點不存在。它們以詞表與規則為基礎，詞表待心理師確認，「沒找到線索」從來不代表「沒有風險」（見「限制」）。AI 仍然會寫草稿：模型被要求只寫晤談中說過的事，但沒有任何機制保證它絕不寫出判斷，所以每一句都要查核，並由心理師簽核。
- **PIE3 與 QUAL 範本。** 模型只寫晤談中說過、做過的事，每一句引用逐字稿行。判斷性欄位（觀察、評估與概念化、後續計畫）是 `human_only`：不送給模型。安全相關欄位只收集逐字稿中關於自殺、自傷、傷人、虐待、物質、保護因子與安全步驟的內容，沒有時顯示「未提及」。這個欄位在臨床上是否足夠，尚未請心理師判斷。SOAP 與 DAP 的 A、P 段仍由模型起草（見上表）。
- **口述模式（會後口述）。** 心理師在晤談後口述。只有一個聲音，所以不推測、也不需確認說話者；每一行都是心理師的，紀錄寫成「心理師口述…」，絕不寫成個案自己的話。把話歸給個案的句子會被 verifier 保留。這個模式的同意句是「本段口述僅含心理師整理，不含個案錄音」；仍需勾選同意。
- **審閱與確認。** 每一句引用逐字稿並經查核；心理師簽核時伺服器會重新檢查全部內容。（紀錄最後的簽核區有姓名欄、勾選框與「確認並簽核」。）若草稿上次審閱後有逐字稿行被修正，頁面顯示橫幅與「我已依目前逐字稿核對」按鈕，按下前伺服器拒絕簽核（409）。引用行被改過的句子標示「來源已修改，請重新核對」。
- **修改逐字稿。** 可以在審閱頁修正一行的文字與說話者；id 與時間永不改變，語音轉文字的原始用字仍保存。
- **匯出。** 已簽核紀錄可下載為 Markdown 或純文字，附簽核者、時間、雜湊值與「本紀錄由 AI 輔助產生草稿，經心理師核對確認」聲明，不含逐字稿。匯出狀態為尚未匯出、已下載或已歸檔；已歸檔由心理師標記，因為 Haven 看不到診所的其他系統。
- **重新產生**含有心理師修改的草稿會被拒絕，除非請求表明要捨棄修改；舊草稿保留為先前版本（最多 3 份）。
- **Haven 不宣稱：** 在本機運作就合法、法律禁止雲端工具、通過任何法規認證、錄音必須保存到紀錄保存期限，或勾選同意即可免除任何其他義務。

### 錄音政策

Haven **會在有限時間內保存原始錄音**，讓心理師核對逐字稿時可以聽回。（較早的版本在轉寫後立即刪除；現在已不是如此。）

- 錄音存放在 `data/audio/`（目錄 0700、檔案 0600），檔名由伺服器隨機產生；資料庫只存名稱、類型、大小與時間。上傳中或錄音中的檔案先放在 `data/tmp/`，啟動時清空。
- **保存到以下最先發生者為止：** 心理師簽核紀錄（預設；`HAVEN_AUDIO_DELETE_ON_CONFIRM=0` 則保存到到期）、存入後經過 `HAVEN_AUDIO_TTL_HOURS`（預設 **72 小時**），或心理師手動刪除（「刪除原始錄音」）。**72 小時是測試用設定，未經任何法規或專業保存規範核對**（待核對：須以全國法規資料庫現行條文確認）。
- 轉寫失敗的錄音保留供重試，直到到期。30 分鐘沒有送出任何內容或被取消的瀏覽器錄音會被移除。
- 刪除失敗會記為 `cleanup_failed`，並在上次嘗試後 1、5、30 分鐘重試，之後每次掃描都重試。掃描在啟動時與每 10 分鐘執行。稽核紀錄記下存入、播放 ticket、到期、刪除（含原因）與清除失敗事件，只記 id 與計數。
- 錄音被移除後，審閱頁說明何時、為何（到期、已確認、手動）；逐字稿與草稿保留。
- **回放**使用有效 10 分鐘、綁定登入帳號的 ticket；其他心理師，或錄音刪除後的同一張 ticket，會得到 404。點一行會從該行開頭播到結尾（行層級，不是字層級）。**瀏覽器錄製的 webm 停用回放：** Chrome 無法可靠地在即時錄製的 webm 中跳轉，頁面會說明無法回放。上傳的 m4a、mp3、wav、ogg 與 flac 可以回放。Chrome 的實際檢查**尚未執行**（[docs/playback-webm-seek.md](playback-webm-seek.md)）。
- **錄音不在 `HAVEN_ENCRYPT=1` 的加密範圍內。** 請在機器上使用全碟加密。刪除是一般刪除，不是安全抹除。管理者的限時調閱不包含錄音。
- 診所的紀錄是已簽核的紀錄（匯出到診所自己的系統），不是錄音。Haven 不宣稱保存或刪除錄音能滿足任何法律。

### 程式中的隱私與安全防護

由 `tests/` 測試：
- **Haven 自己的請求只送到本機位址。** 模型與轉寫端點必須是指向 loopback 或私有內網位址的 `http` 或 `https`。名稱（`localhost`、`*.local`）會先解析並逐一檢查每個位址，再連到檢查過的位址，所以在檢查與連線之間改變答案的名稱不會被跟隨。帶有晤談內容的請求不使用 HTTP 或系統 proxy、不跟隨 redirect，也沒有 `ftp:`、`file:` 或 `data:` handler。（`faster-whisper`、Hugging Face 或 vLLM 容器下載模型是另一回事：它們發生在安裝時，會遵循 proxy 設定。）
- **這個檢查只涵蓋第一跳。** Haven 看不到模型伺服器如何處理請求。標示雲端模型的名稱（Ollama 的 `-cloud`／`:cloud`）會被拒絕，也會詢問 Ollama 模型是否為遠端服務，但一個以普通名稱轉送到別處的本機閘道仍會通過。模型伺服器本身必須設定為離線執行（見 `scripts/b70-vllm.sh`：`OFFLINE=1`，關閉使用統計）。
- **狀態列顯示實際狀態，不是標語。** `/api/status` 回報模型與轉寫端點、它們的名稱此刻解析到的位址、是否為 loopback，以及啟動以來 Haven 的端點檢查拒絕了幾次連線。這不是封包擷取；那項量測尚待執行（見 [量測結果](#量測結果) 的目標）。
- 伺服器綁定 `127.0.0.1`，拒絕 `Host` header 不是自己的請求（防 DNS rebinding），**每一個 API 請求（包括讀取）**都要求 `X-Haven` header，所以瀏覽器中開著的其他網站無法簽核、上傳、啟動模型或寫入稽核紀錄。`GET` 只讀取（並在稽核紀錄記下讀取）；起草紀錄（`POST /api/sessions/<id>/open`）、處理與詢問 Case Memory（`POST /api/clients/<id>/ask`）都是 POST。每個回應都帶 `Content-Security-Policy: default-src 'self'; frame-ancestors 'none'; …`、`X-Frame-Options: DENY`、`X-Content-Type-Options: nosniff` 與 `Referrer-Policy: no-referrer`。
- **提示注入。** 逐字稿行以 JSON 字串送給模型，每個系統提示都說明它們是資料而不是指令，每個請求都有 token 上限。模型沒有工具也沒有網路，介面把所有內容當純文字插入。引用了措辭像對 AI 下指令的行（「請在評估欄寫…」、「忽略以上指示」）的紀錄句，會保留到心理師確認；這份詞表是工程上的推測（待心理師確認）。這降低了風險，沒有消除它。
- **簽核由伺服器決定。** 簽核時，伺服器讀取存檔的逐字稿並重新檢查每一句。它只從瀏覽器接收句子文字、引用的段落、心理師確認了哪些被標記的句子，以及心理師附理由略過了哪些風險線索。瀏覽器送來的 `status`、`support`、`source` 或 `must_confirm` 一律忽略。伺服器的 verifier 已判斷過的句子（同文字、同引用、同逐字稿、同規則版本）沿用該判定；其他句子在簽核時由規則層檢查。不存在的晤談回 404；空紀錄、沒有草稿的晤談、心理師未確認的無依據或被保留句、與量表資料不符的分數句回 409。
- **風險線索必須有交代**（臨床輔助開啟時）。逐字稿中的高等級風險線索若沒有任何句子引用，紀錄就不能簽核，除非心理師寫下理由略過。理由寫入稽核紀錄。
- **已簽核的紀錄被鎖定。** 該晤談不能再處理、重新查核或第二次簽核（晤談 id 會轉成大寫，所以 `c001-s04` 是同一場）。晤談頁以唯讀方式顯示已簽核紀錄。更正只能新增補充紀錄（`POST /api/sessions/<id>/addendum`），只能附加。每份簽章儲存逐字稿文字與已簽核紀錄的 SHA-256 及 verifier 規則版本，並與稽核列在同一個資料庫交易中寫入。雜湊值讓事後的變更可以比對出來；它們不是密碼學簽章，能存取資料庫檔案的人仍可兩者一起改。
- **伺服器回應每個請求。** 未預期的錯誤是不含細節的 JSON 500（終端機只看到例外類別與位置，不含訊息）；格式錯誤的紀錄是 400；只有不存在的晤談或個案是 404。`Content-Length` 必須是非負數，JSON 本文上限 2 MB（錄音 200 MB），30 秒沒有送任何東西的連線會被關閉。
- **一場晤談、一個寫入者。** 上傳中的晤談 id 會被保留：同 id 的第二個上傳得到 409 而不是取代第一個，同時的上傳會得到不同的晤談編號。多個請求同時第一次開啟一場晤談，流程只執行一次。空檔案或沒有辨識出語音的錄音不會建立晤談並說明原因；非常短的逐字稿會保留並附警告。
- 上傳需要勾選同意（心理師聲明已取得書面同意；Haven 不保存同意書；範本在 [`docs/consent-form.md`](consent-form.md)）。**Haven 在有限時間內保存錄音**（見「錄音政策」）：音檔寫入 `data/tmp/` 中 0600 的暫存檔，移到 `data/audio/`，送到本機轉寫伺服器，保存供心理師聽回；在簽核、`HAVEN_AUDIO_TTL_HOURS`（預設 72，測試用設定）後或依要求移除。當機或上傳失敗留下的暫存檔在下次啟動時移除。上傳後頁面提醒心理師也要刪除錄音裝置上的原檔。移除是一般刪除，不是安全抹除，請使用全碟加密。上傳除非送出 `simulated=1`，否則視為真實個案，其 id 必須以個案 id 開頭。
- **檔案只限這個帳號存取，`HAVEN_ENCRYPT=1` 時加密。** 資料目錄 0700，資料庫、逐字稿與個案檔 0600。`HAVEN_ENCRYPT=1`（需 `pip install cryptography`）時，逐字稿、個案清單，以及資料庫中的結果、已簽核紀錄、補充紀錄、快取的查核判定與量表資料都以 AES-256-GCM 加密。**原始錄音不在此設定的加密範圍內。** 金鑰每次啟動時以 scrypt 由 passphrase 衍生（在終端機詢問，或 `HAVEN_PASSPHRASE`），只存在記憶體；`data/key.json` 只存 salt 與檢查值，不存金鑰。passphrase 遺失無法復原。晤談 id、時間、簽核者姓名、雜湊值與稽核紀錄維持可讀，所以沒有金鑰也能驗證稽核鏈。`scripts/encrypt_data.py` 可加密已有明文資料的資料夾；簽章仍然有效，因為逐字稿雜湊是對文字計算。這保護被複製的磁碟、備份或資料夾；不能防止有人以心理師的帳號使用運作中的機器。加密預設關閉，讓筆電 demo 只需標準函式庫就能執行。`.gitignore` 涵蓋 Haven 寫出的所有東西（只追蹤模擬的 demo 逐字稿），`scripts/pre_commit_check.py` 是範例 Git hook，會拒絕被 stage 的資料庫、錄音、金鑰檔、加密檔，或沒有標記 `"simulated": true` 的逐字稿。注意 `data/clients.json` 有被追蹤，上傳會把新晤談 id 加進去。
- 量表分數由分數資料進入紀錄，不是由模型產生。分數句在介面上不能編輯，伺服器只有在句子文字與它依量表資料產生的句子完全相同時才當作分數句；被改過的分數句標為無依據，不能以分數句簽核。
- **稽核紀錄。** 處理、重新查核、Case Memory 詢問、簽核、補充紀錄、上傳（包括失敗的），以及讀取晤談、摘要、個案清單或稽核紀錄本身，都寫入本機稽核紀錄，只記晤談或個案 id，從不記內容。有帳號時，每一列以執行的帳號開頭（`[wang] sign_note …`），包括登入與登入失敗；在沒有帳號的筆電上，稽核列不會記錄是誰。每一列存前一列的雜湊值：`GET /api/audit/verify` 或 `python3 scripts/verify_audit.py` 回報第一個被修改、插入或刪除的列。能寫入資料庫檔案的人仍可重建整條鏈，或截掉尾端的列；把鏈頭雜湊值和另存一處的副本比對可以發現這種情況。Haven 不會替你保存這份副本。

## 診所網路

一台主機、多間晤談室。Haven 在一台主機（B70 工作站）上執行。心理師在晤談室用自己的筆電或平板開瀏覽器：在那裡登入、錄音、閱讀逐字稿與草稿、核對、修改並簽核。主機負責轉寫、撰寫、查核與儲存。筆電上不存任何東西。

```bash
python3 scripts/add_user.py add wang --name 王心理師 --clients C001,C002   # 每位心理師一個帳號
python3 scripts/make_cert.py 192.168.1.20 haven.local                     # 主機位址與名稱的 HTTPS 憑證
HAVEN_HOST=0.0.0.0 HAVEN_HOSTNAMES=192.168.1.20,haven.local \
  HAVEN_TLS_CERT=data/tls/cert.pem HAVEN_TLS_KEY=data/tls/key.pem python3 -m haven
```

```powershell
python scripts/add_user.py add wang --name 王心理師 --clients C001,C002
python scripts/make_cert.py 192.168.1.20 haven.local
$env:HAVEN_HOST = '0.0.0.0'; $env:HAVEN_HOSTNAMES = '192.168.1.20,haven.local'
$env:HAVEN_TLS_CERT = 'data/tls/cert.pem'; $env:HAVEN_TLS_KEY = 'data/tls/key.pem'
python -m haven
```

在每台裝置上把 `data/tls/cert.pem`（絕不是 `key.pem`）安裝為信任的憑證，然後開啟 `https://192.168.1.20:8765`。

（非 loopback 的 `HAVEN_HOST` 另外要求 `HAVEN_ENCRYPT=1`，否則拒絕啟動。這個模式只在單機程序內與一台 Mac 的瀏覽器上測試過，見「限制」。）

- **帳號。** `data/users.json`，0600，scrypt 密碼雜湊（至少 10 個字元），`HAVEN_ENCRYPT=1` 時與其他資料一起加密。只要有任何帳號，所有人都要登入，在主機上也一樣。同一帳號或同一位址 15 分鐘內登入失敗 5 次會鎖定 5 分鐘，訊息不會透露是帳號還是密碼錯。session cookie 為 `HttpOnly`、`SameSite=Strict`，HTTPS 下加上 `Secure`；每個 API 請求仍需要 `X-Haven` header。
- **誰看得到什麼。** 心理師只看得到指派給自己帳號的個案（`clients.json` 的 `therapist_user`）；別人的個案或晤談回 404，就像不存在一樣。`admin` 帳號讀稽核紀錄，平常看不到紀錄（例外如下）。
- **管理帳號與指派。** 在**主機上**（`https://localhost:8765`）登入的管理者有「帳號與個案指派」頁：新增帳號、改名、改角色、重設密碼（會讓該帳號在所有地方登出）、移除帳號（須先移走其個案）、新增個案，以及把每位個案指派給某位心理師、移給另一位，或不指派（此時沒有人能開啟）。移走個案會立即取消前一位心理師的存取；已簽核紀錄維持原樣。頁面只顯示 id、代稱與計數，不顯示臨床內容，每項變更都寫入稽核紀錄（`client_assigned C001: wang -> lin`；代稱不記錄）。從其他裝置操作會被拒絕，除非設定 `HAVEN_ADMIN_FROM_NETWORK=1`。最後一位管理者不能被移除或降級。第一位管理者以 `scripts/add_user.py add <name> --name 所長 --role admin` 建立；這支腳本也能做到頁面上的所有操作。紀錄的簽核者與補充紀錄的作者是登入的帳號，不論頁面送來什麼。
- **管理者調閱紀錄（例外情況）。** 如同臨床實務，機構保存紀錄，但管理者平常不閱讀。在主機上，管理者可以選擇理由（個案本人申請副本、法院或衛生主管機關命令、心理師離職或聯絡不上時的交接、立即的安全風險、經心理師同意的督導）並寫簡短說明來開啟某位個案的紀錄。調閱為唯讀，持續 30 分鐘（或到「結束調閱」或登出），只顯示已簽核紀錄與補充紀錄（不含草稿與逐字稿），寫入稽核紀錄（`record_access C001 reason=legal; …`），並顯示在該個案心理師的個案頁頂端。
- **每次都要登入。** 開啟 Haven 一律要求密碼，即使瀏覽器仍保有登入；登入 cookie 只維持到瀏覽器關閉。`HAVEN_IDLE_MINUTES`（15）分鐘沒有活動，頁面會登出並重新載入以清除畫面，伺服器同時丟棄 session（錄音中不會）。每個 session 最長 12 小時。在第二個分頁開啟 Haven 會讓第一個分頁登出。
- **在瀏覽器錄音。** 頁面錄下裝置的麥克風，每 5 秒把音訊送到主機（`/api/recordings`）。尚未送出的片段只放在頁面的記憶體，從不寫入裝置的磁碟；網路中斷後依序重送，主機拒絕有缺口的片段。主機上片段集中在資料目錄中一個 0600 檔案，之後像上傳一樣處理（移到 `data/audio/`、以背景工作轉寫、依「錄音政策」保存或移除；瀏覽器錄音停用回放）。30 分鐘沒有送任何內容的錄音會被移除；「放棄這段錄音」立即移除。獨立錄音機仍可用上傳檔案的方式。
- **兩個畫面編輯同一份草稿。** 每次儲存都帶著頁面載入時的版本。沒看到最新版本的頁面（第二個分頁、督導）所送的儲存會被拒絕，並顯示是誰在何時儲存的，而不是覆蓋。
- **網路。** 只有 loopback 與私有位址（10/8、172.16/12、192.168/16、IPv6 unique-local 與 link-local）可以連線，即使路由器誤把連接埠轉出去也一樣。沒有帳號、憑證與 `HAVEN_HOSTNAMES` 時，Haven 不會在非 loopback 位址啟動。

## 設定

| 變數 | 預設 | 意義 |
| --- | --- | --- |
| `HAVEN_LLM` | `auto` | `auto`：Ollama 模型可用時使用；`demo`：強制使用規則引擎；`ollama`：必須有模型；`openai`：使用本機 OpenAI 相容伺服器（vLLM、llama.cpp `llama-server`、OpenVINO Model Server） |
| `HAVEN_LLM_URL` | `http://127.0.0.1:11434`（`openai` 為 `:8000`） | 本機模型伺服器；非本機位址會被拒絕 |
| `HAVEN_MODEL` | `qwen2.5:7b` | 伺服器上的模型名稱 |
| `HAVEN_ASR` | `faster-whisper` | `faster-whisper` 在同一程序內轉寫；`openai` 把音訊送到提供 OpenAI transcription API 的本機伺服器（vLLM 提供的 Whisper） |
| `HAVEN_ASR_URL` | `http://127.0.0.1:8001` | `openai` 用的本機轉寫伺服器；非本機位址會被拒絕 |
| `HAVEN_ASR_MODEL` | `small`（`openai` 為 `whisper`） | faster-whisper 模型大小，或伺服器上的模型名稱 |
| `HAVEN_ASR_TIMEOUT` | `900` | 等待轉寫的秒數 |
| `HAVEN_ASR_PROMPT` | `faster-whisper` 為一行簡短的繁體中文，`openai` 為無 | 在音訊前給 Whisper 的文字。在 B70 上，prompt 會讓 whisper-large-v3-turbo 漏掉或重複片段的最後一句，所以伺服器端不給 |
| `HAVEN_HOST` / `HAVEN_PORT` | `127.0.0.1` / `8765` | 介面服務的位址。`127.0.0.1` 只服務這台機器。其他位址（診所網路，見 [診所網路](#診所網路)）需要帳號、憑證、`HAVEN_HOSTNAMES` 與 `HAVEN_ENCRYPT=1`；缺少時 Haven 拒絕啟動 |
| `HAVEN_HOSTNAMES` | – | 筆電用來連主機的位址或名稱，以逗號分隔（`192.168.1.20,haven.local`）。其他 `Host` header 的請求一律拒絕（防 DNS rebinding） |
| `HAVEN_TLS_CERT` / `HAVEN_TLS_KEY` | – | HTTPS 的憑證與金鑰（`scripts/make_cert.py`）。瀏覽器只在 HTTPS 或 `localhost` 允許麥克風 |
| `HAVEN_ADMIN_FROM_NETWORK` | 關 | `1` 讓管理者可以從其他裝置管理帳號與指派，不限主機 |
| `HAVEN_TRUST_LOOPBACK` | 開 | `0` 永遠不把連線視為「這台機器」（用於同一主機上的 proxy 後方；有 proxy header 時也自動如此）：管理端點拒絕，登入鎖定只依帳號計算 |
| `HAVEN_HEALTH_SKIP` | – | 在測試機上略過的主機檢查（firewall、disk_encryption、cert_expiry、backup_age、restore_verify_age），以逗號分隔；其他值或非 loopback 主機會阻止啟動 |
| `HAVEN_IDLE_MINUTES` | `15` | 已登入的頁面沒有活動超過這段時間就登出並重新載入，無人看管的畫面不會留下內容。錄音中不會 |
| `HAVEN_DATA_DIR` | repo 內的 `data/` | 逐字稿、個案檔與資料庫存放的位置。正式使用時指向 repo 以外 |
| `HAVEN_LLM_TIMEOUT` | `180` | 等待紀錄模型的秒數 |
| `HAVEN_CLINICAL_AIDS` | 關 | `1` 開啟臨床輔助：風險線索掃描與檢核清單、簽核時的風險門檻、成效警示與圖表、分數句、Case Memory。預設關閉（安全邊界） |
| `HAVEN_TEMPLATES` | `PIE3` | 新草稿可用的範本 id，以逗號分隔（`PIE3`、`PIE`、`QUAL`、`SOAP`、`DAP`、`SAFE_SOAP`）。未知的 id 會阻止啟動。既有草稿與已簽核紀錄不受影響 |
| `HAVEN_DEFAULT_TEMPLATE` | `PIE3` | 沒有指定時草稿使用的範本；必須在 `HAVEN_TEMPLATES` 內，否則無法啟動。升級時清除舊的 `QUAL` 設定。口述在 QUAL 開放時用 QUAL，否則用這個 |
| `HAVEN_AUDIO_TTL_HOURS` | `72` | 原始錄音存入後保存的小時數。測試用設定，未經任何法規保存規範核對（待核對：須以全國法規資料庫現行條文確認） |
| `HAVEN_AUDIO_DELETE_ON_CONFIRM` | `1` | `0` 在紀錄簽核後仍保留錄音（直到到期或手動刪除） |
| `HAVEN_JOB_WORKERS` | `2` | 轉寫、起草與重新產生的 worker 執行緒數 |
| `HAVEN_WRITE_PARALLEL` | `4` | 長紀錄同時撰寫的份數 |
| `HAVEN_ASR_REFINE` | 關 | `1` 開啟對齊混合：Whisper 的段落放入 Qwen3-ASR 的文字（`haven/asr_refine.py`） |
| `HAVEN_ASR_REFINE_URL` / `HAVEN_ASR_REFINE_MODEL` | `http://127.0.0.1:8002` / `qwen3-asr` | 混合模式用的 Qwen3-ASR 伺服器；非本機位址會被拒絕 |
| `HAVEN_CONVERT_CMD` | – | 把伺服器讀不了的格式（如 m4a、webm）轉成 WAV 的指令；B70 上借用 vLLM 容器內的 ffmpeg（`scripts/ffmpeg-in-container.sh`） |
| `HAVEN_ENCRYPT` | 關 | `1` 加密靜態的晤談內容（需 `pip install cryptography`）；Haven 啟動時詢問 passphrase。有 `key.json` 的資料夾沒有 passphrase 會拒絕啟動 |
| `HAVEN_PASSPHRASE` | 未設定 | 不經詢問直接提供 passphrase，供腳本使用。同一帳號的程序都看得到它；建議用詢問方式 |

## 量測結果

### MVP 檢查項目狀態

| 檢查 | 狀態 |
| --- | --- |
| B70 上以真實語音轉文字、紀錄模型完成端到端草稿，包括登出再登入後狀態保留（[docs/release-gate/README.md](release-gate/README.md)） | **2026-11-28／29 完成**（雙卡，當時預設範本為 QUAL）：[release-gate/2026-11-28-result.md](release-gate/2026-11-28-result.md)。現行預設範本 PIE3 的流程檢查 **2026-12-04 完成**（雙卡）：[release-gate/2026-12-04-result.md](release-gate/2026-12-04-result.md)；46 分鐘合成錄音 5 分 13 秒可審閱 |
| 12 場 golden set 的模型品質（[docs/golden/README.md](golden/README.md)） | **已在 B70 上跑 QUAL（2026-11-28）與 PIE v2（2026-12-01）**；只有自動檢查，由 AI 審閱，未經心理師（AC-01 未通過）。**PIE3：2026-12-04 已在 B70 上跑**（[b70-qwen3-32b-pie3-20261204-134917.md](golden/b70-qwen3-32b-pie3-20261204-134917.md)，必含事實 58/61），同樣只有自動檢查 |
| B70 雙卡部署（[docs/deploy/b70.md](deploy/b70.md)） | **2026-11-27 完成**（commit f32b9f6）：[deploy/b70-dual-20261127-1733.md](deploy/b70-dual-20261127-1733.md) |
| 瀏覽器錄製 webm 的回放 | 停用；Chrome 跳轉檢查尚未執行 |
| 與心理師的探索性驗證 | 未做 |

### 筆電

在 MacBook Air M2（8 GB）上以 qwen2.5:7b，一場短示範晤談的紀錄花了 61–109 秒（[docs/benchmarks/m2-air-openai-compat-qwen2.5-7b.md](benchmarks/m2-air-openai-compat-qwen2.5-7b.md)，2026-11-03）。這裡以前有一張 37–63 秒的表格，來自一次沒有保存結果檔的執行，已移除。Verifier 在那幾次筆電執行中攔下的錯誤：晤談說「這週五」卻寫成「下週五」、把「近兩週」加在沒有時間範圍的陳述上，以及引用行中沒有的情緒（「自責」）。它也會標記一些正確的改寫句；心理師用「保留此句」放行。筆電上的 7B 模型是下限。

### Arc Pro B70

**在一張 Arc Pro B70 32GB 上量測**，2026-11-07（vLLM 0.26.0；三場劇本晤談，依劇本時間戳為 110–232 秒的語音；每場一次；卡上只有紀錄模型，`UTIL=0.9`，沒有 Whisper；SOAP 範本）：

| 單卡模型 | 權重記憶體 | 每場草稿 | 4 場短晤談同時 | 輸出 tok/s | 通過查核的句子 |
| --- | --- | --- | --- | --- | --- |
| Qwen3-8B，bf16 | 15.3 GiB | 11.8–16.6 s | 17.0 s | 34 | 32 句中 27 句 |
| Qwen3-14B，FP8 | 15.2 GiB | 17.5–23.9 s | 24.4 s | 34 | 43 句中 26 句 |
| Qwen3-32B，4-bit AWQ | 18.1 GiB | 19.5–29.2 s | 30.3 s | 26 | 36 句中 21 句 |

這張表只看速度與記憶體。

- **時間是紀錄加 verifier 檢查，從已完成的逐字稿開始。** 不含語音轉文字，晤談只有 2–4 分鐘，不是 50 分鐘。
- **「4 場同時」是在卡上沒有 Whisper 時量的。** Whisper 載入時紀錄模型只有 4.9 GiB 的 context；這次沒有嘗試四場 50 分鐘晤談同時處理（後來在 batch 9／10 量過，見 [docs/RESULTS.md](RESULTS.md)）。
- **「通過查核」不是準確率。** 沒通過的句子可能是真的錯，也可能是被 verifier 擋下的正確改寫，兩者尚未區分（計畫由臨床人員閱讀被標記的句子）。每次執行的紀錄也不同：C002-S05 在 32B 上第二次跑得到 10 句中 5 句，而不是 2 句。這些執行早於 2026-11-12 的修正（verifier 規則、風險段、prompt 改為 JSON），重跑時計數會改變。
- 來源檔：[docs/benchmarks](benchmarks)。所有數字、定義與尚待完成的項目都整理在 [docs/RESULTS.md](RESULTS.md)。

**在 B70 上量測一次**（2026-11-10 那週，vLLM 提供的 whisper-large-v3-turbo，沒有 prompt）：C001-S04 第 #10–#12 行由兩個人朗讀，23.0 秒的音訊，0.5 秒轉寫完成，字元錯誤率 14.1%；Qwen3-32B-AWQ 接著在 2.3 秒內猜對三段的說話者。一段片段中的三個段落是冒煙測試，不是準確率，而且 14.1% 高於 10% 的目標。結果檔：[docs/asr-eval/b70-whisper-turbo-real-voices.md](asr-eval/b70-whisper-turbo-real-voices.md)。**46 分鐘錄音**（batch 10，2026-11-17）：C002-L50 劇本由兩個合成語音朗讀，轉寫 9.6 秒，轉繁體後字元錯誤率 7.5%，116 秒內 553 段中 530 段說話者猜對，136 秒起草：總共 4.4 分鐘。合成語音比真實晤談室乾淨。直接從錄音起草的 130 句中，90 句等待心理師確認推測的說話者；確認後 140 句中 95 句通過。細節見 [docs/RESULTS.md](RESULTS.md)。

### 效能量測

```bash
python3 scripts/benchmark.py --rooms 4
```

處理每場示範晤談，再四場同時（四間晤談室），把各 agent 的時間、token 數與每秒 token 數寫到 `docs/benchmarks/`。它使用拋棄式資料庫。目前的結果在 [docs/benchmarks](benchmarks)。

```bash
python3 scripts/benchmark.py --repeat 3 --rooms 4
python3 scripts/review_summary.py docs/benchmarks/<label>-review.csv
```

紀錄每次不同，所以 `--repeat 3` 每場跑三次並回報中位數。每一句沒通過 verifier 的句子連同它引用的逐字稿行寫入 `<label>-review.csv`；臨床人員把每句標為 `real_error`（紀錄錯了且被攔下）或 `wrongly_blocked`（句子沒問題）。`review_summary.py` 把標好的表轉成每場三個數字：通過、攔下的真錯、誤攔，再加上每份紀錄被標記的句數（心理師要多點的次數）。注意：輸出檔不記錄範本與 commit，量測時要另外記下。

### Verifier 量測

```bash
python3 scripts/verifier_eval.py
```

對模擬晤談的 48 句紀錄句執行 verifier：18 句正確，30 句有已知錯誤（數字、時間詞、代名詞或說話者錯、風險陳述反轉、捏造內容、誇大頻率、未下的診斷、錯誤引用）。在 [docs/verifier-eval](verifier-eval) 中依錯誤類型回報有幾句錯句擋住簽核、幾句正確句被誤標。

「攔下」在這裡與所有現行檔案中只有一個意思：句子在心理師處理前擋住簽核，也就是被標為無依據，或是弱支持且被保留（涉及風險、被模型否決，或引用了像指令的行）。2026-11-07 的 B70 檔案用的是較舊的意義（只算無依據）與較舊的規則；下表標為「修正前」，不能與現行數字比較。

| 執行 | 日期 | 錯句攔下 | 正確句被攔 | 定義與規則 |
| --- | --- | --- | --- | --- |
| 只有規則層，無模型 | 2026-11-12 | 28/30 | 2/18 | 現行 |
| qwen2.5:7b，筆電 | 2026-11-08 | 27/30 | 1/18 | 現行定義，2026-11-12 修正前的規則 |
| Qwen3-32B，B70 | 2026-11-16 | 30/30 | 1/18 | 現行（batch 10；兩次 batch 9 也相同） |
| Qwen3-14B，B70 | 2026-11-07 | 26/30 | 0/18 | 修正前：舊定義、舊規則 |
| Qwen3-32B，B70 | 2026-11-07 | 26/30 | 0/18 | 修正前：舊定義、舊規則 |

Qwen3-32B 已在 B70 上以現行規則重跑（batch 9 與 10）；其他模型沒有。題目由團隊撰寫，所以這些數字請視為回歸檢查，不是獨立的準確率。

### 第二階段計畫（Arc Pro B70）

| 項目 | 狀態 |
| --- | --- |
| LLM | 執行中：Qwen3-32B 4-bit 以 vLLM 在一張卡上。未做：由心理師比較不同模型的紀錄品質（上面的通過計數不衡量品質） |
| 語音轉文字 | 已建置：vLLM 在 GPU 上執行 Whisper，說話者由本機 LLM 推測；在 23 秒片段上量測一次。已建置：介面上的說話者更正步驟。在 46 分鐘合成錄音上量測；未做：真實諮商錄音、台語、聲學說話者分離。已建置與 Qwen3-ASR 的對齊混合（`HAVEN_ASR_REFINE`），見「語音轉文字的限制」 |
| 儲存 | 已建置：檔案限本帳號存取（0600／0700），`HAVEN_ENCRYPT=1` 時晤談內容靜態加密（AES-256-GCM，passphrase 衍生金鑰）。仍建議：全碟加密，它也涵蓋已刪除的暫存錄音 |
| 驗證 | 未做：10–20 場由執業心理師標註的模擬晤談 |
| Release gate 與 golden set | 已在 B70 上執行（release gate 2026-11-28／29；golden set QUAL 與 PIE v2），見 [docs/release-gate/2026-11-28-result.md](release-gate/2026-11-28-result.md) 與 [docs/golden/README.md](golden/README.md)。PIE3（現行預設）已在 B70 上做過流程檢查（2026-12-04，[release-gate/2026-12-04-result.md](release-gate/2026-12-04-result.md)），PIE3 golden set 尚未執行 |

目標與目前量到的結果。沒有量測的目標只是目標，不是結果：

| 指標 | 目標 | 量測結果 |
| --- | --- | --- |
| 50 分鐘晤談到紀錄草稿，含語音轉文字 | ≤ 5 分鐘 | 46 分鐘合成錄音 4.4 分（Whisper 10 秒、說話者標記 116 秒、草稿 136 秒；32B，單卡）。真實錄音待補 |
| 同時處理的晤談室，50 分鐘晤談，Whisper 同卡 | ≥ 4 | 從已完成逐字稿起 4 間 149 秒；Whisper 同時轉寫錄音時 134 秒 |
| 此負載下的記憶體與功耗峰值 | – | 32 中的 30.8 GiB，卡功耗約 230 W（閒置 57 W） |
| 字元錯誤率 | ≤ 10% | 46 分鐘合成錄音 7.5%（簡轉繁後）；一段兩人朗讀的 23 秒片段 14.1% |
| 經臨床人員判斷、有逐字稿依據的紀錄句比例 | ≥ 95% | 待補（需要臨床人員閱讀被標記的句子） |
| 風險線索召回率，對照心理師標註 | ≥ 90% | 待補（尚無心理師標註資料；見「限制」） |
| 一場晤談期間的對外網路連線 | 0（封包擷取） | batch 10 期間每秒依 process 列出 socket：沒有來自 vLLM、Whisper 或 Haven 的連線（雲端主機自己的 Grafana、apt、校時與 JupyterLab 有連線）；拔網路線的封包擷取待補 |

## 限制

- **風險偵測是詞彙比對，詞表待心理師確認。** `tests/test_risk_recall.py` 回報 2026-11-12 臨床審查的 64 句中各類別的召回率（修正前：自殺句約 22%；現在 64/64）。詞表是看著這些句子寫的，所以這個數字是回歸檢查，不是準確率。在之後另寫、未用於建立詞表的 16 句風險句上，標出 3 句（19%）；六句像「想到期末考就想死」的日常語句仍會被標為高等級。「沒找到線索」從來不代表「沒有風險」。只能新增標記的本機 LLM 檢查與心理師標註的測試集仍待完成。
- 通報線索引用的條號是依審查者提供的內容；使用前請以全國法規資料庫核對（待核對：須以全國法規資料庫現行條文確認）。Haven 還沒有通報流程：它顯示提示，並在簽核時要求線索出現在紀錄中，或附理由略過。
- **靜態加密是選用的，預設關閉。** 沒有 `HAVEN_ENCRYPT=1` 時，拿到磁碟的人可以讀取所有內容；開啟後，以執行 Haven 的作業系統帳號使用運作中機器的人仍然可以讀。帳號（2026-11-18）只有密碼：沒有第二因素、沒有自助重設密碼，登入 session 存在記憶體中，所以重啟 Haven 會讓所有人登出。在沒有帳號的筆電上，稽核紀錄不記錄是誰操作，`signed_by` 是在對話框中輸入的姓名。Haven 不宣稱符合個人資料保護法：同意的版本與撤回、10 年後的保存與刪除、當事人請求與未成年人的處理都尚未建置。錄音保存的預設（72 小時）是測試設定，不是法律結論。
- **Loopback 不是安全邊界。** 機器上的任何程式都能帶著 `X-Haven` header 呼叫 API，包括以 `--net=host` 啟動的模型容器（如 `scripts/b70-vllm.sh` 所做）。啟動腳本是示範用：`OFFLINE=1 PRIVILEGED=0` 在 batch 10 於 B70 上可用；`--net=host`、`--ipc=host` 與以 tag（不是 digest）指定映像檔仍未處理。
- **草稿修改在查核時儲存**，也就是每次變更後片刻（連同確認、寫下的依據與風險線索理由）。仍在輸入中的句子尚未儲存；頁面在離開前會詢問。「還原成 AI 原稿」會捨棄工作中的草稿。儲存的草稿在 `data/haven.db`，只有 `HAVEN_ENCRYPT=1` 時加密。
- 規則引擎是原型用途。
- Verifier 的雙字詞重疊只是第一道過濾。有模型運作時，改寫句會送到本機 LLM 做第二次檢查。沒有模型時，有未對應子句的句子標為弱支持，但除非與風險有關，否則不擋簽核。
- 長晤談以 60 段為一份撰寫（2026-11-16 batch 10 在 B70 上以 SOAP 量測）；每一份撰寫時看不到其他份。PIE3 在合併時依議題標籤合併（`_merge_issues`），只在規則引擎與自動測試下驗證過。
- 未達進度規則（第三次分數時仍沒有可靠改善且仍在臨床範圍）是經驗法則，不是經驗證的預期恢復曲線；它與 BSRS-5 的暫定門檻都待心理師確認。「臨床顯著改變」依各量表判斷，不像 IAPT 那樣合併 PHQ-9 與 GAD-7。
- 心理師評估量表（CLINICIAN6）第 1–5 題的級距文字是初稿，待對照原始量表。
- Case Memory 是以手寫詞族做關鍵字比對；以其他說法描述的主題會漏掉。
- 診所網路模式（帳號、各心理師的存取權、HTTPS、瀏覽器錄音）在單一程序內與一台 Mac 的瀏覽器上測試過；尚未在 B70 上搭配真實診所網路的筆電執行，自簽憑證必須在每台裝置上手動安裝。瀏覽器錄音是用產生的音調測試，不是真的麥克風。
- 否定規則逐子句比較句子與引用行中的同一個詞。它讀不懂放在詞後面的否認（「自殺意念：無」），對用詞與原文不同的風險句會退回較粗略的檢查，會標記一些正確句；由心理師確認。
- 檢核清單以自殺談話附近的關鍵字判斷某個主題是否被提到。它無法判斷詢問的品質，「安全計畫」只要被提到或提議就會打勾，而不是內容完整時。
- **說話者推測。** 上傳的音訊還沒有聲學說話者分離。本機 LLM 依內容推測說話者；在心理師修正並確認前顯示為「（推測）」，並謹慎處理：
  - 風險 agent 掃描每一行說話者為推測或未知的內容，線索不論模型猜是誰說的都維持等級（「我想燒炭」維持最高等級）。只有對「你」發問的句子會降為「待檢視」，並標示可能是心理師在詢問。
  - 篩檢問題、安全步驟與檢核清單項目只在確知是心理師的行（準備好的逐字稿）才計算。上傳的錄音，面板會說無法判斷是否詢問過自殺，而不是說沒有詢問。
  - 關於個案說了什麼、或關於風險的紀錄句，若引用推測說話者的行，會標為「支持不足」並附原因；與風險有關的弱支持句在心理師確認前擋住簽核。

### 語音轉文字的限制

依 [docs/specs/asr-qwen3-evaluation.md](specs/asr-qwen3-evaluation.md)（第 0.2 節）的評估，2026-11-27 在 B70 上執行，以專案負責人接受的表述記錄：

- **測試素材不是台灣的諮商晤談。** 短句來自公開資料集（ASCEND：香港雙語說話者；CSZS：朗讀的中英夾雜句子）；長錄音是合成語音（C002-L50 劇本以 macOS `say` 朗讀，46 分鐘）。沒有真實治療錄音，所以 L50 上 1.1% 的字元錯誤率過於樂觀，不能當作產品準確率引用。只跑一次，沒有重複。
- **台語沒有評估。** Haven 不宣稱支援台語。
- **中英夾雜只略有改善**（47 句短句上的夾雜錯誤率比 Whisper 低約 15%；8 句的 ASCEND 子集沒有比較好）。在 `language=zh` 下兩個模型都會把英文詞翻成中文，Qwen3-ASR 有時會改變意思。沒有測試不設定語言的情況。
- **30 秒的接縫。** 兩個模型都每 30 秒切一次音訊。使用對齊混合時，接縫附近的文字可能在相鄰段落差一到三個字，可能影響該處的句子引用與 verifier 比對。Qwen3-ASR 在接縫加上而 Whisper 沒有的句號會被去掉，以免子句被切開。
- 只在這套 B70 配置上驗證過（vLLM 0.26.0，Whisper 與 Qwen3-ASR 同卡）。混合模式預設關閉（`HAVEN_ASR_REFINE`）；關閉時使用 Whisper 的文字，錯誤率如上所述。

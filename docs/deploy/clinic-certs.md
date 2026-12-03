# Clinic certificates (internal CA)

Ticket 08. Goal: each therapist laptop trusts the clinic's CA **once**; after that the browser shows the padlock and allows the microphone, and renewing the server certificate each year needs no work on the laptops.

## Part 1 — Vendor / installer section (English)

### Model

- **CA**: created once per clinic, valid 10 years. The CA **private key lives only on the vendor's offline USB stick**. It is never written to the Haven machine (`data/` or anywhere else) and never copied to a laptop.
- **Server certificate**: signed by the CA, valid 1 year, SAN = the server's fixed IP(s) + `haven.local`, plus `localhost` and `127.0.0.1`, which `make_cert.py` always adds (the main PC opens Haven at https://localhost:8765 for unlock and the admin pages). The CA key is read from the USB only while signing and no copy is left behind. The server certificate and its key live in `data/tls/`.
- **Laptops** install only the CA *certificate* (`ca.pem`, public).

### 1. Fixed IP via DHCP reservation

The certificate names the server's IP, so the IP must not change. On the clinic router, add a DHCP reservation binding the main PC's MAC address to one address (e.g. `192.168.1.20`). Prefer this over a static IP on the PC: one place to manage, and the PC still works if moved. Note the address; it goes into the certificate and `HAVEN_HOSTNAMES`.

### 2. `haven.local` via avahi (Ubuntu)

```bash
sudo apt install avahi-daemon libnss-mdns
sudo hostnamectl set-hostname haven
sudo systemctl enable --now avahi-daemon
```

Laptops then resolve `haven.local` (macOS natively; Windows 10/11 supports mDNS for `.local` names). Always also issue the certificate for the IP, as a fallback if mDNS is blocked by the network.

### 3. Create the CA (once, at the vendor's desk)

Insert the offline USB (mounted here as `/media/usb`):

```bash
python3 scripts/make_cert.py --create-ca --ca-key /media/usb/haven-ca.key --ca-cert /media/usb/haven-ca.pem
```

The script refuses a key path inside the Haven data directory and refuses to overwrite existing files. Keep the USB offline in a safe place and make a second copy for the vendor's escrow. If the CA key is lost, a new CA must be made and every laptop must trust the new one.

### 4. Issue the server certificate (at install, and every year)

With the USB inserted on the server:

```bash
python3 scripts/make_cert.py --issue --ca-key /media/usb/haven-ca.key --ca-cert /media/usb/haven-ca.pem 192.168.1.20 haven.local
```

Writes `data/tls/cert.pem`, `data/tls/key.pem` (0600) and `data/tls/ca.pem` (a copy of the public CA certificate, for handing out to laptops). Then remove the USB. Start Haven with the printed `HAVEN_TLS_CERT` / `HAVEN_TLS_KEY` / `HAVEN_HOSTNAMES` settings. `--out DIR` writes elsewhere.

### 5. Yearly renewal

The server certificate lasts 1 year. The health check `cert_expiry` shows a **warning 30 days before expiry** (and *critical* once expired) on the system status page. To renew: repeat step 4 with the same names, then restart Haven. Laptops need nothing, as they trust the CA, not the server certificate. Put the renewal in the vendor's yearly maintenance calendar; the CA itself expires after 10 years (then create a new CA and re-trust it).

### 6. Checks

- `openssl verify -CAfile ca.pem data/tls/cert.pem` prints `OK`.
- Open `https://haven.local:8765` and `https://192.168.1.20:8765` on a laptop with the CA installed: padlock, no warning.
- Never email or copy `ca.key`/`key.pem`. If a laptop is lost, the CA certificate on it is harmless (public).

---

## 第二部分 — 在筆電上信任診所 CA（繁體中文）

每台筆電只要做**一次**。你會拿到一個檔案 `ca.pem`（診所憑證，不是金鑰）。裝完之後，打開 Haven 網址會看到鎖頭，錄音用的麥克風也能正常使用。需要電腦的管理員密碼。

### Windows 10 / 11

1. 把 `ca.pem` 複製到筆電，並把檔名改成 `ca.crt`（只改副檔名，這樣 Windows 才會認得）。
2. 在 `ca.crt` 上連點兩下。畫面會跳出「憑證」視窗，上面寫著「此憑證的目的…」，下方有一顆「安裝憑證…」按鈕，按下它。
3. 出現「憑證匯入精靈」。儲存位置選「**目前使用者**」，按「下一步」。（若要讓這台電腦的所有帳號都信任，選「本機電腦」，會需要管理員密碼。）
4. 在「憑證存放區」這一頁，選「**將所有憑證放入以下的存放區**」，按「瀏覽」，在清單中選「**受信任的根憑證授權單位**」，按「確定」，再按「下一步」。
5. 按「完成」。畫面會跳出一個安全性警告，說你即將安裝一個憑證授權單位的憑證。確認憑證名稱是「Haven clinic CA」後，按「是」。
6. 看到「匯入成功」。按「確定」。
7. **完全關閉**瀏覽器（Chrome、Edge 要把所有視窗都關掉）再重新開啟，然後輸入診所提供的網址，例如 `https://haven.local:8765`。網址列左邊應該是鎖頭，不再有「不安全」或紅色警告頁。

Firefox 另外有自己的信任清單：「設定」→「隱私權與安全性」→最下方「憑證」→「檢視憑證」→「憑證機構」→「匯入」，選 `ca.pem`，勾選「信任這個 CA 來識別網站」，按「確定」。

### macOS

1. 把 `ca.pem` 複製到 Mac，在檔案上連點兩下。「鑰匙圈存取」會開啟，並問你要加入哪個鑰匙圈，選「**登入**」（或「系統」，需要管理員密碼），按「加入」。
2. 在「鑰匙圈存取」左側選「登入」鑰匙圈，上方分頁選「憑證」。找到名為「**Haven clinic CA**」的項目，它的圖示上會有一個紅色叉叉，表示尚未被信任。
3. 在這個項目上連點兩下，會打開詳細資料視窗。點開左上角「**信任**」旁的小三角形。
4. 把「使用此憑證時」的選單從「使用系統預設值」改成「**永遠信任**」。
5. 關閉視窗。系統會要求輸入這台 Mac 的密碼（或用 Touch ID）確認，輸入後按「更新設定」。回到清單，「Haven clinic CA」的紅色叉叉會變成藍色加號，表示已被信任。
6. **完全結束** Safari 或 Chrome（Command + Q）再重新開啟，輸入診所提供的網址，例如 `https://haven.local:8765`。網址列應該出現鎖頭，沒有警告。

### 常見問題

- **還是有紅色警告頁**：確認是用診所給的網址（`haven.local` 或固定 IP），不要用其他名稱；並確認瀏覽器已完全關閉後重開。
- **憑證快到期的提醒**：「系統狀態」頁面會在伺服器憑證到期前 30 天顯示警告。請聯絡維護人員重新簽發；筆電不用重做上面的步驟。
- **請勿**把任何以 `.key` 結尾的檔案、或 `key.pem` 複製到筆電。筆電只需要 `ca.pem`。

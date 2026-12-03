# Haven clinic installation manual

Audience: the vendor technician who installs the main PC on site. The clinic has no IT person, so everything here is done once, by you, before hand-over. Therapists connect from Windows/Mac laptops on the clinic LAN through a browser.

Read it top to bottom: chapters 1-7 prepare the host, 8-10 are the backup, restore and certificate chapters (kept in their own files, linked below), and chapter 11 is the hand-over checklist. The clinic's day-to-day guide, in Traditional Chinese, is [clinic-operator.md](clinic-operator.md); give it to the clinic at hand-over.

Retention figures anywhere in these documents (original audio 72 h, backups 14 days + 12 months, access logs 30 days) are engineering defaults, not legally checked limits. Law references (心理師法, 個資法) stay marked 待核對 until checked against 全國法規資料庫.

## 1. Hardware

- x86-64 PC, 64 GB RAM or more, NVMe SSD of 1 TB or more (recordings and models), a GPU that fits the chosen model (see `docs/deploy/b70.md` for the tested configuration), a TPM 2.0 chip enabled in firmware.
- Wired Ethernet to the clinic router. Put the PC where it is physically locked away: anyone with hands on it can take the disk.
- A UPS is strongly recommended; a power cut during a write is the commonest cause of a damaged database.

## 2. Install Ubuntu

1. Install **Ubuntu Server LTS** (22.04 or 24.04) from USB.
2. At the storage step choose **Custom** or "LVM + encrypt": the root volume must sit on a LUKS2 container. Set a long recovery passphrase and write it on the hand-over sheet (kept by the clinic owner, not on the PC).
3. Do **not** install the OpenSSH server. The machine takes no remote logins; maintenance is on the console.
4. Create the first (administrator) account for the vendor; set a strong password.
5. After first boot: `sudo apt update && sudo apt full-upgrade`, then reboot.

## 3. Disk encryption unlocked by the TPM (LUKS + systemd-cryptenroll)

The clinic must be able to reboot after a power cut without anyone typing a passphrase, and the disk must stay unreadable if it is removed from the machine. Bind the LUKS key to the TPM.

```bash
sudo lsblk -f                              # find the LUKS partition, e.g. /dev/nvme0n1p3
sudo systemd-cryptenroll --tpm2-device=auto --tpm2-pcrs=7 /dev/nvme0n1p3
```

Then add `tpm2-device=auto` to the options column of the volume in `/etc/crypttab`, run `sudo update-initramfs -u`, and reboot to confirm the machine unlocks by itself. Keep the passphrase slot: it is the recovery path if firmware updates change the PCR values (re-run the enroll command with `--wipe-slot=tpm2` after such an update).

Check: `lsblk -s -n -o TYPE $(findmnt -n -o SOURCE --target /opt/haven/data)` must list `crypt`. Haven runs the same check and shows a warning on the system status page when it does not.

## 4. Fixed IP address (DHCP reservation)

Therapists reach Haven by the PC's address, and the certificate and `HAVEN_HOSTNAMES` name it, so it must never change. Do not set a static IP on the PC; instead reserve the address in the clinic router:

1. Read the PC's MAC address: `ip link`.
2. In the router's DHCP settings add a reservation (also called static lease) for that MAC to an address outside the dynamic pool, e.g. `192.168.1.20`.
3. Reboot the PC and confirm `ip -4 addr` shows that address.
4. Write the address and the LAN network (e.g. `192.168.1.0/24`) on the hand-over sheet; the firewall step needs the network.

## 5. The `haven` user and directories

Haven and its model servers run as one unprivileged account that cannot log in.

```bash
sudo useradd --system --create-home --home-dir /opt/haven --shell /usr/sbin/nologin haven
sudo install -d -o haven -g haven -m 0750 /opt/haven /opt/haven/data
sudo install -d -o root -g haven -m 0750 /etc/haven
```

Put the code in `/opt/haven` (owned by `haven`), a virtualenv in `/opt/haven/venv`, and the environment file `/etc/haven/haven.env` (mode 0640, group `haven`) with at least:

```
HAVEN_HOST=192.168.1.20
HAVEN_PORT=8765
HAVEN_HOSTNAMES=192.168.1.20
HAVEN_DATA_DIR=/opt/haven/data
HAVEN_LLM=openai
HAVEN_LLM_URL=http://127.0.0.1:8000
HAVEN_ASR=openai
HAVEN_TLS_CERT=/etc/haven/haven.crt
HAVEN_TLS_KEY=/etc/haven/haven.key
```

Create one account per therapist with `scripts/add_user.py`. Haven refuses to listen on the LAN without accounts, a certificate and `HAVEN_HOSTNAMES`.

With a LAN address in `HAVEN_HOST`, Haven also listens on `127.0.0.1` at the same port, and prints `also at https://localhost:8765` at start. On the main PC itself always use **https://localhost:8765** (bookmark it in the main PC's browser): unlocking after a restart, accounts, client assignments and 系統狀態 accept only a connection from this machine, and the main PC opening its own LAN address `https://192.168.1.20:8765` arrives from 192.168.1.20, so it is treated like a laptop. The server certificate always covers `localhost`; trust the clinic CA in the main PC's browser too, as on the laptops (chapter 10), so that page shows the padlock.

## 6. Firewall

Haven's host firewall drops everything inbound except the clinic LAN to Haven's port, and drops everything outbound except DNS, NTP, DHCP and web access for the `_apt` user (so security updates work while Haven and the model servers cannot reach the internet). There is no SSH rule.

Preview first, then apply (use your own LAN and port):

```bash
sudo apt install nftables
python3 scripts/clinic_firewall.py --cidr 192.168.1.0/24 --port 8765 --dry-run
sudo python3 scripts/clinic_firewall.py --cidr 192.168.1.0/24 --port 8765
```

Applying writes `/etc/nftables.conf`, enables `nftables.service` so the rules load at every boot, and writes `/etc/haven/firewall-status.json` (time applied, ruleset hash), which Haven reads. A bad or missing `--cidr` stops with a message and a non-zero exit code and changes nothing.

Check: `sudo nft list ruleset` shows the `haven` table; from a laptop on the LAN the Haven page loads; from a laptop on another network or the guest Wi-Fi it does not. If the firewall is off in LAN mode, Haven still starts but prints a warning, and the system status page shows a red banner.

## 7. systemd services and unattended upgrades

Templates are in `docs/deploy/systemd/`: `haven-vllm.service`, `haven-whisper.service` and `haven.service`. All run as `User=haven` with `Restart=on-failure`; `haven.service` is ordered after the two model services. Edit the `ExecStart` and the `/etc/haven/*.env` files for the clinic's models, then:

```bash
sudo cp docs/deploy/systemd/haven*.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now haven-vllm haven-whisper haven
systemctl status haven
```

Reboot once and confirm all three come up by themselves.

Security updates install themselves:

```bash
sudo apt install unattended-upgrades
sudo dpkg-reconfigure -plow unattended-upgrades      # answer Yes
```

Leave `Unattended-Upgrade::Automatic-Reboot` off (a reboot in the middle of a session loses a recording); set `Unattended-Upgrade::Automatic-Reboot-Time "03:30"` and turn the reboot on only if the clinic is closed at night and the TPM unlock in chapter 3 works. Updates reach the internet only through the `_apt` firewall exception.

## 8. Backup

Full chapter: [clinic-backup.md](clinic-backup.md). In order: set `HAVEN_ENCRYPT=1` first (and do the unlock test in chapter 11), then run `scripts/backup.py init | lp` to print the recovery sheet, label two USB drives `HAVEN-BACKUP-A` / `-B`, install the nightly timer, and run `sudo systemctl start haven-backup.service` once by hand. Check `data/backup_status.json` shows a success. Write the Haven passphrase on the sheet by hand and hand it to the clinic owner for the safe.

## 9. Restore

Restore onto a new machine, and the first **restore verify** (`scripts/restore.py --verify`, do it on install day with the recovery sheet in hand), are in [clinic-backup.md](clinic-backup.md), sections 6 and 7. The `restore_verify_age` health check stays yellow until a verify has run.

## 10. Certificates for the laptops

Full chapter: [clinic-certs.md](clinic-certs.md) (internal CA on the vendor's offline USB, server certificate with the fixed IP and `haven.local`, yearly renewal). The Chinese laptop steps for Windows and macOS are its part 2; walk through them on **every** therapist laptop, and point the clinic to chapter 4 of [clinic-operator.md](clinic-operator.md) for later.

## 11. Hand-over checklist

Tick each item on site. Every item names the chapter that explains it. Do not hand over with an item open.

- [ ] Firewall: previewed with `--dry-run`, applied, `sudo nft list ruleset` shows the `haven` table, a device on another network cannot load the page. (chapter 6)
- [ ] LUKS + TPM: the machine reboots after a power cut with no disk passphrase; the system status page shows 磁碟加密 green. (chapters 2 and 3)
- [ ] `HAVEN_ENCRYPT=1` set, and the unlock test done: reboot with no one at the console, confirm laptops see 「系統尚未解鎖」, unlock on the main PC at https://localhost:8765 with the Haven passphrase (the passphrase box must appear there, and must not appear at https://192.168.1.20:8765 on the same PC), confirm Haven opens. (chapter 7; the clinic's steps are chapter 1 of [clinic-operator.md](clinic-operator.md))
- [ ] Accounts: one per therapist plus the administrator, created with `scripts/add_user.py`; each therapist has signed in once. (chapter 5)
- [ ] The clinic CA is trusted on **every** laptop and in the main PC's browser, and each shows the padlock with no warning (the main PC at https://localhost:8765). (chapter 10)
- [ ] First backup made by the timer or by hand, `backup_status.json` shows a success. (chapter 8)
- [ ] First restore verify passed (exit 0), and also run once against the second drive. (chapter 9)
- [ ] The system status page shows every check green (no yellow, no red, no banner), and 目前設定 has no 「未檢查」 line: `HAVEN_HEALTH_SKIP` is for the B70 test machine only and must not be in `/etc/haven/haven.env` (Haven refuses to start with it on a LAN address). (chapter 11 of this guide; meanings in chapter 3 of [clinic-operator.md](clinic-operator.md))
- [ ] The recovery sheet is printed, the Haven passphrase is written on it, the contact line is filled in, and it is in the clinic's safe, away from the PC and the backup drives. (chapter 8)
- [ ] Both backup drives are labelled A and B; one is plugged in, the other has a named person and place off premises. (chapter 8)
- [ ] The clinic has [clinic-operator.md](clinic-operator.md) and knows who to call (`HAVEN_SUPPORT_CONTACT` is set). (chapter 5 environment file)

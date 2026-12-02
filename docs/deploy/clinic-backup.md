# Clinic backup (encrypted, two rotating USB drives)

Haven backs up the clinic's data every night to a USB drive. The main PC holds **no secret that can open the backups**: a lost drive, or a stolen PC, does not expose clinical data. Opening a backup needs the *recovery passphrase* printed once on the recovery sheet.

## What is backed up

| In the backup | Never in the backup |
|---|---|
| `haven.db` (consistent snapshot, SQLite backup API) | original audio (`data/audio/`) |
| `sessions/` (transcripts) | `data/tmp/` |
| `users.json`, `clients.json` | logs |
| `key.json` (the `HAVEN_ENCRYPT` salt and check value) | a CA private key (ticket 08) |
| the server certificate and key (`tls/cert.pem`, `tls/key.pem`, or `HAVEN_TLS_CERT` / `HAVEN_TLS_KEY`) | |

With `HAVEN_ENCRYPT=1` the database and transcripts are already sealed inside the archive too; restoring them still needs the Haven passphrase.

## 1. One-time setup (as the `haven` user)

Run it so the output goes straight to the printer and nowhere else:

```bash
HAVEN_SUPPORT_CONTACT="Dr. Lin 0912-345-678" python3 scripts/backup.py init | lp
```

`init`:

1. makes a random recovery passphrase (six groups of five characters, about 148 bits),
2. derives an X25519 key pair from it with scrypt (n=2^15, r=8, p=1, 16-byte random salt),
3. stores only the **public** key and the salt in `data/backup_key.json`,
4. prints the recovery sheet (Traditional Chinese, plain text, UTF-8) to standard output.

The passphrase is not saved anywhere. `init` refuses to run again if the key file exists (`--force` replaces it; old backups then need the *old* sheet).

### Handling the recovery sheet

- Print it, write the Haven passphrase in the blank by hand, and put it in the clinic's safe (or with the owner), **away from the PC and from the backup drives**.
- Do not photograph it, email it or save it on the PC. Keep a second copy somewhere else.
- Lose the sheet and the backups cannot be opened. Nobody, including the maintainer, can recover them.

## 2. Drives (A/B rotation)

Format two USB drives (ext4 or exFAT) and give them the labels `HAVEN-BACKUP-A` and `HAVEN-BACKUP-B` (`e2label /dev/sdX1 HAVEN-BACKUP-A`). They must be **mounted** (an automount or an `/etc/fstab` entry with `nofail`) when the timer fires.

- Plug in one drive. Once a week, swap it for the other and take the one you removed off the premises.
- If both are mounted, Haven writes to the one whose newest backup is older.
- Each drive keeps `haven-backups/` with `haven-YYYYMMDD-HHMMSS.havenbak` and `.havenbak.manifest.json` files.
- Retention, applied after each backup: the newest backup of each of the last **14 days**, plus the newest backup of each of the last **12 months** among the rest, which gives at most 26 archives per drive.

## 3. The nightly timer

Install the templates in `docs/deploy/systemd/`:

```bash
sudo cp docs/deploy/systemd/haven-backup.service docs/deploy/systemd/haven-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now haven-backup.timer
systemctl list-timers haven-backup.timer
sudo systemctl start haven-backup.service   # try it once by hand
journalctl -u haven-backup.service -n 20
```

The service runs `scripts/backup.py run` as `haven` at 02:30 (`Persistent=true`, so a night when the PC was off runs at next boot). Adjust `WorkingDirectory`/`ExecStart` if Haven is not in `/opt/haven`. The script exits non-zero on failure, so `systemctl --failed` shows it.

## 4. Status file and health check

`data/backup_status.json` holds **times and codes only**:

```json
{"last_success_at": "2026-12-02T02:30:11+08:00", "last_success_drive": "HAVEN-BACKUP-A",
 "last_failure_at": null, "last_failure_code": null, "last_verify_at": null}
```

`last_verify_at` is filled by `scripts/restore.py --verify` (chapter 6). Failure codes: `no_drive` (no labelled drive mounted), `not_initialised` (no `backup_key.json`), `snapshot_failed`, `write_failed`, `unexpected`.

Health check `backup_age` (shown on the status page and banner): **ok** under 2 days, **warn** over 2 days, **critical** over 7 days. A machine that has *never* backed up is **critical**, but only where backups matter: once accounts exist or `HAVEN_HOST` is not loopback. A single-user demo laptop leaves the check out.

Health check `restore_verify_age`: **warn** when the last successful verify is older than 90 days, or when a backup exists but was never verified. (It has no critical level; a backup that opens is only proven by verifying.)

## 6. First restore check (do this on install day, then every quarter)

A backup nobody has opened is a hope, not a backup. After the first nightly backup, with the recovery sheet in hand:

```
python3 scripts/restore.py --verify /media/haven/HAVEN-BACKUP-A/haven-backups/haven-YYYYMMDD-HHMMSS.havenbak
```

Type the 備份通行碼 from the sheet when asked (it is not echoed). The tool checks the archive SHA-256 against its manifest, decrypts it into a temporary folder under `data/tmp/`, checks the audit chain of the restored `haven.db`, compares the counts and last audit hash with the manifest, **deletes the temporary folder in every case**, and on success writes `last_verify_at` into the status file. Exit 0 = good. A failure prints a code and exits non-zero:

| Code | Meaning |
|---|---|
| `manifest_missing` | the `.manifest.json` next to the archive is gone |
| `sha256_mismatch` | the archive file was damaged or altered; use the other drive |
| `decrypt_failed` | wrong passphrase, or damaged file |
| `bad_archive`, `bad_database` | the content is not what a Haven backup holds |
| `audit_chain_broken`, `audit_head_mismatch` | the audit log in the backup was tampered with or truncated |
| `counts_mismatch` | the content differs from the manifest |

Do the check with the drive that was **not** just written too: a drive that cannot be read is found now, not on the day the PC fails. The status page turns `restore_verify_age` back to ok.

## 7. Restore onto a new machine

1. Install Ubuntu and Haven on the new PC (chapters 1–3 of the install guide), but do not start Haven yet. `data/` must be new and empty.
2. Plug in a backup drive and pick the newest `haven-*.havenbak` (the sheet's contact person can help).
3. Restore into the empty data folder:

   ```
   python3 scripts/restore.py /media/haven/HAVEN-BACKUP-A/haven-backups/haven-YYYYMMDD-HHMMSS.havenbak --into /opt/haven/data
   ```

   Enter the 備份通行碼. The tool refuses a folder that already holds anything (`not_empty`), runs every check of `--verify` first, and removes what it wrote if one fails, so you can retry.
4. Start Haven as before (`HAVEN_ENCRYPT=1` and the **Haven 通行碼**, the second line on the sheet). Check that the clients and signed notes are all there. Accounts (`users.json`), the encryption `key.json` and the TLS certificate come back with the data; audio, logs and the internal CA key do not (re-issue the CA certificate if the CA key is lost).
5. The backup public key (`backup_key.json`) is not in the archive, so run `scripts/backup.py init` on the new machine, print the new recovery sheet and replace the old one. Then run `scripts/restore.py --verify` on the first backup the new machine makes.

## 8. Archive format (for the restore tool)

```
8 bytes   b"HAVENBK1"
4 bytes   N, big-endian length of the header
N bytes   header JSON (UTF-8; also the AAD for the content)
rest      AES-256-GCM(file_key, header.nonce, gzip-tar, aad=header)
```

Header: `v`, `kdf` (`name`=scrypt, `n`, `r`, `p`, `salt`), `eph` (ephemeral X25519 public key), `wrap_nonce`, `wrapped_key`, `nonce` (all base64). File key: `private = scrypt(passphrase)`, `shared = X25519(private, eph)`, `wrap_key = HKDF-SHA256(shared, salt=eph, info="haven-backup-wrap-v1")`, `file_key = AES-GCM-decrypt(wrap_key, wrap_nonce, wrapped_key, aad=b"HAVENBK1")`. The passphrase is normalised first (dashes and spaces dropped, upper-cased). `haven.backup.open_archive(path, passphrase)` returns the tar bytes.

Manifest (`<archive>.manifest.json`, not encrypted, nothing clinical): `format`, `created_at`, `haven_version`, `counts` (`sessions`, `signed_notes`, `audit_rows`, `users`, `clients`), `audit_last_hash`, `sha256` and `size` of the archive.

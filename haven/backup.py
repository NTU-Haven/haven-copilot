"""Encrypted nightly backup (clinic security ticket 04).

The machine must hold no secret that can open its own backups, so a stolen or
lost backup drive (or the machine) never gives access to clinical data.

* ``init`` makes a random *recovery passphrase*, derives an X25519 key pair from it
  with scrypt and keeps only the PUBLIC key (``data/backup_key.json``). The passphrase is
  printed once, on the recovery sheet, and never stored.
* Each backup draws a random 256-bit file key, encrypts the content with AES-256-GCM and
  wraps the file key to the public key (ephemeral X25519 + HKDF-SHA256 + AES-256-GCM).

Archive format (``haven-YYYYMMDD-HHMMSS.havenbak``), all integers big-endian::

    8 bytes   magic  b"HAVENBK1"
    4 bytes   N = length of the header JSON
    N bytes   header JSON, UTF-8 (also the AAD of the content encryption):
                {"v": 1,
                 "kdf": {"name": "scrypt", "n": 32768, "r": 8, "p": 1, "salt": b64},
                 "eph": b64 (32-byte ephemeral X25519 public key),
                 "wrap_nonce": b64 (12), "wrapped_key": b64 (32 + 16 tag),
                 "nonce": b64 (12)}
    rest      AES-256-GCM(file_key, nonce, tar.gz, aad=header JSON bytes)

Unwrapping: private = scrypt(passphrase, kdf); shared = X25519(private, eph);
wrap_key = HKDF-SHA256(shared, salt=eph, info=b"haven-backup-wrap-v1", 32 bytes);
file_key = AES-GCM-decrypt(wrap_key, wrap_nonce, wrapped_key, aad=b"HAVENBK1").
The plaintext is a gzip tar holding ``haven.db`` (SQLite backup-API snapshot),
``sessions/*``, ``users.json``, ``clients.json``, ``key.json`` (when present) and
``tls/cert.pem`` / ``tls/key.pem`` (when present). Never audio, tmp, logs or a CA key.

Next to each archive is ``<archive>.manifest.json`` (unencrypted; times, version, counts,
the last audit-chain hash and the archive's SHA-256; nothing clinical). Both live in
``<drive>/haven-backups/``.

``data/backup_status.json`` holds times and codes only: ``last_success_at``,
``last_success_drive``, ``last_failure_at``, ``last_failure_code``, ``last_verify_at``
(ticket 05 fills the last).
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import sqlite3
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from . import config

MAGIC = b"HAVENBK1"
HAVEN_VERSION = "0.1.0"
BACKUP_DIR = "haven-backups"
LABELS = ("HAVEN-BACKUP-A", "HAVEN-BACKUP-B")
DAILY, MONTHLY = 14, 12
_SCRYPT = {"n": 2**15, "r": 8, "p": 1}
_NAME = re.compile(r"^haven-(\d{8})-(\d{6})\.havenbak$")
_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"  # no 0/O/1/I/L
WRAP_INFO = b"haven-backup-wrap-v1"

# Failure codes written to the status file.
NO_DRIVE, NOT_INITIALISED, WRITE_FAILED, SNAPSHOT_FAILED, UNEXPECTED = (
    "no_drive", "not_initialised", "write_failed", "snapshot_failed", "unexpected")


class BackupError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


def _crypto():
    try:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    except ImportError:
        raise BackupError(UNEXPECTED, "the cryptography package is needed: pip install cryptography") from None
    return hashes, X25519PrivateKey, X25519PublicKey, AESGCM, HKDF


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def key_file() -> Path:
    return config.DATA_DIR / "backup_key.json"


def status_file() -> Path:
    return config.DATA_DIR / "backup_status.json"


def derive_private_bytes(passphrase: str, salt: bytes) -> bytes:
    return hashlib.scrypt(passphrase.replace("-", "").replace(" ", "").upper().encode("utf-8"), salt=salt,
                          dklen=32, maxmem=64 * 1024 * 1024, **_SCRYPT)


def new_passphrase() -> str:
    groups = ["".join(secrets.choice(_ALPHABET) for _ in range(5)) for _ in range(6)]  # ~148 bits
    return "-".join(groups)


# ---------- init ----------

def init(passphrase: str | None = None, *, force: bool = False) -> str:
    """Creates the public key file and returns the recovery passphrase (shown once)."""
    _, X25519PrivateKey, *_ = _crypto()
    if key_file().exists() and not force:
        raise BackupError("already_initialised", "backup key already exists; backups made with it need its passphrase")
    passphrase = passphrase or new_passphrase()
    salt = secrets.token_bytes(16)
    priv = X25519PrivateKey.from_private_bytes(derive_private_bytes(passphrase, salt))
    from cryptography.hazmat.primitives import serialization
    pub = priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _write_json(key_file(), {"v": 1, "alg": "x25519+scrypt", "kdf": dict(_SCRYPT, name="scrypt"),
                             "salt": _b64(salt), "public": _b64(pub), "created_at": _now()})
    return passphrase


def recovery_sheet(passphrase: str) -> str:
    contact = config.SUPPORT_CONTACT or "（請填寫維護人員的姓名與電話）"
    return "\n".join([
        "══════════ Haven 心港　資料復原單 ══════════",
        "",
        "這張紙是診所資料的「保險箱鑰匙」。請列印後收在安全的地方（例如保險櫃），",
        "不要放在主機旁邊，也不要拍照或存在電腦裡。弄丟就無法解開備份。",
        "",
        f"建立日期：{datetime.now():%Y-%m-%d}",
        "",
        f"備份通行碼：{passphrase}",
        "",
        "Haven 通行碼（登入加密資料用，請手寫在下面）：",
        "　＿＿＿＿＿＿＿＿＿＿＿＿＿＿＿＿＿＿＿＿＿＿＿＿",
        "",
        "還原步驟摘要",
        "  1. 找一台新的或重灌好的主機，安裝 Haven，把備份硬碟（標籤 HAVEN-BACKUP-A 或 B）插上。",
        "  2. 打電話給下方聯絡人，請對方協助執行還原指令。",
        "  3. 依畫面提示輸入上面的「備份通行碼」，等待還原完成。",
        "  4. 啟動 Haven，輸入「Haven 通行碼」，確認個案與紀錄都在。",
        "",
        f"聯絡人：{contact}",
        "",
        "備份硬碟請兩顆輪流使用，每週換一次，另一顆放在診所以外的地方。",
        "這張單子請和備份硬碟分開保管。平常只有主機停電後解鎖、每季還原驗證、換主機時才會用到。",
        "弄丟請馬上聯絡上面的聯絡人；舊的備份仍需要舊的單子，請勿丟棄。",
        "═══════════════════════════════════════════",
        "",
    ])


# ---------- drive discovery ----------

def _unescape_mount(s: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)


def find_drives(labels_dir: Path | str | None = None, mounts_file: Path | str | None = None) -> list[tuple[str, Path]]:
    """Mounted filesystems labelled HAVEN-BACKUP-A / -B, as (label, mount point)."""
    labels_dir = Path(labels_dir or os.environ.get("HAVEN_BACKUP_LABEL_DIR") or "/dev/disk/by-label")
    mounts_file = Path(mounts_file or os.environ.get("HAVEN_BACKUP_MOUNTS") or "/proc/mounts")
    try:
        mounts = {}
        for line in mounts_file.read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split()
            if len(parts) >= 2:
                mounts[os.path.realpath(_unescape_mount(parts[0]))] = Path(_unescape_mount(parts[1]))
    except OSError:
        return []
    found = []
    for label in LABELS:
        link = labels_dir / label
        try:
            dev = os.path.realpath(link) if link.exists() or link.is_symlink() else None
        except OSError:
            dev = None
        if dev and dev in mounts:
            found.append((label, mounts[dev]))
    return found


def _archives(directory: Path) -> list[Path]:
    return sorted(p for p in directory.glob("*.havenbak") if _NAME.match(p.name))


def choose_drive(drives: list[tuple[str, Path]]) -> tuple[str, Path] | None:
    """With both drives in, use the one whose newest backup is older (A/B rotation)."""
    if not drives:
        return None

    def newest(item):
        found = _archives(item[1] / BACKUP_DIR)
        return found[-1].name if found else ""
    return min(drives, key=newest)


# ---------- content ----------

def snapshot_db(src: Path, out: Path) -> None:
    """A consistent copy of the live database (SQLite online backup API)."""
    s = sqlite3.connect(f"file:{src}?mode=ro", uri=True, timeout=60)
    d = sqlite3.connect(out)
    try:
        s.backup(d)  # one step: a single read transaction, so concurrent writers cannot tear it
    finally:
        d.close()
        s.close()


def _db_facts(db: Path) -> tuple[dict, str]:
    c = sqlite3.connect(db)
    try:
        def count(table):
            try:
                return c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            except sqlite3.Error:
                return 0
        counts = {"signed_notes": count("signed_notes"), "audit_rows": count("audit_log")}
        try:
            row = c.execute("SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
        except sqlite3.Error:
            row = None
        return counts, (row[0] if row and row[0] else "")
    finally:
        c.close()


def _tls_files() -> list[tuple[str, Path]]:
    cert = Path(config.TLS_CERT) if config.TLS_CERT else config.DATA_DIR / "tls" / "cert.pem"
    key = Path(config.TLS_KEY) if config.TLS_KEY else config.DATA_DIR / "tls" / "key.pem"
    return [("tls/cert.pem", cert), ("tls/key.pem", key)]


def build_tar(work: Path) -> tuple[bytes, dict, str]:
    data = config.DATA_DIR
    snap = work / "haven.db"
    try:
        snapshot_db(data / "haven.db", snap)
    except sqlite3.Error as e:
        raise BackupError(SNAPSHOT_FAILED, str(e)) from None
    counts, last_hash = _db_facts(snap)
    buf = io.BytesIO()
    sessions = 0
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        tar.add(snap, arcname="haven.db")
        sdir = data / "sessions"
        if sdir.is_dir():
            for p in sorted(sdir.iterdir()):
                if p.is_file() and not p.name.endswith(".tmp"):
                    tar.add(p, arcname=f"sessions/{p.name}")
                    sessions += 1
        for name in ("users.json", "clients.json", "key.json"):
            if (data / name).is_file():
                tar.add(data / name, arcname=name)
        for arc, p in _tls_files():
            if p.is_file():
                tar.add(p, arcname=arc)
    counts["sessions"] = sessions
    for name, field in (("users.json", "users"), ("clients.json", "clients")):
        try:
            counts[field] = len(json.loads((data / name).read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            counts[field] = 0
    return buf.getvalue(), counts, last_hash


# ---------- encryption ----------

def encrypt(plain: bytes) -> bytes:
    hashes, X25519PrivateKey, X25519PublicKey, AESGCM, HKDF = _crypto()
    from cryptography.hazmat.primitives import serialization
    try:
        pubfile = json.loads(key_file().read_text(encoding="utf-8"))
        recipient = X25519PublicKey.from_public_bytes(base64.b64decode(pubfile["public"]))
    except (OSError, ValueError, KeyError):
        raise BackupError(NOT_INITIALISED, "no backup key; run: scripts/backup.py init") from None
    eph = X25519PrivateKey.generate()
    eph_pub = eph.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    wrap_key = HKDF(algorithm=hashes.SHA256(), length=32, salt=eph_pub, info=WRAP_INFO).derive(eph.exchange(recipient))
    file_key, wrap_nonce, nonce = secrets.token_bytes(32), secrets.token_bytes(12), secrets.token_bytes(12)
    header = json.dumps({"v": 1, "kdf": dict(pubfile["kdf"], salt=pubfile["salt"]), "eph": _b64(eph_pub),
                         "wrap_nonce": _b64(wrap_nonce), "wrapped_key": _b64(AESGCM(wrap_key).encrypt(wrap_nonce, file_key, MAGIC)),
                         "nonce": _b64(nonce)}, sort_keys=True).encode("utf-8")
    body = AESGCM(file_key).encrypt(nonce, plain, header)
    return MAGIC + len(header).to_bytes(4, "big") + header + body


def open_archive(path: Path | str, passphrase: str) -> bytes:
    """Decrypts an archive and returns the gzip tar bytes. Raises BackupError on a wrong passphrase
    or a damaged file. (Used by the restore tool and tests; the machine never calls it.)"""
    hashes, X25519PrivateKey, X25519PublicKey, AESGCM, HKDF = _crypto()
    raw = Path(path).read_bytes()
    if raw[:8] != MAGIC:
        raise BackupError("bad_format", "not a Haven backup")
    n = int.from_bytes(raw[8:12], "big")
    header_bytes, body = raw[12:12 + n], raw[12 + n:]
    try:
        h = json.loads(header_bytes)
        kdf = h["kdf"]
        priv_bytes = hashlib.scrypt(passphrase.replace("-", "").replace(" ", "").upper().encode("utf-8"),
                                    salt=base64.b64decode(kdf["salt"]), n=kdf["n"], r=kdf["r"], p=kdf["p"],
                                    dklen=32, maxmem=64 * 1024 * 1024)
        eph_pub = base64.b64decode(h["eph"])
        shared = X25519PrivateKey.from_private_bytes(priv_bytes).exchange(X25519PublicKey.from_public_bytes(eph_pub))
        wrap_key = HKDF(algorithm=hashes.SHA256(), length=32, salt=eph_pub, info=WRAP_INFO).derive(shared)
        file_key = AESGCM(wrap_key).decrypt(base64.b64decode(h["wrap_nonce"]), base64.b64decode(h["wrapped_key"]), MAGIC)
        return AESGCM(file_key).decrypt(base64.b64decode(h["nonce"]), body, header_bytes)
    except Exception as e:  # noqa: BLE001 - wrong passphrase and tampering both end here
        raise BackupError("decrypt_failed", f"cannot open this backup ({type(e).__name__})") from None


# ---------- restore and verify (ticket 05) ----------

VERIFY_WARN_DAYS = 90
_EXTRACT_OK = re.compile(r"^(haven\.db|users\.json|clients\.json|key\.json|sessions/[^/\\]+|tls/(cert|key)\.pem)$")


def _unpack(tar_bytes: bytes, out: Path) -> None:
    """Writes the archive's files under ``out``. Only the names the backup makes are accepted
    (no absolute paths, no ``..``, no links), whatever the tar says."""
    try:
        tar = tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:gz")
        for m in tar.getmembers():
            if not m.isfile() or not _EXTRACT_OK.match(m.name) or ".." in m.name:
                raise BackupError("bad_archive", f"unexpected entry in the archive: {m.name!r}")
            dest = out / m.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(tar.extractfile(m).read())
            os.chmod(dest, 0o600)
    except (tarfile.TarError, OSError, EOFError) as e:
        raise BackupError("bad_archive", f"cannot unpack the archive ({type(e).__name__})") from None


def _check_restored(archive: Path, out: Path) -> dict:
    """Checks an unpacked archive against its manifest and its own audit chain. Returns a summary."""
    from . import store
    db = out / "haven.db"
    if not db.is_file():
        raise BackupError("bad_archive", "haven.db is missing from the archive")
    try:
        counts, last_hash = _db_facts(db)
        chain = store.verify_audit(db)
    except sqlite3.Error as e:
        raise BackupError("bad_database", f"the restored database cannot be read ({e})") from None
    if not chain["ok"]:
        raise BackupError("audit_chain_broken", f"the audit chain is broken at row {chain['first_bad_id']}")
    manifest = json.loads(Path(str(archive) + ".manifest.json").read_text(encoding="utf-8"))
    if (chain["head"] or "") != (manifest.get("audit_last_hash") or "") or last_hash != (manifest.get("audit_last_hash") or ""):
        raise BackupError("audit_head_mismatch", "the last audit hash differs from the manifest")
    sessions = len([p for p in (out / "sessions").iterdir() if p.is_file()]) if (out / "sessions").is_dir() else 0
    counts["sessions"] = sessions
    for name, field in (("users.json", "users"), ("clients.json", "clients")):
        try:
            counts[field] = len(json.loads((out / name).read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            counts[field] = 0
    expected = manifest.get("counts", {})
    wrong = sorted(k for k, v in expected.items() if counts.get(k) != v)
    if wrong:
        raise BackupError("counts_mismatch", "counts differ from the manifest: " + ", ".join(
            f"{k} {counts.get(k)} != {expected[k]}" for k in wrong))
    return {"counts": counts, "audit_head": chain["head"]}


def _open_checked(archive: Path, passphrase: str, out: Path) -> dict:
    """Manifest + SHA-256, decrypt, unpack into ``out`` and check. Raises BackupError."""
    manifest_path = Path(str(archive) + ".manifest.json")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise BackupError("manifest_missing", f"cannot read {manifest_path.name} next to the archive") from None
    try:
        raw = Path(archive).read_bytes()
    except OSError as e:
        raise BackupError("archive_unreadable", str(e)) from None
    if hashlib.sha256(raw).hexdigest() != manifest.get("sha256"):
        raise BackupError("sha256_mismatch", "the archive does not match the SHA-256 in its manifest (damaged or altered)")
    _unpack(open_archive(archive, passphrase), out)
    return _check_restored(Path(archive), out)


def verify_archive(archive: Path | str, passphrase: str) -> dict:
    """Decrypts into a temporary directory (always removed), checks it, and records the time on success."""
    archive = Path(archive)
    tmp_root = config.DATA_DIR / "tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=tmp_root, prefix="restore-verify-") as work:
        summary = _open_checked(archive, passphrase, Path(work))
    update_status(last_verify_at=_now())
    return summary


def restore_archive(archive: Path | str, passphrase: str, into: Path | str) -> dict:
    """Restores into an EMPTY (or missing) directory, after the same checks as verify."""
    into = Path(into)
    if into.exists() and (not into.is_dir() or any(into.iterdir())):
        raise BackupError("not_empty", f"{into} is not an empty directory; restore only into a new, empty data folder")
    created = not into.exists()
    into.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(into, 0o700)
        return _open_checked(Path(archive), passphrase, into)
    except BaseException:
        for p in sorted(into.rglob("*"), reverse=True):  # leave it empty so the next try is allowed
            p.rmdir() if p.is_dir() else p.unlink()
        if created:
            into.rmdir()
        raise


def verify_age_days(now: datetime | None = None) -> float | None:
    """Days since the last successful verify, or None if never."""
    try:
        when = datetime.fromisoformat(read_status().get("last_verify_at") or "")
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.astimezone()
    return ((now or datetime.now().astimezone()) - when).total_seconds() / 86400


# ---------- status ----------

def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _write_json(path: Path, obj: dict) -> None:
    from .files import write_private
    write_private(path, json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encrypt=False)


def read_status() -> dict:
    try:
        d = json.loads(status_file().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def update_status(**fields) -> None:
    st = read_status()
    st.setdefault("last_verify_at", None)
    st.update(fields)
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _write_json(status_file(), st)


def needs_backup() -> bool:
    """Does this install need nightly backups? Yes once accounts exist or Haven listens on the network."""
    from . import accounts
    return accounts.required() or config.HOST not in ("127.0.0.1", "localhost", "::1")


# ---------- retention ----------

def prune(directory: Path, daily: int = DAILY, monthly: int = MONTHLY) -> set[str]:
    """Keeps the newest backup of each of the ``daily`` newest days, plus the newest backup of each of
    the ``monthly`` newest months among the rest (those not already kept as a daily). Deletes the other
    archives and their manifests. Returns the kept archive names."""
    items = []
    for p in _archives(directory):
        m = _NAME.match(p.name)
        items.append((m.group(1) + m.group(2), p))
    items.sort(reverse=True)
    keep: set[str] = set()
    days: set[str] = set()
    for stamp, p in items:
        day = stamp[:8]
        if day in days:
            continue
        if len(days) < daily:
            days.add(day)
            keep.add(p.name)
    months: set[str] = set()
    for stamp, p in items:
        if stamp[:8] in days:
            continue
        month = stamp[:6]
        if month in months:
            continue
        if len(months) < monthly:
            months.add(month)
            keep.add(p.name)
    for _, p in items:
        if p.name not in keep:
            for f in (p, p.with_name(p.name + ".manifest.json")):
                try:
                    f.unlink()
                except FileNotFoundError:
                    pass
    return keep


# ---------- the run ----------

def run_backup(dest: Path | None = None, drives=None, now: datetime | None = None) -> Path:
    """Makes one backup. On failure records the code in the status file and raises BackupError."""
    try:
        if dest is None:
            chosen = choose_drive(drives if drives is not None else find_drives())
            if chosen is None:
                raise BackupError(NO_DRIVE, "no HAVEN-BACKUP-A / HAVEN-BACKUP-B drive is mounted")
            label, mount = chosen
        else:
            label, mount = dest.name, dest
        if not key_file().exists():
            raise BackupError(NOT_INITIALISED, "no backup key; run: scripts/backup.py init")
        out_dir = mount / BACKUP_DIR
        now = now or datetime.now().astimezone()
        tmp_root = config.DATA_DIR / "tmp"
        tmp_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=tmp_root, prefix="backup-") as work:
            plain, counts, last_hash = build_tar(Path(work))
        blob = encrypt(plain)
        name = f"haven-{now:%Y%m%d-%H%M%S}.havenbak"
        manifest = {"format": "HAVENBK1", "created_at": now.isoformat(timespec="seconds"), "haven_version": HAVEN_VERSION,
                    "counts": counts, "audit_last_hash": last_hash, "sha256": hashlib.sha256(blob).hexdigest(),
                    "size": len(blob)}
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            target = out_dir / name
            part = out_dir / (name + ".part")
            part.write_bytes(blob)
            part.replace(target)
            (out_dir / (name + ".manifest.json")).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
            prune(out_dir)
        except OSError as e:
            raise BackupError(WRITE_FAILED, str(e)) from None
        update_status(last_success_at=_now(), last_success_drive=label)
        return target
    except BackupError as e:
        update_status(last_failure_at=_now(), last_failure_code=e.code)
        raise
    except Exception as e:  # noqa: BLE001
        update_status(last_failure_at=_now(), last_failure_code=UNEXPECTED)
        raise BackupError(UNEXPECTED, f"{type(e).__name__}: {e}") from None

"""Makes the HTTPS certificate for Haven on the clinic network.

Development mode (self-signed):

    python3 scripts/make_cert.py 192.168.1.20 haven.local

Writes data/tls/cert.pem and data/tls/key.pem (the key 0600) for the given
addresses and names, valid for two years, and prints the settings to start
Haven with. Needs the ``openssl`` command (present on macOS and Ubuntu).
Browsers warn until that certificate is trusted on each laptop separately.

Clinic mode (internal CA, see docs/deploy/clinic-certs.md):

    python3 scripts/make_cert.py --create-ca --ca-key /media/usb/haven-ca.key --ca-cert /media/usb/haven-ca.pem
    python3 scripts/make_cert.py --issue --ca-key /media/usb/haven-ca.key --ca-cert /media/usb/haven-ca.pem 192.168.1.20 haven.local

--create-ca makes a CA valid for 10 years; its key goes only to the path given (the
vendor's offline USB), never into the data dir. --issue signs a server certificate valid
for 1 year (SAN: the given IPs and names, plus localhost and 127.0.0.1) into data/tls (or --out), reading the CA key from
the given path only while signing; no copy is left. Install the CA certificate (ca.pem,
never a key) once on each laptop. Never copy key.pem off the server.
"""

from __future__ import annotations

import ipaddress
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from haven import config  # noqa: E402


# Always in the certificate: the main PC opens Haven at https://localhost:<port> for unlock,
# accounts and 系統狀態 (Haven also listens on 127.0.0.1 when HAVEN_HOST is a LAN address).
ALWAYS = ("localhost", "127.0.0.1")


def _san(names: list[str]) -> str:
    alt = []
    for name in [*names, *(n for n in ALWAYS if n not in names)]:
        try:
            ipaddress.ip_address(name)
            alt.append(f"IP:{name}")
        except ValueError:
            alt.append(f"DNS:{name}")
    return ",".join(alt)


def _openssl(args: list[str]) -> int:
    try:
        subprocess.run(["openssl", *args], check=True, capture_output=True)
    except FileNotFoundError:
        print("找不到 openssl 指令。", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as e:
        print(e.stderr.decode(errors="replace"), file=sys.stderr)
        return 1
    return 0


def _flag(argv: list[str], name: str) -> str | None:
    """Removes ``name value`` from argv and returns the value."""
    if name in argv:
        i = argv.index(name)
        if i + 1 < len(argv):
            value = argv[i + 1]
            del argv[i:i + 2]
            return value
    return None


def create_ca(argv: list[str]) -> int:
    key, cert = _flag(argv, "--ca-key"), _flag(argv, "--ca-cert")
    if not key or not cert:
        print("用法：make_cert.py --create-ca --ca-key <離線 USB 上的私鑰路徑> --ca-cert <CA 憑證路徑>", file=sys.stderr)
        return 2
    key, cert = Path(key).resolve(), Path(cert).resolve()
    if config.DATA_DIR.resolve() in key.parents:
        print("CA 私鑰不能放在資料目錄裡，請指定離線 USB 的路徑。", file=sys.stderr)
        return 2
    if key.exists() or cert.exists():
        print("指定的路徑已經有檔案，不會覆蓋。", file=sys.stderr)
        return 2
    conf = ("[req]\ndistinguished_name=dn\nx509_extensions=v3\nprompt=no\n[dn]\nCN=Haven clinic CA\nO=Haven\n"
            "[v3]\nbasicConstraints=critical,CA:TRUE,pathlen:0\nkeyUsage=critical,keyCertSign,cRLSign\n"
            "subjectKeyIdentifier=hash\n")
    with tempfile.NamedTemporaryFile("w", suffix=".cnf", delete=False) as f:
        f.write(conf)
    old = os.umask(0o077)
    try:
        rc = _openssl(["req", "-x509", "-newkey", "rsa:3072", "-nodes", "-sha256", "-days", "3650",
                       "-keyout", str(key), "-out", str(cert), "-config", f.name])
    finally:
        os.umask(old)
        os.unlink(f.name)
    if rc:
        return rc
    os.chmod(key, 0o600)
    print(f"已產生診所 CA（10 年有效）：憑證 {cert}，私鑰 {key}。\n私鑰請只留在離線 USB，不要複製到主機或任何筆電。")
    return 0


def issue(argv: list[str]) -> int:
    key, cert = _flag(argv, "--ca-key"), _flag(argv, "--ca-cert")
    out_arg = _flag(argv, "--out")
    if not key or not cert or not argv:
        print("用法：make_cert.py --issue --ca-key <私鑰路徑> --ca-cert <CA 憑證路徑> [--out 資料夾] IP 或名稱…", file=sys.stderr)
        return 2
    key, cert = Path(key), Path(cert)
    if not key.is_file() or not cert.is_file():
        print("找不到 CA 私鑰或 CA 憑證，請確認離線 USB 已插上。", file=sys.stderr)
        return 1
    out = Path(out_arg) if out_arg else config.DATA_DIR / "tls"
    out.mkdir(parents=True, exist_ok=True)
    os.chmod(out, 0o700)
    scert, skey = out / "cert.pem", out / "key.pem"
    ext = (f"subjectAltName={_san(argv)}\nbasicConstraints=critical,CA:FALSE\n"
           "keyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n")
    # The CSR and extension file live in a temp dir that is removed afterwards; the CA key is
    # only ever handed to openssl by path.
    with tempfile.TemporaryDirectory() as t:
        ext_f, csr = Path(t) / "ext.cnf", Path(t) / "s.csr"
        ext_f.write_text(ext)
        old = os.umask(0o077)
        try:
            rc = _openssl(["req", "-new", "-newkey", "rsa:2048", "-nodes", "-sha256",
                           "-subj", "/CN=Haven clinic server/O=Haven", "-keyout", str(skey), "-out", str(csr)])
            if not rc:
                rc = _openssl(["x509", "-req", "-in", str(csr), "-CA", str(cert), "-CAkey", str(key), "-sha256",
                               "-days", "365", "-set_serial", "0x" + os.urandom(16).hex(),
                               "-extfile", str(ext_f), "-out", str(scert)])
        finally:
            os.umask(old)
    if rc:
        skey.unlink(missing_ok=True)
        scert.unlink(missing_ok=True)
        return rc
    os.chmod(skey, 0o600)
    shutil.copyfile(cert, out / "ca.pem")  # the public CA certificate, for installing on laptops
    names = ",".join(argv)
    print(f"已用診所 CA 簽發 {scert} 與 {skey}（給 {names}，一年有效，記得在到期前重新簽發）。啟動方式：\n")
    print(f"  HAVEN_HOST=0.0.0.0 HAVEN_HOSTNAMES={names} HAVEN_TLS_CERT={scert} HAVEN_TLS_KEY={skey} python3 -m haven\n")
    print(f"每台筆電只需信任一次 {out / 'ca.pem'}（CA 憑證，不是 key），之後換新的伺服器憑證不必再安裝。")
    return 0


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    if argv[0] == "--create-ca":
        return create_ca(argv[1:])
    if argv[0] == "--issue":
        return issue(argv[1:])
    alt = _san(argv).split(",")
    out = config.DATA_DIR / "tls"
    out.mkdir(parents=True, exist_ok=True)
    os.chmod(out, 0o700)
    cert, key = out / "cert.pem", out / "key.pem"
    conf = ("[req]\ndistinguished_name=dn\nx509_extensions=v3\nprompt=no\n[dn]\nCN=Haven clinic server\nO=Haven\n"
            f"[v3]\nsubjectAltName={','.join(alt)}\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
            "extendedKeyUsage=serverAuth\n")
    with tempfile.NamedTemporaryFile("w", suffix=".cnf", delete=False) as f:
        f.write(conf)
    old = os.umask(0o077)
    try:
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-sha256", "-days", "730",
                        "-keyout", str(key), "-out", str(cert), "-config", f.name], check=True, capture_output=True)
    except FileNotFoundError:
        print("找不到 openssl 指令。", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as e:
        print(e.stderr.decode(errors="replace"), file=sys.stderr)
        return 1
    finally:
        os.umask(old)
        os.unlink(f.name)
    os.chmod(key, 0o600)
    names = ",".join(argv)
    print(f"已產生 {cert} 與 {key}（給 {names}，兩年有效）。啟動方式：\n")
    print(f"  HAVEN_HOST=0.0.0.0 HAVEN_HOSTNAMES={names} HAVEN_TLS_CERT={cert} HAVEN_TLS_KEY={key} python3 -m haven\n")
    print(f"然後在每台筆電或平板上把 {cert.name}（不是 key.pem）安裝成信任的憑證，再開 https://{argv[0]}:{config.PORT}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

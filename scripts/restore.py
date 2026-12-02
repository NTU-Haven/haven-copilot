"""Check or restore an encrypted Haven backup (see haven/backup.py and docs/deploy/clinic-backup.md).

    python3 scripts/restore.py --verify ARCHIVE            # decrypt to a temp dir, check, delete it
    python3 scripts/restore.py ARCHIVE --into DATA_DIR     # restore into a NEW, EMPTY data folder

The recovery passphrase is asked on the terminal, or read from HAVEN_RESTORE_PASSPHRASE (tests).
"""

from __future__ import annotations

import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from haven import backup  # noqa: E402


def main(argv: list[str]) -> int:
    args = [a for a in argv if a != "--verify"]
    verify = "--verify" in argv
    into = None
    if "--into" in args:
        i = args.index("--into")
        into = args[i + 1] if i + 1 < len(args) else None
        args = args[:i] + args[i + 2:]
    if len(args) != 1 or (verify == (into is not None)):
        print(__doc__)
        return 2
    phrase = os.environ.get("HAVEN_RESTORE_PASSPHRASE") or getpass.getpass("備份通行碼 (recovery passphrase): ")
    try:
        if verify:
            s = backup.verify_archive(args[0], phrase)
            print(f"verify ok: {s['counts']}")
        else:
            s = backup.restore_archive(args[0], phrase, into)
            print(f"restored into {into}: {s['counts']}\nStart Haven with HAVEN_DATA_DIR={into} and its own Haven passphrase.")
        return 0
    except backup.BackupError as e:
        print(f"{'verify' if verify else 'restore'} failed ({e.code}): {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""Encrypted backup of the Haven data folder (see haven/backup.py and docs/deploy/clinic-backup.md).

    python3 scripts/backup.py init              # once: makes the key, prints the recovery sheet
    python3 scripts/backup.py run               # what the nightly timer runs
    python3 scripts/backup.py run --dest DIR    # write to DIR instead of a labelled drive (tests)

``init`` prints the recovery passphrase ONCE; print it, it is not saved anywhere.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from haven import backup  # noqa: E402


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in ("init", "run"):
        print(__doc__)
        return 2
    try:
        if argv[0] == "init":
            force = "--force" in argv
            phrase = backup.init(force=force)
            sys.stdout.buffer.write(backup.recovery_sheet(phrase).encode("utf-8"))
            sys.stdout.flush()
            return 0
        dest = Path(argv[argv.index("--dest") + 1]) if "--dest" in argv else None
        target = backup.run_backup(dest)
        print(f"backup written: {target}")
        return 0
    except backup.BackupError as e:
        print(f"backup failed ({e.code}): {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

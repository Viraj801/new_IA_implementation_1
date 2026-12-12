"""Command line for backups. To restore, use scripts/restore.ps1.

key            show the recovery key again
check FILE     open a backup and check every file in it, without changing anything
unpack FILE    step 1 of restoring: open the backup beside the data folder
switch         step 2 of restoring: use it, keeping the old data folder
"""
import argparse
import getpass
import shutil
import sys
import tempfile
from pathlib import Path

from ..config import data_root
from ..bundles import BundleError
from ..errors import BackupError
from ..ledger import Ledger
from . import vault
from .store import check_free, switch, unpack


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m AIEngine.backup", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("key")
    commands.add_parser("switch")
    for name in ("check", "unpack"):
        commands.add_parser(name).add_argument("file", type=Path)
    args = parser.parse_args()
    root = data_root()
    restored = root.with_name(root.name + ".restoring")
    try:
        if args.command == "key":
            key = vault.load_key()
            if key is None:
                raise BackupError("No backup key has been made on this PC.")
            print(vault.recovery_text(key))
        elif args.command == "check":
            with tempfile.TemporaryDirectory() as folder:
                found = _open(args.file, Path(folder) / "check")
            print(f"The backup is good: {found['files']} files from {found['createdUtc']}")
        elif args.command == "unpack":
            Ledger(root)  # opens the signing key now, before anything is changed
            check_free(root)
            if restored.exists():  # left from a restore that was stopped
                shutil.rmtree(restored)
            found = _open(args.file, restored)
            print(f"The backup is good: {found['files']} files from {found['createdUtc']}")
        else:
            kept = switch(root, restored)
            print("Restored." + (f" Your earlier data is kept in {kept}" if kept else ""))
        return 0
    except (BackupError, BundleError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


def _open(backup: Path, target: Path) -> dict:
    key = vault.load_key() if vault.key_path().exists() else None
    if key is not None:
        try:
            return unpack(backup, key, target)
        except BackupError as error:
            if "different key" not in str(error):
                raise
            print(error)
    typed = vault.key_from_text(getpass.getpass("Type the recovery key (it stays hidden): "))
    found = unpack(backup, typed, target)
    if key is None:
        vault.save_key(typed)  # new backups on this PC can be opened with the same key
    return found


if __name__ == "__main__":
    sys.exit(main())

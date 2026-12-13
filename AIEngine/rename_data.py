"""Copy the data of an older installation to the new names. Run by scripts/rename-data.ps1.

copy     copy data and keys, compare every file, then give the copy its new names
check    show that the copy holds the same knowledge, models, chats and history
The old folders are only read.
"""
import argparse
import hashlib
import os
import shutil
import sys
from pathlib import Path

from . import old_names
from .bundles import BundleError, KnowledgeStore
from .config import NEW_ROOT, OLD_ROOT, Limits
from .errors import ModelError
from .ledger import Ledger
from .neural_network.checkpoint import ModelStore
from .windows import key_folder

LEFT_OUT = {"store.lock", ".vs"}  # made again when needed, or made by Visual Studio


class RenameError(Exception):
    """The copy could not be made. The old data is unchanged."""


def copy(old: Path, new: Path, old_keys: Path) -> None:
    if not old.is_dir():
        raise RenameError(f"There is no old data folder: {old}")
    if new.exists():
        print(f"{new} already exists, so it is kept as it is.")
        _copy_keys(old, new, old_keys)
        return
    files = _files(old)
    size = sum(path.stat().st_size for path in files.values())
    if shutil.disk_usage(new.parent).free < size + Limits.min_free_bytes:
        raise RenameError(f"There is not enough free space to copy {size // 2**20} MB.")
    staging = new.with_name(new.name + ".copying")
    if staging.exists():  # left from a copy that was stopped
        shutil.rmtree(staging)
    staging.mkdir(mode=0o700)  # other Windows accounts cannot look inside
    try:
        for name, source in files.items():
            target = staging / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            if _hash(source) != _hash(target):
                raise RenameError(f"This file was not copied correctly: {name}")
        if _files(old).keys() != files.keys():
            raise RenameError("The old data changed while it was copied. Close VThink.SI.")
        old_names.convert(staging)
        _copy_keys(old, new, old_keys)
        os.rename(staging, new)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    print(f"Copied {len(files)} files ({size // 2**20} MB) to {new}")


def _copy_keys(old: Path, new: Path, old_keys: Path) -> None:
    """The record that protects the signed history has a name made from the folder path."""
    renamed = {Ledger.trust_name(old): Ledger.trust_name(new)}
    for source in sorted(path for path in old_keys.rglob("*") if path.is_file()):
        name = source.relative_to(old_keys)
        if name.name.startswith("trust-") and name.name not in renamed:
            continue  # belongs to another data folder
        target = key_folder() / name.with_name(renamed.get(name.name, name.name))
        if target.exists():
            if not name.name.startswith("trust-") and _hash(target) != _hash(source):
                raise RenameError(f"A different key is already there: {target}")
            continue  # the record of the new folder may already be newer
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(target.name + ".copying")
        shutil.copy2(source, temporary)
        os.replace(temporary, target)


def check(new: Path) -> dict:
    """Open the copy as the program does. Raises an error when something does not fit."""
    if not new.is_dir():
        raise RenameError(f"There is no new data folder: {new}")
    ledger = Ledger(new)
    if ledger.is_new or ledger.problem():
        raise RenameError(ledger.problem() or "The signed history was not copied.")
    bundles = KnowledgeStore(new, ledger=ledger).list_bundles()
    broken = [bundle["title"] for bundle in bundles if bundle["problem"]]
    if broken:
        raise RenameError(f"These bundles cannot be used: {', '.join(broken)}")
    models = ModelStore(new)
    active = models.load().version if models.active_path.exists() else None
    return {"bundles": len(bundles), "model": active,
            "chats": len(list((new / "Conversations").rglob("*.jsonl")))}


def _files(root: Path) -> dict[str, Path]:
    return {path.relative_to(root).as_posix(): path for path in sorted(root.rglob("*"))
            if path.is_file() and not LEFT_OUT & set(path.relative_to(root).parts)}


def _hash(path: Path) -> str:
    with open(path, "rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local")
    parser = argparse.ArgumentParser(prog="python -m AIEngine.rename_data", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("copy", "check"))
    parser.add_argument("--old", type=Path, default=OLD_ROOT)
    parser.add_argument("--new", type=Path, default=NEW_ROOT)
    parser.add_argument("--old-keys", type=Path, default=local / old_names.KEY_FOLDER)
    args = parser.parse_args()
    try:
        if args.command == "copy":
            copy(args.old, args.new, args.old_keys)
        found = check(args.new)
        print(f"Checked: {found['bundles']} bundle(s), {found['chats']} chat file(s), "
              f"active model: {found['model'] or 'none'}, signed history is good")
        return 0
    except (RenameError, BundleError, ModelError, OSError, ValueError, KeyError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

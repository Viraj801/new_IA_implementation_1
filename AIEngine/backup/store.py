"""Make, list and restore encrypted backups.

A backup holds the approved knowledge, the trained models, conversations, voices, the change
log and the login accounts. Accounts belong in it because chats and voices are stored under
account numbers: without them, a restored chat could end up with a different person.
"""
import hashlib
import json
import os
import re
import shutil
import sys
import threading
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath

from .. import old_names
from ..bundles import BundleError, KnowledgeStore, read_bundle
from ..config import Limits
from ..errors import BackupError
from ..ledger import Ledger
from ..ledger.history import BACKUP_NOTE
from . import vault

FOLDERS = ("Knowledge", "Ledger", "Conversations", "Audio", "Audit", "Models/vthink_base_model")
NAME = re.compile(r"vthink-\d{8}-\d{6}\.backup")
EVERY = timedelta(hours=24)
DEFAULTS = {"folder": None, "keep": 14, "automatic": True}


class BackupStore:
    def __init__(self, store: KnowledgeStore):
        self.store, self.root = store, store.root
        self.settings_path = self.root / "Backups" / "settings.json"
        self.last_path = self.root / "Backups" / "last.json"
        self._running = threading.Lock()

    def status(self) -> dict:
        settings = self.settings()
        folder = Path(settings["folder"]) if settings["folder"] else None
        backups = self._backups(folder) if folder else []
        key_ready = vault.key_path().exists()
        newest = _time(backups[0]) if backups else None
        return {
            "settings": settings, "keyReady": key_ready, "running": self._running.locked(),
            "suggestion": suggested_folder(self.root),
            "sameDisk": bool(folder) and same_disk(folder, self.root),
            "last": _read(self.last_path),
            "due": bool(folder and key_ready and settings["automatic"]
                        and (newest is None or datetime.now(timezone.utc) - newest >= EVERY)),
            "backups": [{"name": path.name, "bytes": path.stat().st_size,
                         "timeUtc": _time(path).isoformat()} for path in backups]}

    def settings(self) -> dict:
        return {**DEFAULTS, **(_read(self.settings_path) or {})}

    def set_settings(self, folder: str, keep: int, automatic: bool) -> None:
        path = Path(folder.strip())
        if not re.match(r"[A-Za-z]:[\\/]", str(path)) or ".." in path.parts:
            raise BackupError("Enter a full folder path, for example D:\\VThinkBackups.")
        if path.resolve().is_relative_to(self.root.resolve()):
            raise BackupError("Choose a folder outside the data folder.")
        try:
            path.mkdir(parents=True, exist_ok=True)
            probe = path / ".vthink-write-test"
            probe.write_bytes(b"")
            probe.unlink()
        except OSError as error:
            raise BackupError(f"This folder cannot be used: {path}") from error
        _write(self.settings_path, {"folder": str(path), "keep": max(1, min(keep, 365)),
                                    "automatic": automatic})

    def create_key(self) -> str:
        """Make the key once and return the recovery key to write down."""
        key = os.urandom(32)
        vault.save_key(key)
        return vault.recovery_text(key)

    def run(self, login: dict) -> dict:
        if not self._running.acquire(blocking=False):
            raise BackupError("A backup is already running.")
        try:
            result = {"ok": True, **self._run(login)}
        except (BackupError, BundleError, OSError) as error:
            text = str(error) if not isinstance(error, OSError) \
                else f"The backup could not be written: {error.strerror or error}"
            _write(self.last_path, {"ok": False, "timeUtc": _now(), "error": text})
            raise BackupError(text) from error
        finally:
            self._running.release()
        _write(self.last_path, result)
        return result

    # ---- Internal ----

    def _run(self, login: dict) -> dict:
        settings, key = self.settings(), vault.load_key()
        if not settings["folder"]:
            raise BackupError("Choose a backup folder first.")
        if key is None:
            raise BackupError("Create the backup key first.")
        folder = Path(settings["folder"])
        if not folder.is_dir():
            raise BackupError(f"The backup folder is not there: {folder}. Is the disk connected?")
        size = sum(path.stat().st_size for _, path in _files(self.root, FOLDERS))
        if shutil.disk_usage(folder).free < size + Limits.min_free_bytes:
            raise BackupError("There is not enough free space in the backup folder.")
        for leftover in folder.glob("vthink-*.backup.partial"):
            leftover.unlink()
        target = folder / f"vthink-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.backup"
        if target.exists():
            raise BackupError("A backup was made a moment ago.")
        partial = target.with_name(target.name + ".partial")
        try:
            with open(partial, "wb") as output:
                count = self._write_archive(output, key, login)
                output.flush()
                os.fsync(output.fileno())
            with open(partial, "rb") as source:  # read it back before trusting it
                for _ in vault.unseal(source, key):
                    pass
            os.rename(partial, target)
        finally:
            partial.unlink(missing_ok=True)
        for old in self._backups(folder)[settings["keep"]:]:
            old.unlink(missing_ok=True)
        return {"timeUtc": _now(), "name": target.name, "files": count}

    def _write_archive(self, output, key: bytes, login: dict) -> int:
        sealer, listed = vault.Sealer(output, key), {}
        with zipfile.ZipFile(sealer, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
            def add(name: str, chunks) -> None:
                digest, size = hashlib.sha256(), 0
                with archive.open(name, "w", force_zip64=True) as entry:
                    for chunk in chunks:
                        entry.write(chunk)
                        digest.update(chunk)
                        size += len(chunk)
                listed[name] = {"size": size, "sha256": digest.hexdigest()}

            with self.store.paused():  # the catalog and its bundles must fit together
                for name, path in _files(self.root, FOLDERS[:2]):
                    with open(path, "rb") as source:
                        add(name, _chunks(source))
                if self.store.ledger:  # refuses when the history was changed by someone
                    add(f"Ledger/{BACKUP_NOTE}", [self.store.ledger.for_backup()])
            for name, path in _files(self.root, FOLDERS[2:]):
                try:
                    source = open(path, "rb")
                except FileNotFoundError:
                    continue  # deleted by its owner a moment ago
                with source:
                    add(name, _chunks(source))
            add("login.json", [json.dumps(login, ensure_ascii=False).encode("utf-8")])
            archive.writestr("manifest.json", json.dumps(
                {"formatVersion": 1, "createdUtc": _now(), "files": listed}, ensure_ascii=False))
        sealer.finish()
        return len(listed)

    @staticmethod
    def _backups(folder: Path) -> list[Path]:
        """Newest first. Only files with our own name pattern are ever listed or removed."""
        if not folder.is_dir():
            return []
        return sorted((path for path in folder.iterdir() if NAME.fullmatch(path.name)),
                      key=lambda path: path.name, reverse=True)


# ---- Restoring. The website is stopped while this happens. ----

def unpack(backup: Path, key: bytes, target: Path) -> dict:
    """Open a backup into a new folder and check every file. Nothing existing is changed."""
    if target.exists():
        raise BackupError(f"This folder already exists: {target}")
    target.mkdir(mode=0o700, parents=True)  # other Windows accounts cannot look inside
    archive_path = target / "archive.tmp"
    try:
        with open(backup, "rb") as source, open(archive_path, "wb") as output:
            for piece in vault.unseal(source, key):
                output.write(piece)
        with zipfile.ZipFile(archive_path) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            if manifest["formatVersion"] != 1:
                raise BackupError("This backup was made by a newer version of VThink.SI.")
            if set(archive.namelist()) != {*manifest["files"], "manifest.json"}:
                raise BackupError("The backup does not match its list of files.")
            for name, expected in manifest["files"].items():
                path = _inside(target, name)
                path.parent.mkdir(parents=True, exist_ok=True)
                digest = hashlib.sha256()
                with archive.open(name) as source, open(path, "xb") as output:
                    for chunk in _chunks(source):
                        digest.update(chunk)
                        output.write(chunk)
                if digest.hexdigest() != expected["sha256"]:
                    raise BackupError(f"A file in the backup is damaged: {name}")
        archive_path.unlink()
        old_names.convert(target)  # a backup from before doc-v1.10
        for bundle in (target / "Knowledge").glob("*.vkb"):
            read_bundle(bundle, Limits())
        return {"createdUtc": manifest["createdUtc"], "files": len(manifest["files"])}
    except BaseException as error:
        shutil.rmtree(target, ignore_errors=True)
        if isinstance(error, (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile)):
            raise BackupError(f"The backup could not be opened: {error}") from error
        if isinstance(error, BundleError):
            raise BackupError(f"A bundle in the backup is not valid: {error}") from error
        raise


def switch(root: Path, restored: Path) -> Path | None:
    """Use the restored folder. The old one is kept beside it, never deleted."""
    (restored / "login.json").unlink(missing_ok=True)
    kept = None
    try:
        if root.exists():
            kept = root.with_name(f"{root.name}.before-restore-{datetime.now():%Y%m%d-%H%M%S}")
            os.rename(root, kept)
        os.rename(restored, root)
        old_login = root / "login.before-restore.json"
        if kept and old_login.exists():
            os.replace(old_login, kept / old_login.name)
    except OSError as error:
        if kept and kept.exists() and not root.exists():
            os.rename(kept, root)
        raise BackupError(IN_USE) from error
    Ledger(root).trust_restored()
    settings = kept / "Backups" / "settings.json" if kept else None
    if settings and settings.exists():  # daily backups must go on after a restore
        (root / "Backups").mkdir(exist_ok=True)
        shutil.copyfile(settings, root / "Backups" / "settings.json")
    return kept


IN_USE = ("The data folder is in use. Stop VThink.SI, training, and any window that shows "
          "the folder, then try again.")


def check_free(root: Path) -> None:
    """Notice early when the data folder cannot be switched."""
    if root.exists():
        probe = root.with_name(root.name + ".switch-test")
        try:
            os.rename(root, probe)
            os.rename(probe, root)
        except OSError as error:
            raise BackupError(IN_USE) from error


# ---- Disks ----

def disk_number(path: Path) -> int | None:
    """Which physical disk a folder is on, or None when Windows does not say."""
    drive = path.drive or Path.cwd().drive
    if sys.platform != "win32" or not re.fullmatch(r"[A-Za-z]:", drive):
        return None
    import ctypes
    kernel = ctypes.WinDLL("kernel32")
    kernel.CreateFileW.restype = ctypes.c_void_p
    handle = kernel.CreateFileW(f"\\\\.\\{drive}", 0, 3, None, 3, 0, None)
    if handle in (None, ctypes.c_void_p(-1).value):
        return None
    try:
        result, size = (ctypes.c_uint32 * 3)(), ctypes.c_uint32()
        found = kernel.DeviceIoControl(ctypes.c_void_p(handle), 0x2D1080, None, 0, result,
                                       ctypes.sizeof(result), ctypes.byref(size), None)
        return int(result[1]) if found else None
    finally:
        kernel.CloseHandle(ctypes.c_void_p(handle))


def same_disk(first: Path, second: Path) -> bool:
    a, b = disk_number(first), disk_number(second)
    return a == b if a is not None and b is not None else first.drive == second.drive


def suggested_folder(root: Path) -> str | None:
    """A folder on a different physical disk, because a disk failure takes every partition."""
    for letter in "DEFGHIJKLMNOPQRSTUVWXYZ":
        drive = Path(f"{letter}:\\")
        if disk_number(drive) is not None and drive.exists() and not same_disk(drive, root):
            return str(drive / "VThinkBackups")
    return None


# ---- Small helpers ----

def _files(root: Path, folders: tuple[str, ...]):
    for folder in folders:
        for path in sorted((root / folder).rglob("*")):
            relative = path.relative_to(root).as_posix()
            unfinished = path.suffix == ".tmp" or "/." in relative
            if path.is_file() and not unfinished:
                yield relative, path


def _inside(target: Path, name: str) -> Path:
    parts = PurePosixPath(name).parts
    allowed = name == "login.json" or any(name.startswith(folder + "/")
                                           for folder in (*FOLDERS, old_names.MODELS))
    if not allowed or ".." in parts or re.search(r'[\\:*?"<>|]', name):
        raise BackupError(f"The backup contains an unexpected file: {name}")
    return target.joinpath(*parts)


def _chunks(source):
    while chunk := source.read(vault.PIECE):
        yield chunk


def _time(path: Path) -> datetime:
    return datetime.strptime(path.name[7:22], "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None


def _write(path: Path, value: dict) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False), "utf-8")
    os.replace(temporary, path)

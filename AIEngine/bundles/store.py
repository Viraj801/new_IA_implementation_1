"""The knowledge store on the local SSD.

Bundle files never change after they are written. catalog.json says which version
of each bundle is in use, and replacing that one small file is the atomic switch.
If the PC stops part-way, the old catalog still points to complete files.
"""
import hashlib
import json
import os
import re
import shutil
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from ..config import DATA_FOLDERS, Limits
from ..windows import read, replace
from .format import (BUNDLE_ID, BundleError, BundleInfo, DocumentInput, SPACE_ID,
                     create_bundle, read_bundle, require_id)

STORED_NAME = re.compile(r"(bundle_[a-z0-9_-]{1,56})\.v([0-9]{6})\.vkb")


class KnowledgeStore:
    def __init__(self, root: Path, limits: Limits = Limits(), ledger=None):
        self.ledger = ledger  # the signed history, see ledger/history.py
        self.root, self.limits = Path(root), limits
        for folder in DATA_FOLDERS:
            (self.root / folder).mkdir(parents=True, exist_ok=True)
        self.knowledge = self.root / "Knowledge"
        self.staging = self.root / "Working" / "ingestion_staging"
        self.orphaned = self.root / "Working" / "orphaned"
        self.staging.mkdir(exist_ok=True)
        self.catalog_path = self.knowledge / "catalog.json"
        self._thread_lock = threading.Lock()
        self.recover()

    # ---- Reading ----

    def list_bundles(self, space_id: str | None = None) -> list[dict]:
        found = [{"bundleId": bundle_id, **entry}
                 for bundle_id, entry in sorted(self._catalog().items())
                 if not entry["deleting"] and space_id in (None, entry["spaceId"])]
        if self.ledger:
            for entry in found:
                entry["problem"] = self.ledger.bundle_problem(
                    entry["bundleId"], entry, self._path(entry["bundleId"], entry["version"]))
        return found

    def active_paths(self, space_id: str) -> list[Path]:
        """Bundles that search may use. A knowledge space is always required."""
        require_id(SPACE_ID, space_id, "knowledge space")
        return [self._path(entry["bundleId"], entry["version"])
                for entry in self.list_bundles(space_id)
                if entry["active"] and not entry.get("problem")]

    def inspect(self, bundle_id: str) -> BundleInfo:
        entry = self._entry(self._catalog(), bundle_id)
        return read_bundle(self._path(bundle_id, entry["version"]), self.limits)

    def paused(self):
        """Hold back changes while a backup copies the catalog and its bundles."""
        return self._lock()

    # ---- Adding ----

    def create(self, space_id: str, title: str, documents: list[DocumentInput],
               bundle_id: str | None = None, actor: str = "local") -> BundleInfo:
        """Build a bundle, or a new version when bundle_id already exists."""
        with self._change("create", actor) as (catalog, audit):
            version = 1
            if bundle_id is None:
                bundle_id = f"bundle_{uuid.uuid4().hex[:12]}"
            elif bundle_id in catalog:
                version = self._next_version(bundle_id)
            audit["bundleId"] = bundle_id
            try:
                size = sum(os.path.getsize(document.path) for document in documents)
            except OSError as error:
                raise BundleError(f"Cannot read file: {error.filename}") from error
            self._check_space(size)
            with self._staged_file() as staged:
                create_bundle(staged, bundle_id, space_id, title, documents, version)
                return self._install(catalog, audit, staged)

    def import_bundle(self, source: Path, actor: str = "local") -> BundleInfo:
        """Copy a bundle in, then check the copy. It stays inactive if it is new."""
        with self._change("import", actor) as (catalog, audit):
            try:
                size = os.path.getsize(source)
                if size > self.limits.bundle_bytes:
                    raise BundleError("The bundle is larger than the allowed size.")
                self._check_space(size)
                with self._staged_file() as staged:
                    shutil.copyfile(source, staged)
                    return self._install(catalog, audit, staged)
            except OSError as error:
                raise BundleError(f"Cannot import the bundle: {error}") from error

    # ---- Managing ----

    def set_active(self, bundle_id: str, active: bool, actor: str = "local") -> None:
        with self._change("activate" if active else "deactivate", actor, bundle_id) \
                as (catalog, audit):
            entry = self._entry(catalog, bundle_id)
            if active:
                self._require_signed(bundle_id, entry, entry["version"])
                read_bundle(self._path(bundle_id, entry["version"]), self.limits)
            entry["active"] = active
            self._sign(audit, bundle_id, entry)
            self._save(catalog)

    def rollback(self, bundle_id: str, actor: str = "local") -> int:
        """Go back to the version used before the last update."""
        with self._change("rollback", actor, bundle_id) as (catalog, audit):
            entry = self._entry(catalog, bundle_id)
            previous = entry["previousVersion"]
            if previous is None:
                raise BundleError("There is no previous version to go back to.")
            self._require_signed(bundle_id, entry, previous)
            info = read_bundle(self._path(bundle_id, previous), self.limits)
            self._check_duplicates(catalog, info)
            entry.update(version=previous, previousVersion=entry["version"],
                         title=info.metadata["title"], documents=_summary(info))
            audit["bundleVersion"] = previous
            self._sign(audit, bundle_id, entry)
            self._save(catalog)
            return previous

    def confirm(self, bundle_id: str, actor: str = "local") -> None:
        """Accept the current version and remove the other kept one."""
        with self._change("confirm", actor, bundle_id) as (catalog, _):
            entry = self._entry(catalog, bundle_id)
            read_bundle(self._path(bundle_id, entry["version"]), self.limits)
            entry["previousVersion"] = None
            self._save(catalog)
            self._remove_files(bundle_id, keep={entry["version"]})

    def export(self, bundle_id: str, destination: Path, actor: str = "local") -> Path:
        """Save a checked copy. An existing file is never overwritten."""
        with self._change("export", actor, bundle_id) as (catalog, _):
            entry = self._entry(catalog, bundle_id)
            destination = Path(destination)
            if destination.is_dir():
                destination /= f"{bundle_id}.vkb"
            if destination.exists():
                raise BundleError(f"A file already exists: {destination}")
            temporary = destination.with_name(f".{uuid.uuid4().hex}.tmp")
            try:
                shutil.copyfile(self._path(bundle_id, entry["version"]), temporary)
                read_bundle(temporary, self.limits)
                _flush(temporary)
                os.rename(temporary, destination)
            except OSError as error:
                raise BundleError(f"Cannot export the bundle: {error}") from error
            finally:
                temporary.unlink(missing_ok=True)
            return destination

    def delete(self, bundle_id: str, actor: str = "local") -> None:
        """Stop using a bundle, then remove all its versions from this store."""
        with self._change("delete", actor, bundle_id) as (catalog, audit):
            entry = self._entry(catalog, bundle_id)
            self._sign(audit, bundle_id, entry, deleted=True)
            entry.update(active=False, deleting=True)
            self._save(catalog)
            self._finish_delete(catalog, bundle_id)

    # ---- Shared spaces: make this PC match the signed history ----

    def apply_shared(self, space_id: str) -> list[dict]:
        """Carry out signed changes from other PCs. Returns the bundles that must be fetched."""
        missing = []
        with self._lock():
            catalog = self._catalog()
            for entry in self.ledger.current(space_id):
                bundle_id, version = entry["bundleId"], entry["version"]
                held = catalog.get(bundle_id)
                if held and held["spaceId"] != space_id:
                    continue  # the same bundle was imported into another space on this PC
                if entry["deleted"]:
                    if held:
                        held.update(active=False, deleting=True)
                        self._save(catalog)
                        self._finish_delete(catalog, bundle_id)
                        self._note_shared("delete", entry)
                elif not self.ledger.file_is_signed(space_id, bundle_id, version,
                                                    self._path(bundle_id, version)):
                    missing.append(entry)
                elif held is None or (held["version"], held["active"]) != (version, entry["active"]):
                    info = read_bundle(self._path(bundle_id, version), self.limits)
                    self._use_shared(catalog, entry, info)
        return missing

    def receive(self, entry: dict, staged: Path) -> None:
        """Take in the file of a signed bundle. Nothing about the file is trusted before this."""
        with open(staged, "rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != entry["sha256"]:
                raise BundleError("The other PC sent a file that does not match the history.")
        info = read_bundle(staged, self.limits)
        if (info.bundle_id, info.space_id, info.version) != (
                entry["bundleId"], entry["space"], entry["version"]):
            raise BundleError("The other PC sent a different bundle.")
        with self._lock():
            if entry not in self.ledger.current(entry["space"]):
                return  # it was changed again while the file was on its way
            catalog = self._catalog()
            if catalog.get(info.bundle_id, {"spaceId": info.space_id})["spaceId"] != info.space_id:
                return
            _flush(staged)
            replace(staged, self._path(info.bundle_id, info.version))
            self._use_shared(catalog, entry, info)

    def leave_shared(self, space_id: str) -> None:
        """Remove this PC's copy of a space that belongs to another PC."""
        with self._change("leave space", "local") as (catalog, audit):
            audit["space"] = space_id
            if self.ledger.owner(space_id) == self.ledger.me:
                raise BundleError("This space belongs to this PC. Delete its files instead.")
            for bundle_id in [name for name, entry in catalog.items()
                              if entry["spaceId"] == space_id]:
                catalog[bundle_id].update(active=False, deleting=True)
                self._save(catalog)
                self._finish_delete(catalog, bundle_id)
            self.ledger.leave(space_id)

    def shared_file(self, space_id: str, sha256: str) -> Path | None:
        """The file another member asks for, if this PC has exactly this one."""
        catalog = self._catalog()
        for (space, bundle_id, version), signed in self.ledger.signed_files().items():
            path = self._path(bundle_id, version)
            # A publisher may sign any name, also that of a file in another space of this PC.
            if (space, signed) == (space_id, sha256) \
                    and catalog.get(bundle_id, {}).get("spaceId") == space_id \
                    and self.ledger.file_is_signed(space, bundle_id, version, path):
                return path
        return None

    def staged_file(self):
        """A place to receive a file. It is removed afterwards."""
        return self._staged_file()

    def check_space(self, needed: int) -> None:
        self._check_space(needed)

    def _use_shared(self, catalog: dict, entry: dict, info: BundleInfo) -> None:
        held = catalog.get(info.bundle_id)
        previous = held and (held["previousVersion"] if held["version"] == info.version
                             else held["version"])
        catalog[info.bundle_id] = {
            "spaceId": info.space_id, "title": info.metadata["title"], "version": info.version,
            "previousVersion": previous, "active": entry["active"], "deleting": False,
            "documents": _summary(info)}
        self._save(catalog)
        self._remove_files(info.bundle_id, keep={info.version, previous})
        self._note_shared(entry["action"], entry)

    def _note_shared(self, action: str, entry: dict) -> None:
        self._audit({"action": f"shared {action}", "actor": f"PC {entry['key'][:16]}",
                     "bundleId": entry["bundleId"], "bundleVersion": entry["version"],
                     "result": "ok"})

    def recover(self) -> list[str]:
        """Clean up after an interrupted change. Runs each time the store opens."""
        messages = []
        with self._lock():
            for leftover in self.staging.iterdir():
                leftover.unlink()
                messages.append(f"Removed unfinished file {leftover.name}")
            catalog = self._load_or_rebuild(messages)
            for bundle_id in [b for b, entry in catalog.items() if entry["deleting"]]:
                self._finish_delete(catalog, bundle_id)
                messages.append(f"Finished deleting {bundle_id}")
            for path in self.knowledge.glob("*.vkb"):
                match = STORED_NAME.fullmatch(path.name)
                entry = catalog.get(match[1]) if match else None
                if entry and int(match[2]) in (entry["version"], entry["previousVersion"]):
                    continue
                self.orphaned.mkdir(exist_ok=True)
                os.replace(path, self.orphaned / path.name)
                messages.append(f"Moved unused file {path.name} to Working/orphaned")
            if self.ledger and self.ledger.is_new:
                self.ledger.adopt(catalog, self._path)
                messages.append("Started the signed history")
            if messages:
                self._audit({"action": "recover", "actor": "system", "result": "ok",
                             "details": messages})
        return messages

    def accept_history(self) -> None:
        """Start the signed history again after damage. All knowledge is switched off."""
        with self._change("accept history", "local") as (catalog, _):
            for entry in catalog.values():
                entry["active"] = False
            self._save(catalog)
            self.ledger.reject()
            self.ledger.adopt(catalog, self._path)

    # ---- Internal ----

    def _sign(self, audit: dict, bundle_id: str, entry: dict, deleted: bool = False) -> None:
        """Sign a change before it takes effect. If the PC stops in between, the bundle is
        simply not used until an administrator turns it on again."""
        if self.ledger:
            path = None if deleted else self._path(bundle_id, entry["version"])
            self.ledger.record(audit["action"], audit["actor"], bundle_id, entry, path, deleted)

    def _require_signed(self, bundle_id: str, entry: dict, version: int) -> None:
        if not self.ledger:
            return
        from ..ledger.history import BROKEN, CHANGED
        if self.ledger.problem():
            raise BundleError(BROKEN)
        if not self.ledger.file_is_signed(entry["spaceId"], bundle_id, version,
                                          self._path(bundle_id, version)):
            raise BundleError(CHANGED)

    def _install(self, catalog: dict, audit: dict, staged: Path) -> BundleInfo:
        info = read_bundle(staged, self.limits)
        audit.update(bundleId=info.bundle_id, bundleVersion=info.version)
        current = catalog.get(info.bundle_id)
        if current:
            if current["deleting"]:
                raise BundleError("This bundle is still being deleted.")
            if current["spaceId"] != info.space_id:
                raise BundleError("This bundle belongs to a different knowledge space.")
            newest = max(current["version"], current["previousVersion"] or 0)
            if info.version <= newest:
                raise BundleError(f"Version {newest} of this bundle is already stored.")
        self._check_duplicates(catalog, info)
        if self.ledger:
            self.ledger.require_publisher(info.space_id)
        _flush(staged)
        os.replace(staged, self._path(info.bundle_id, info.version))
        catalog[info.bundle_id] = {
            "spaceId": info.space_id, "title": info.metadata["title"],
            "version": info.version,
            "previousVersion": current["version"] if current else None,
            # New knowledge waits for the admin; an update keeps the current setting.
            "active": current["active"] if current else False,
            "deleting": False, "documents": _summary(info),
        }
        self._sign(audit, info.bundle_id, catalog[info.bundle_id])
        self._save(catalog)
        if current:
            self._remove_files(info.bundle_id, keep={info.version, current["version"]})
        return info

    def _check_duplicates(self, catalog: dict, info: BundleInfo) -> None:
        hashes = [document["sha256"] for document in info.documents]
        if len(set(hashes)) != len(hashes):
            raise BundleError("The same file was added twice.")
        for bundle_id, entry in catalog.items():
            if bundle_id == info.bundle_id or entry["spaceId"] != info.space_id:
                continue
            for document in entry["documents"]:
                if document["sha256"] in hashes:
                    raise BundleError(f"{document['fileName']} is already in {bundle_id}.")

    def _next_version(self, bundle_id: str) -> int:
        return 1 + max(int(match[2]) for path in self.knowledge.glob("*.vkb")
                       if (match := STORED_NAME.fullmatch(path.name)) and match[1] == bundle_id)

    def _path(self, bundle_id: str, version: int) -> Path:
        return self.knowledge / f"{bundle_id}.v{version:06d}.vkb"

    def _entry(self, catalog: dict, bundle_id: str) -> dict:
        require_id(BUNDLE_ID, bundle_id, "bundle ID")
        entry = catalog.get(bundle_id)
        if entry is None or entry["deleting"]:
            raise BundleError(f"Bundle not found: {bundle_id}")
        return entry

    def _remove_files(self, bundle_id: str, keep: set[int] = frozenset()) -> None:
        for path in self.knowledge.glob("*.vkb"):
            match = STORED_NAME.fullmatch(path.name)
            if match and match[1] == bundle_id and int(match[2]) not in keep:
                path.unlink()

    def _finish_delete(self, catalog: dict, bundle_id: str) -> None:
        self._remove_files(bundle_id)
        del catalog[bundle_id]
        self._save(catalog)

    def _check_space(self, needed: int) -> None:
        if shutil.disk_usage(self.root).free < needed + self.limits.min_free_bytes:
            raise BundleError("There is not enough free space on the data drive.")

    @contextmanager
    def _staged_file(self):
        path = self.staging / f"{uuid.uuid4().hex}.tmp"
        try:
            yield path
        finally:
            path.unlink(missing_ok=True)

    def _catalog(self) -> dict:
        return json.loads(read(self.catalog_path))["bundles"]

    def _save(self, catalog: dict) -> None:
        temporary = self.catalog_path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"formatVersion": 1, "bundles": catalog},
                                        ensure_ascii=False, indent=2), "utf-8")
        _flush(temporary)
        replace(temporary, self.catalog_path)

    def _load_or_rebuild(self, messages: list[str]) -> dict:
        try:
            return self._catalog()
        except FileNotFoundError:
            pass
        except (ValueError, KeyError, TypeError):
            os.replace(self.catalog_path, self.catalog_path.with_suffix(".damaged"))
            messages.append("The catalog was damaged and has been rebuilt")
        # Rebuilt bundles start inactive, so nothing is used without admin approval.
        catalog: dict = {}
        for path in sorted(self.knowledge.glob("*.vkb")):
            match = STORED_NAME.fullmatch(path.name)
            try:
                info = read_bundle(path, self.limits)
            except BundleError as error:
                messages.append(f"{path.name}: {error}")
                continue
            if not match or (info.bundle_id, info.version) != (match[1], int(match[2])):
                continue
            older = catalog.get(info.bundle_id)
            catalog[info.bundle_id] = {
                "spaceId": info.space_id, "title": info.metadata["title"],
                "version": info.version,
                "previousVersion": older["version"] if older else None,
                "active": False, "deleting": False, "documents": _summary(info),
            }
            messages.append(f"Found {path.name}; it is inactive until activated")
        self._save(catalog)
        return catalog

    @contextmanager
    def _change(self, action: str, actor: str, bundle_id: str | None = None):
        """Lock the store, run one change, and record whether it worked."""
        audit = {"action": action, "actor": actor, "bundleId": bundle_id}
        with self._lock():
            try:
                yield self._catalog(), audit
            except Exception as error:
                self._audit({**audit, "result": "failed", "error": str(error)})
                raise
            self._audit({**audit, "result": "ok"})

    def _audit(self, record: dict) -> None:
        record = {"timeUtc": datetime.now(timezone.utc).isoformat(timespec="seconds"), **record}
        with open(self.root / "Audit" / "knowledge.jsonl", "a", encoding="utf-8") as log:
            log.write(json.dumps(record, ensure_ascii=False) + "\n")

    @contextmanager
    def _lock(self):
        """Allow one change at a time, across threads and programs."""
        with self._thread_lock, open(self.root / "Working" / "store.lock", "a+b") as handle:
            handle.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX)
            except OSError as error:
                raise BundleError("Another program is changing the knowledge store.") from error
            try:
                yield
            finally:
                if os.name == "nt":
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def _summary(info: BundleInfo) -> list[dict]:
    return [{key: document[key] for key in ("documentId", "fileName", "sha256",
                                            "processingStatus")}
            for document in info.documents]


def _flush(path: Path) -> None:
    """Make sure the bytes are on the disk before the file is used."""
    with open(path, "r+b") as handle:
        os.fsync(handle.fileno())

"""A signed, linked history of every change to approved knowledge.

Ledger/<space>/<key>.jsonl   one chain for each PC that makes changes in a space

Each line is signed and holds the fingerprint of the line before it. Outside the data folder,
protected by Windows, this PC also remembers which keys it trusts and the newest line of
every chain. So a changed, removed, reordered or cut-off line is noticed.

For each bundle the entry with the highest counter is the true one. Later, when PCs share
their chains, all of them reach the same result from the same lines.
"""
import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from ..bundles.format import SPACE_ID, BundleError
from ..windows import ProtectionError, key_folder, protect, unprotect

LINE, SEAL = b"vthink history 1\0", b"vthink seal 1\0"
START = "0" * 64
KEY = re.compile(r"[0-9a-f]{64}")
BROKEN = ("The signed history of your knowledge does not match, so no knowledge is used. Restore "
          "a backup, or run: python -m AIEngine.ledger accept")
CHANGED = ("This bundle was changed outside VThink.SI, so it is not used. Delete it and teach "
           "the file again, or restore a backup.")


class Ledger:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.folder = self.root / "Ledger"
        name = hashlib.sha256(str(self.root.resolve()).lower().encode()).hexdigest()[:16]
        self._trust_path = key_folder() / f"trust-{name}.dat"
        self._key = _node_key()
        self.me = self._key.public_key().public_bytes_raw().hex()
        self._seen: tuple | None = None
        self._hashes: dict[Path, tuple] = {}
        self._reset()

    # ---- Reading ----

    @property
    def is_new(self) -> bool:
        return not self._trust_path.exists() and not any(self.folder.rglob("*.jsonl"))

    def problem(self) -> str | None:
        """Why the whole history cannot be trusted, or None."""
        self._refresh()
        return self._problem

    def bundle_problem(self, bundle_id: str, entry: dict, path: Path) -> str | None:
        """Compare a bundle in the catalog, and its file, with the signed history."""
        if self.problem():
            return BROKEN
        signed = self._state.get(bundle_id)
        if signed is None or signed["deleted"] or signed["space"] != entry["spaceId"] \
                or signed["version"] != entry["version"] \
                or (entry["active"] and not signed["active"]):
            return CHANGED
        return None if self.file_is_signed(bundle_id, entry["version"], path) else CHANGED

    def file_is_signed(self, bundle_id: str, version: int, path: Path) -> bool:
        self._refresh()
        try:
            return self._files.get((bundle_id, version)) == self._hash(path)
        except OSError:
            return False

    def entries(self, limit: int = 100) -> list[dict]:
        """Newest first."""
        self._refresh()
        return [{**entry, "key": key} for (_, key), entry in
                sorted(self._all, key=lambda item: item[0], reverse=True)[:limit]]

    # ---- Writing. The knowledge store holds its lock during these. ----

    def record(self, action: str, actor: str, bundle_id: str, entry: dict, path: Path | None,
               deleted: bool = False, version: int | None = None) -> None:
        if self.problem():
            raise BundleError(BROKEN)
        self._append(entry["spaceId"], {
            "action": action, "actor": actor, "bundleId": bundle_id, "space": entry["spaceId"],
            "title": entry["title"], "version": version or entry["version"],
            "sha256": self._hash(path) if path else None,
            "active": entry["active"] and not deleted, "deleted": deleted})

    def adopt(self, catalog: dict, path_of) -> None:
        """Begin the history with the knowledge that is already here."""
        self._save_trust([self.me], {})
        self._seen = None
        for bundle_id, entry in catalog.items():
            if entry["deleting"]:
                continue
            for version in (entry["previousVersion"], entry["version"]):
                if version and path_of(bundle_id, version).exists():
                    self.record("history started", "system", bundle_id, entry,
                                path_of(bundle_id, version), version=version)

    def trust_restored(self) -> None:
        """After restoring a backup, whose encryption already proved where it came from."""
        self._trust_path.unlink(missing_ok=True)
        self._seen = None
        if not any(self.folder.rglob("*.jsonl")):
            return  # an old backup without a history: it begins at the next start
        chains, problem = self._read(None)
        if problem:
            raise BundleError(BROKEN)
        self._save_trust(sorted({self.me, *(key for _, key in chains)}),
                         {f"{space}/{key}": [len(lines), _link(lines[-1])]
                          for (space, key), lines in chains.items()})

    def reject(self) -> None:
        """Put a broken history aside. The administrator then checks the knowledge again."""
        if self.folder.exists():
            target = self.root / "Working" / "rejected_history"
            target.mkdir(parents=True, exist_ok=True)
            shutil.move(self.folder, target / datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
        self._trust_path.unlink(missing_ok=True)
        self._seen = None

    # ---- Sealing other files, such as the saved search index ----

    def seal(self, text: str) -> str:
        return self._key.sign(SEAL + text.encode()).hex()

    def seal_is_mine(self, text: str, seal: str) -> bool:
        return _valid(self.me, seal, SEAL + text.encode())

    # ---- Internal ----

    def _reset(self) -> None:
        self._problem: str | None = None
        self._state: dict[str, dict] = {}
        self._files: dict[tuple[str, int], str] = {}
        self._all: list[tuple[tuple[int, str], dict]] = []
        self._chains: dict[tuple[str, str], list[bytes]] = {}

    def _refresh(self) -> None:
        """Read the files again when this or another program has changed them."""
        files = sorted(self.folder.rglob("*.jsonl")) if self.folder.exists() else []
        seen = tuple((str(path), path.stat().st_size, path.stat().st_mtime_ns)
                     for path in [*files, self._trust_path] if path.exists())
        if seen == self._seen:
            return
        self._reset()
        if files or self._trust_path.exists():
            trust = self._load_trust()
            if trust is None:
                self._problem = "This PC does not know this history."
            else:
                self._chains, self._problem = self._read(trust)
        for (_, key), lines in self._chains.items():
            self._all += [((entry["counter"], key), entry)
                          for entry in (json.loads(line)["entry"] for line in lines)]
        for _, entry in sorted(self._all, key=lambda item: item[0]):
            self._state[entry["bundleId"]] = entry
            if entry["sha256"]:
                self._files[entry["bundleId"], entry["version"]] = entry["sha256"]
        self._seen = seen

    def _read(self, trust: dict | None) -> tuple[dict, str | None]:
        chains = {}
        for path in sorted(self.folder.rglob("*.jsonl")) if self.folder.exists() else []:
            space, key = path.parent.name, path.stem
            # After the last line end there can only be a write stopped by a power failure.
            lines = path.read_bytes().split(b"\n")[:-1]
            if not lines:
                continue
            if trust is not None and key not in trust["signers"]:
                return {}, "The history has entries from an unknown PC."
            link = START
            for number, line in enumerate(lines, 1):
                if not _line_is_valid(line, space, key, number, link):
                    return {}, f"Entry {number} in the space {space} was changed."
                link = _link(line)
            chains[space, key] = lines
        for name, (count, link) in (trust or {"heads": {}})["heads"].items():
            lines = chains.get(tuple(name.split("/")), [])
            if len(lines) < count or _link(lines[count - 1]) != link:
                return {}, "The newest history entries are missing."
        return chains, None

    def _append(self, space: str, change: dict) -> None:
        if not SPACE_ID.fullmatch(space):
            raise BundleError("Invalid knowledge space.")
        lines = self._chains.get((space, self.me), [])
        counter = 1 + max((place[0] for place, entry in self._all if entry["space"] == space),
                          default=0)
        entry = {**change, "number": len(lines) + 1, "counter": counter,
                 "timeUtc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "previous": _link(lines[-1]) if lines else START}
        line = _text({"entry": entry, "signature": self._key.sign(LINE + _text(entry)).hex()})
        path = self.folder / space / f"{self.me}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "ab") as output:
            output.truncate(sum(len(old) + 1 for old in lines))
            output.write(line + b"\n")
            output.flush()
            os.fsync(output.fileno())
        trust = self._load_trust() or {"signers": [self.me], "heads": {}}
        self._save_trust(trust["signers"], {
            **trust["heads"], f"{space}/{self.me}": [len(lines) + 1, _link(line)]})
        self._seen = None

    def _load_trust(self) -> dict | None:
        try:
            return json.loads(unprotect(self._trust_path.read_bytes()))
        except (OSError, ValueError, ProtectionError):
            return None

    def _save_trust(self, signers: list[str], heads: dict) -> None:
        _write(self._trust_path, protect(_text({"signers": signers, "heads": heads})))

    def _hash(self, path: Path) -> str:
        """Bundle files never change, so the result is kept while size and times are the same."""
        status = path.stat()
        mark = (status.st_size, status.st_mtime_ns, status.st_ctime_ns)
        known = self._hashes.get(path)
        if known is None or known[0] != mark:
            with open(path, "rb") as source:
                known = (mark, hashlib.file_digest(source, "sha256").hexdigest())
            self._hashes[path] = known
        return known[1]


def _node_key() -> Ed25519PrivateKey:
    path = key_folder() / "node_key.dat"
    try:
        if not path.exists():
            _write(path, protect(Ed25519PrivateKey.generate().private_bytes_raw()), new=True)
        return Ed25519PrivateKey.from_private_bytes(unprotect(path.read_bytes()))
    except (ProtectionError, ValueError) as error:
        raise BundleError("Windows could not open this PC's signing key. Use the Windows "
                          "account that set up VThink.SI.") from error


def _line_is_valid(line: bytes, space: str, key: str, number: int, link: str) -> bool:
    try:
        saved = json.loads(line)
        entry = saved["entry"]
        return _text(saved) == line and entry["number"] == number and entry["space"] == space \
            and entry["previous"] == link and isinstance(entry["counter"], int) \
            and _valid(key, saved["signature"], LINE + _text(entry))
    except (ValueError, KeyError, TypeError):
        return False


def _valid(key: str, signature: str, data: bytes) -> bool:
    try:
        if not KEY.fullmatch(key):
            return False
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(bytes.fromhex(signature),
                                                                      data)
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


def _link(line: bytes) -> str:
    return hashlib.sha256(line).hexdigest()


def _text(value) -> bytes:
    """One fixed way to write a value, so every PC signs and checks the same bytes."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def _write(path: Path, data: bytes, new: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with open(temporary, "wb") as output:
        output.write(data)
        output.flush()
        os.fsync(output.fileno())
    if new:
        try:
            os.rename(temporary, path)  # on Windows this never replaces an existing key
        except FileExistsError:
            temporary.unlink()
    else:
        os.replace(temporary, path)

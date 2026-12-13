"""A signed, linked history of every change to approved knowledge.

Ledger/<space>/<key>.jsonl   one chain for each PC that makes changes in a space

Each line is signed and holds the fingerprint of the line before it. Outside the data folder,
protected by Windows, this PC also remembers which keys it trusts and the newest line of
every chain. So a changed, removed, reordered or cut-off line is noticed.

For each bundle the entry with the highest counter is the true one. All PCs of a space reach
the same result from the same lines.

Each space has one owner. Only the owner's lines say who is a member and who may publish.
"seen" in such a line is the number of lines of that member the owner already had. A publisher's
lines count from there until the owner takes the permission away, so nobody can add lines
later and give them an old date.
"""
import hashlib
import json
import os
import re
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from ..bundles.format import BUNDLE_ID, SPACE_ID, BundleError
from ..windows import ProtectionError, key_folder, protect, read, replace, unprotect

LINE, SEAL = b"vthink history 1\0", b"vthink seal 1\0"
START = "0" * 64
BACKUP_NOTE = "trust.json"  # exists only inside a backup
KEY = re.compile(r"[0-9a-f]{64}")
ROLES = ("publisher", "reader", "removed")
BY_OWNER = ("member", "model")  # actions that only the owner may sign
LARGEST = 2 ** 53  # larger numbers are not exact in every language
JUMP = 1_000_000  # each change counts one up, so a much larger step is an attack
MOST_LINES = 100_000  # of one publisher in one space
BROKEN = ("The signed history of your knowledge does not match, so no knowledge is used. Restore "
          "a backup, or run: python -m AIEngine.ledger accept")
CHANGED = ("This bundle was changed outside VThink.SI, so it is not used. Delete it and teach "
           "the file again, or restore a backup.")
WAITING = "A newer version exists on another PC. It is used as soon as it has arrived."
SPLIT = ("One PC of this space has two different histories. This can happen after restoring a "
         "backup. Its new changes are not used.")


class Ledger:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.folder = self.root / "Ledger"
        self._trust_path = key_folder() / self.trust_name(self.root)
        self._key = _node_key()
        self.me = self._key.public_key().public_bytes_raw().hex()
        self._lock = threading.RLock()
        self._seen: tuple | None = None
        self._hashes: dict[Path, tuple] = {}
        self._checked: dict[tuple[str, str], list[bytes]] = {}

    @staticmethod
    def trust_name(root: Path) -> str:
        name = hashlib.sha256(str(Path(root).resolve()).lower().encode()).hexdigest()[:16]
        return f"trust-{name}.dat"

    # ---- Reading ----

    @property
    def is_new(self) -> bool:
        return not self._trust_path.exists() and not any(self.folder.rglob("*.jsonl"))

    def problem(self) -> str | None:
        """Why the whole history cannot be trusted, or None."""
        return self._refresh().problem

    def bundle_problem(self, bundle_id: str, entry: dict, path: Path) -> str | None:
        """Compare a bundle in the catalog, and its file, with the signed history."""
        view = self._refresh()
        if view.problem:
            return BROKEN
        signed = view.state.get((entry["spaceId"], bundle_id))
        if signed and not signed["deleted"] and signed["version"] != entry["version"] \
                and entry["spaceId"] in view.shared:
            return WAITING
        if signed is None or signed["deleted"] or signed["version"] != entry["version"] \
                or (entry["active"] and not signed["active"]):
            return CHANGED
        return None if self.file_is_signed(entry["spaceId"], bundle_id, entry["version"],
                                           path) else CHANGED

    def file_is_signed(self, space: str, bundle_id: str, version: int, path: Path) -> bool:
        files = self._refresh().files
        try:
            return files.get((space, bundle_id, version)) == self._hash(path)
        except OSError:
            return False

    def entries(self, limit: int = 100) -> list[dict]:
        """Newest first."""
        return [{**entry, "key": key} for (_, key), entry in
                sorted(self._refresh().entries, key=lambda item: item[0], reverse=True)[:limit]]

    def current(self, space: str) -> list[dict]:
        """The newest signed entry of every bundle in a space, with the key that signed it."""
        newest = {}
        for (counter, key), entry in self._refresh().entries:
            if entry["space"] == space and entry["action"] not in BY_OWNER:
                known = newest.get(entry["bundleId"])
                if known is None or (counter, key) > known[0]:
                    newest[entry["bundleId"]] = (counter, key), entry
        return [{**entry, "key": key} for (_, key), entry in newest.values()]

    def signed_files(self) -> dict[tuple[str, str, int], str]:
        """{(space, bundle, version): fingerprint of the file}"""
        return self._refresh().files

    # ---- Members ----

    def owner(self, space: str) -> str:
        """The key of the PC that owns a space. Spaces made here belong to this PC."""
        return self._refresh().trust["owners"].get(space, self.me)

    def members(self, space: str) -> dict[str, dict]:
        """Everyone the owner has invited: {key: {name, role}}."""
        return {key: dict(member)
                for key, member in self._refresh().members.get(space, {}).items()}

    def role(self, space: str, key: str) -> str | None:
        """What a PC may do in a space now. None for strangers and removed members."""
        view = self._refresh()
        if key in view.owners_of(space):
            return "owner"
        role = view.members.get(space, {}).get(key, {}).get("role")
        return None if role == "removed" else role

    def shared_spaces(self) -> list[str]:
        """Spaces with more than one PC, also those that this PC was removed from."""
        return sorted(self._refresh().shared)

    def require_publisher(self, space: str) -> None:
        if self.role(space, self.me) not in ("owner", "publisher"):
            raise BundleError("This is a shared space. Only its owner, and members who may "
                              "publish, can change it.")
        if space in self._refresh().trust["behind"]:
            raise BundleError("This PC was restored from a backup and may be behind. Turn on "
                              "sharing, and wait until it has met another PC of this space.")

    def set_member(self, space: str, key: str, name: str, role: str, actor: str) -> None:
        view = self._require_owner(space)
        if key in view.trust["signers"] or not KEY.fullmatch(key) or role not in ROLES:
            raise BundleError("This member cannot be added.")
        self._append(space, {"action": "member", "actor": actor, "space": space, "member": key,
                             "name": name, "role": role,
                             "seen": len(view.chains.get((space, key), []))})

    def models(self, space: str) -> dict[str, dict]:
        """Models the owner shares in a space now: {fingerprint: entry}."""
        newest = {}
        for place, entry in sorted(self._refresh().entries, key=lambda item: item[0]):
            if entry["space"] == space and entry["action"] == "model":
                newest[entry["sha256"]] = {**entry, "key": place[1]}
        return {sha256: entry for sha256, entry in newest.items() if entry["shared"]}

    def share_model(self, space: str, model: str, sha256: str, shared: bool, actor: str) -> None:
        self._require_owner(space)
        self._append(space, {"action": "model", "actor": actor, "space": space, "model": model,
                             "sha256": sha256, "shared": shared})

    def _require_owner(self, space: str) -> "_View":
        view = self._refresh()
        if view.problem:
            raise BundleError(BROKEN)
        if self.owner(space) != self.me:
            raise BundleError("Only the owner of this space can do this.")
        if not self.lines(space):
            raise BundleError(f"There is no knowledge space named {space}.")
        self.require_publisher(space)  # also refuses while a restored history is behind
        return view

    def lines(self, space: str) -> dict[str, list[str]]:
        """All chains of one space, to give to a new member: {key: lines}."""
        return {key: [line.decode() for line in lines]
                for (name, key), lines in self._refresh().chains.items() if name == space}

    def heads(self, space: str) -> dict[str, list]:
        """The length and newest link of each chain, to compare with another PC."""
        return {key: [len(lines), _link(lines[-1])]
                for (name, key), lines in self._refresh().chains.items() if name == space}

    def wanted(self, space: str, key: str) -> int:
        """How many lines of a PC can count. Others are not taken, or they could fill the disk."""
        return self._refresh().known.get(space, {}).get(key, 0)

    def proves_split(self, space: str, key: str, number: int, line: str) -> bool:
        """Is this a correctly signed line that cannot belong to the chain we have?"""
        old, data = self._refresh().chains.get((space, key), []), line.encode("utf-8", "replace")
        link = _previous(data)
        return 1 <= number <= len(old) + 1 and isinstance(link, str) \
            and _line_is_valid(data, space, key, number, link) \
            and (link != _link(old[-1]) if number > len(old) > 0 else data != old[number - 1])

    def take(self, space: str, key: str, new: list[str]) -> None:
        """Add lines that another PC has and this one does not. They follow our newest line."""
        view = self._refresh()
        if view.problem:
            raise BundleError(BROKEN)
        if not SPACE_ID.fullmatch(space) or key not in view.known.get(space, ()):
            raise BundleError("The other PC sent history from an unknown PC.")
        old = view.chains.get((space, key), [])
        added = [line.encode("utf-8", "replace")
                 for line in new[:max(0, self.wanted(space, key) - len(old))]]
        if added and old and self.proves_split(space, key, len(old) + 1, new[0]):
            raise BundleError(SPLIT)
        if not added or _first_wrong(old + added, space, key, old) or _jumps(
                added, [place[0] for place, entry in view.entries if entry["space"] == space],
                in_order=True):
            raise BundleError("The other PC sent history that is not correct.")
        self._extend(space, key, old, added)

    def caught_up(self, space: str) -> None:
        """This PC met another one, so a restored history is no longer behind."""
        with self._lock:
            trust = self._refresh().trust
            if space in trust["behind"]:
                self._save_trust({**trust, "behind": [s for s in trust["behind"] if s != space]})

    def may_join(self, space: str, owner: str) -> bool:
        """Two different spaces with one name must never be mixed."""
        known = self._refresh().trust["owners"].get(space)
        return known == owner and self.role(space, self.me) is None \
            or known in (None, owner) and not self.lines(space)

    def leave(self, space: str) -> None:
        """Forget a space of another PC. Its bundles were removed before this."""
        trust = self._refresh().trust
        if space not in trust["owners"]:
            raise BundleError("This space belongs to this PC.")
        # In this order the history stays correct, even if the PC stops in between.
        trust = {**trust, "behind": [name for name in trust["behind"] if name != space],
                 "heads": {name: head for name, head in trust["heads"].items()
                           if not name.startswith(space + "/")}}
        self._save_trust(trust)
        for path in (self.folder / space).glob("*.jsonl"):
            path.unlink()
        self._save_trust({**trust, "owners": {name: owner for name, owner
                                              in trust["owners"].items() if name != space}})

    def join(self, space: str, owner: str, shared: dict[str, list[str]]) -> None:
        """Take in a space that belongs to another PC, after checking all of its history."""
        trust = self._refresh().trust
        if self.problem():
            raise BundleError(BROKEN)
        if not self.may_join(space, owner):
            raise BundleError(f"You already have a space named {space}.")
        wrong = BundleError("The history of the shared space is not correct.")
        if not SPACE_ID.fullmatch(space) or owner in trust["signers"] or self.me in shared:
            raise wrong
        chains = {}
        for key, lines in shared.items():
            chains[space, key] = [line.encode("utf-8", "replace") for line in lines]
            if not KEY.fullmatch(key) or not lines or _first_wrong(chains[space, key], space, key):
                raise wrong
        for key, text in self.lines(space).items():  # a member comes back on a new PC
            old = [line.encode() for line in text]
            new = chains.setdefault((space, key), old)
            if new[:len(old)] != old[:len(new)]:
                raise BundleError(SPLIT)
            chains[space, key] = max(new, old, key=len)
        found = _Space(space, chains, [owner])
        if _jumps([line for lines in chains.values() for line in lines]):
            raise wrong
        if found.unknown or found.members.get(self.me, {}).get("role") not in ROLES[:2]:
            raise wrong
        # The owner is remembered first. If the PC stops here, joining can simply be repeated.
        trust = {**trust, "owners": {**trust["owners"], space: owner},
                 "behind": [name for name in trust["behind"] if name != space]}
        self._save_trust(trust)
        for (_, key), lines in chains.items():
            _write(self.folder / space / f"{key}.jsonl", b"".join(line + b"\n" for line in lines))
        self._save_trust({**trust, "heads": {**trust["heads"], **_heads(chains)}})

    # ---- Writing. The knowledge store holds its lock during these. ----

    def record(self, action: str, actor: str, bundle_id: str, entry: dict, path: Path | None,
               deleted: bool = False, version: int | None = None) -> None:
        if self.problem():
            raise BundleError(BROKEN)
        self.require_publisher(entry["spaceId"])
        self._append(entry["spaceId"], {
            "action": action, "actor": actor, "bundleId": bundle_id, "space": entry["spaceId"],
            "title": entry["title"], "version": version or entry["version"],
            "sha256": self._hash(path) if path else None,
            "active": entry["active"] and not deleted, "deleted": deleted})

    def adopt(self, catalog: dict, path_of) -> None:
        """Begin the history with the knowledge that is already here."""
        self._save_trust(self._new_trust())
        for bundle_id, entry in catalog.items():
            if entry["deleting"]:
                continue
            for version in (entry["previousVersion"], entry["version"]):
                if version and path_of(bundle_id, version).exists():
                    self.record("history started", "system", bundle_id, entry,
                                path_of(bundle_id, version), version=version)

    def for_backup(self) -> bytes:
        """What a restored PC must know to trust this history."""
        view = self._refresh()
        if view.problem:
            raise BundleError(BROKEN)
        return _text({name: view.trust[name] for name in ("signers", "owners")})

    def trust_restored(self) -> None:
        """After restoring a backup, whose encryption already proved where it came from."""
        note = self.folder / BACKUP_NOTE
        saved = json.loads(note.read_bytes()) if note.exists() else None
        note.unlink(missing_ok=True)
        self._trust_path.unlink(missing_ok=True)
        self._seen = None
        if not any(self.folder.rglob("*.jsonl")):
            return  # an old backup without a history: it begins at the next start
        chains, problem = self._read(None)
        if problem:
            raise BundleError(BROKEN)
        saved = saved or {"signers": [key for _, key in chains], "owners": {}}
        trust = {"signers": sorted({self.me, *saved["signers"]}), "owners": saved["owners"],
                 "heads": _heads(chains)}
        # Changes made after the backup may exist on other PCs. Writing on top of an old history
        # would split it, so these spaces wait until this PC has met another one.
        trust["behind"] = sorted(_View(self.me, trust, chains, None).shared)
        self._save_trust(trust)

    def reject(self) -> None:
        """Put a broken history aside. The administrator then checks the knowledge again."""
        if self.folder.exists():
            target = self.root / "Working" / "rejected_history"
            target.mkdir(parents=True, exist_ok=True)
            shutil.move(self.folder, target / datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
        self._trust_path.unlink(missing_ok=True)
        self._seen = None
        self._checked = {}

    # ---- Sealing other files, such as the saved search index ----

    @property
    def secret_key(self) -> Ed25519PrivateKey:
        """Only for proving to other PCs who this one is. Never save or send it."""
        return self._key

    def seal(self, text: str, purpose: bytes = SEAL) -> str:
        return self._key.sign(purpose + text.encode()).hex()

    def seal_is_mine(self, text: str, seal: str) -> bool:
        return is_sealed(self.me, text, seal, SEAL)

    # ---- Internal ----

    def _new_trust(self) -> dict:
        return {"signers": [self.me], "owners": {}, "heads": {}, "behind": []}

    def _refresh(self) -> "_View":
        """The history as it is now, read again when this or another program has changed it.
        A view never changes, so other requests can go on using the one they have."""
        with self._lock:
            files = sorted(self.folder.rglob("*.jsonl")) if self.folder.exists() else []
            seen = tuple((str(path), path.stat().st_size, path.stat().st_mtime_ns)
                         for path in [*files, self._trust_path] if path.exists())
            if seen != self._seen:
                trust, chains, problem = self._new_trust(), {}, None
                if files or self._trust_path.exists():
                    trust = self._load_trust()
                    if trust is None:
                        trust, problem = self._new_trust(), "This PC does not know this history."
                    else:
                        chains, problem = self._read(trust)
                self._view, self._seen = _View(self.me, trust, chains, problem), seen
            return self._view

    def _read(self, trust: dict | None) -> tuple[dict, str | None]:
        chains = {}
        for path in sorted(self.folder.rglob("*.jsonl")) if self.folder.exists() else []:
            space, key = path.parent.name, path.stem
            # After the last line end there can only be a write stopped by a power failure.
            lines = read(path).split(b"\n")[:-1]
            if not lines:
                continue
            if number := _first_wrong(lines, space, key, self._checked.get((space, key), [])):
                return {}, f"Entry {number} in the space {space} was changed."
            self._checked[space, key] = lines
            chains[space, key] = lines
        for name, (count, link) in (trust or {"heads": {}})["heads"].items():
            lines = chains.get(tuple(name.split("/")), [])
            if len(lines) < count or _link(lines[count - 1]) != link:
                return {}, "The newest history entries are missing."
        return chains, None

    def _append(self, space: str, change: dict) -> None:
        if not SPACE_ID.fullmatch(space):
            raise BundleError("Invalid knowledge space.")
        view = self._refresh()
        lines = view.chains.get((space, self.me), [])
        counter = 1 + max((place[0] for place, entry in view.entries if entry["space"] == space),
                          default=0)
        entry = {**change, "number": len(lines) + 1, "counter": counter,
                 "timeUtc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "previous": _link(lines[-1]) if lines else START}
        if len(lines) >= MOST_LINES and self.owner(space) != self.me:
            raise BundleError("This PC has made too many changes in this space.")
        try:
            line = _text({"entry": entry, "signature": self._key.sign(LINE + _text(entry)).hex()})
        except UnicodeEncodeError as error:
            raise BundleError("This change cannot be signed. Check its title.") from error
        # One wrong line would make the whole history useless, so our own are checked as well.
        if not _line_is_valid(line, space, self.me, entry["number"], entry["previous"]):
            raise BundleError("This change cannot be signed. Check its title.")
        self._extend(space, self.me, lines, [line])

    def _extend(self, space: str, key: str, old: list[bytes], new: list[bytes]) -> None:
        with self._lock:
            path = self.folder / space / f"{key}.jsonl"
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "ab") as output:
                output.truncate(sum(len(line) + 1 for line in old))
                output.write(b"".join(line + b"\n" for line in new))
                output.flush()
                os.fsync(output.fileno())
            trust = self._load_trust() or self._new_trust()
            trust["heads"][f"{space}/{key}"] = [len(old) + len(new), _link(new[-1])]
            self._save_trust(trust)

    def _load_trust(self) -> dict | None:
        try:
            return {**self._new_trust(), **json.loads(unprotect(read(self._trust_path)))}
        except (OSError, ValueError, ProtectionError):
            return None

    def _save_trust(self, trust: dict) -> None:
        with self._lock:
            _write(self._trust_path, protect(_text(trust)))
            self._seen = None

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


class _View:
    """Everything that follows from the history, worked out once and then never changed."""
    def __init__(self, me: str, trust: dict, chains: dict, problem: str | None):
        self.trust, self.chains, self.problem = trust, chains, problem
        self.members: dict[str, dict] = {}
        self.known: dict[str, dict[str, int]] = {}  # how many lines of each PC can count
        self.entries: list[tuple[tuple[int, str], dict]] = []
        self.state: dict[tuple[str, str], dict] = {}
        self.files: dict[tuple[str, str, int], str] = {}
        for space in {name for name, _ in chains}:
            found = _Space(space, chains, self.owners_of(space))
            if found.unknown - {me}:
                self.problem, self.entries = "The history has entries from an unknown PC.", []
                break
            self.members[space], self.known[space] = found.members, found.known
            self.entries += found.entries
        self.shared = {*trust["owners"], *(
            space for space, members in self.members.items()
            if any(member["role"] != "removed" for member in members.values()))}
        for _, entry in sorted(self.entries, key=lambda item: item[0]):
            if entry["action"] in BY_OWNER:
                continue
            self.state[entry["space"], entry["bundleId"]] = entry
            if entry["sha256"]:
                self.files[entry["space"], entry["bundleId"], entry["version"]] = entry["sha256"]

    def owners_of(self, space: str) -> list[str]:
        owner = self.trust["owners"].get(space)
        return [owner] if owner else self.trust["signers"]


class _Space:
    """Who may do what in one space, worked out from the owner's lines only."""
    def __init__(self, space: str, chains: dict, owners: list[str]):
        lines = {key: [json.loads(line)["entry"] for line in chain]
                 for (name, key), chain in chains.items() if name == space}
        placed = [((entry["counter"], key), entry) for key in lines for entry in lines[key]]
        self.members: dict[str, dict] = {}
        allowed: dict[str, list] = {key: [(1, LARGEST)] for key in owners}
        for _, entry in sorted(((place, entry) for place, entry in placed if place[1] in owners
                                and entry["action"] == "member"), key=lambda item: item[0]):
            key = entry["member"]
            if key in owners:
                continue
            self.members[key] = {"name": entry["name"], "role": entry["role"]}
            periods = allowed.setdefault(key, [])
            if periods and periods[-1][1] == LARGEST:
                periods[-1] = (periods[-1][0], entry["seen"])
            if entry["role"] == "publisher":
                periods.append((entry["seen"] + 1, LARGEST))
        self.known = {key: LARGEST if key in owners else
                      min(MOST_LINES, periods[-1][1] if periods else 0)
                      for key, periods in allowed.items()}
        self.unknown = set(lines) - set(self.known)
        self.entries = [
            (place, entry) for place, entry in placed
            if any(first <= entry["number"] <= last for first, last in allowed.get(place[1], []))
            and (entry["action"] not in BY_OWNER or place[1] in owners)]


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
        return _text(saved) == line and set(saved) == {"entry", "signature"} \
            and entry["number"] == number and entry["space"] == space \
            and entry["previous"] == link and _has_right_fields(entry) \
            and _valid(key, saved["signature"], LINE + _text(entry))
    except (ValueError, KeyError, TypeError, RecursionError):
        return False


def _has_right_fields(entry: dict) -> bool:
    """Lines can come from other PCs, so nothing about them is taken for granted."""
    def number(name: str, least: int) -> bool:
        return type(entry[name]) is int and least <= entry[name] < LARGEST

    common = {"action", "actor", "space", "number", "counter", "timeUtc", "previous"}
    texts = ["action", "actor", "timeUtc"]
    if entry["action"] == "model":
        own = {"model", "sha256", "shared"}
        right = KEY.fullmatch(entry["sha256"]) and type(entry["shared"]) is bool
        texts.append("model")
    elif entry["action"] == "member":
        own = {"member", "name", "role", "seen"}
        right = KEY.fullmatch(entry["member"]) and entry["role"] in ROLES and number("seen", 0)
        texts.append("name")
    else:
        own = {"bundleId", "title", "version", "sha256", "active", "deleted"}
        right = BUNDLE_ID.fullmatch(entry["bundleId"]) and number("version", 1) \
            and (entry["sha256"] is None or KEY.fullmatch(entry["sha256"])) \
            and type(entry["active"]) is bool and type(entry["deleted"]) is bool
        texts.append("title")
    return bool(right) and set(entry) == common | own and number("number", 1) \
        and number("counter", 1) \
        and all(type(entry[name]) is str and len(entry[name]) <= 1000 for name in texts)


def _previous(line: bytes) -> str | None:
    try:
        return json.loads(line)["entry"]["previous"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return None


def _jumps(lines: list[bytes], known: list[int] = (), in_order: bool = False) -> bool:
    """Does a counter run far ahead? Nobody could sign a newer change after the largest one."""
    highest, found = max(known, default=0), [json.loads(line)["entry"]["counter"] for line in lines]
    for counter in found if in_order else sorted(found):
        if counter > highest + JUMP:
            return True
        highest = max(highest, counter)
    return False


def _first_wrong(lines: list[bytes], space: str, key: str,
                 checked: list[bytes] | tuple = ()) -> int | None:
    """Lines that were already checked are only compared, because checking signatures is slow."""
    done = len(checked) if checked and lines[:len(checked)] == list(checked) else 0
    link = _link(lines[done - 1]) if done else START
    for number, line in enumerate(lines[done:], done + 1):
        if not _line_is_valid(line, space, key, number, link):
            return number
        link = _link(line)
    return None


def _heads(chains: dict) -> dict:
    return {f"{space}/{key}": [len(lines), _link(lines[-1])]
            for (space, key), lines in chains.items()}


def is_sealed(key: str, text: str, seal: str, purpose: bytes) -> bool:
    return _valid(key, seal, purpose + text.encode())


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
        replace(temporary, path)

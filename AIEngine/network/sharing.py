"""Keep shared spaces the same on all PCs of their members, as long as sharing is on.

Every PC calls out its signed address on the Wi-Fi. Every half minute it asks the members it can
reach what they have, and takes what it does not have. It never sends anything unasked.
Each line and file is checked here, so it does not matter which member it came from.
"""
import hashlib
import json
import socket
import threading
import time
from datetime import datetime, timezone

import uvicorn

from ..bundles import BundleError, KnowledgeStore
from ..errors import ModelError
from ..ledger.history import KEY, SPLIT, is_sealed
from ..windows import on_public_network, read, replace
from .invitations import Invitations, Joining
from .secure import Peer, PeerError, server_context
from .server import NOT_A_MEMBER, create_app, fair_protocol, is_near

PORT, CALL_PORT = 8602, 8603
EVERY = 30           # seconds between two rounds
JOIN_SECONDS = 600   # how long a new member waits for the owner
LOOK_SECONDS = 60    # how long to look for the owner of a code
MOST_PEERS = 200
LINES_IN_A_ROUND = 5000  # of one PC, so that the others have a turn too
CALLOUT = b"vthink here 1\0"
OFF = "Turn on sharing first."
PUBLIC = ("Windows treats this network as Public, so sharing stays off. At home or in your own office, "
          "open Windows Settings > Network & internet > Properties and choose Private network. Never "
          "do this in a cafe, hotel or station.")


class Sharing:
    def __init__(self, store: KnowledgeStore, port: int = PORT, call_port: int | None = CALL_PORT,
                 host: str = "0.0.0.0"):
        self.store, self.ledger = store, store.ledger
        self.port, self.call_port, self.host = port, call_port, host
        self.invitations = Invitations(store)
        self.settings_path = store.root / "Working" / "sharing.json"
        self.problem: str | None = None
        self._peers: dict[str, dict] = {}   # key -> host, port, seen (clock), met (time of a sync)
        self._spaces: dict[str, dict] = {}  # space -> time and problem of the last round
        self._refused: dict[str, str] = {}  # fingerprint of a model -> why it cannot be used
        self._joining: dict | None = None
        self._server: uvicorn.Server | None = None
        self._running: threading.Thread | None = None
        self._stop, self._wake = threading.Event(), threading.Event()
        self._lock = threading.RLock()
        self._round = threading.Lock()

    # ---- On and off ----

    def resume(self) -> None:
        """After a start of the program: be on if it was on before."""
        if self._settings().get("on") is True:
            try:
                self.turn_on()
            except BundleError as error:
                self.problem = str(error)

    def turn_on(self) -> None:
        with self._lock:
            if self._server:
                return
            # Opening a port there would also make Windows ask, and its "Allow" opens every port.
            if not self.host.startswith("127.") and on_public_network():
                raise BundleError(PUBLIC)
            self._stop, self.problem = threading.Event(), None
            try:
                listener = socket.create_server((self.host, self.port))
            except OSError as error:
                raise BundleError(f"Another program uses port {self.port}, so sharing cannot "
                                  "start.") from error
            app = create_app(self.store, self.invitations, self._model_file, self._met)
            server = uvicorn.Server(uvicorn.Config(
                app, http=fair_protocol(), log_level="critical", access_log=False, server_header=False,
                limit_concurrency=40, timeout_keep_alive=5, timeout_graceful_shutdown=2,
                ssl_context_factory=lambda *_: server_context(self.ledger)))
            self._running = threading.Thread(target=server.run, kwargs={"sockets": [listener]},
                                             daemon=True)
            self._running.start()
            limit = time.monotonic() + 20
            while not server.started:
                if time.monotonic() > limit:
                    server.should_exit = True
                    raise BundleError("Sharing could not start. Please try again.")
                time.sleep(0.02)
            self._server = server
            for peer in self._settings().get("peers", []):
                self._found(peer["key"], peer["host"], peer["port"], seen=0)
            threading.Thread(target=self._rounds, args=(self._stop,), daemon=True).start()
            if self.call_port:
                threading.Thread(target=self._listen, args=(self._stop,), daemon=True).start()
                threading.Thread(target=self._call_out, args=(self._stop,), daemon=True).start()
            self._save_settings(True)

    def turn_off(self, remember: bool = True) -> None:
        with self._lock:
            self._stop.set()
            self._wake.set()
            if self._server:
                self._server.should_exit = True
                self._server = None
                stopped = self._running
            else:
                stopped = None
            self._joining = None
            if remember:
                self._save_settings(False)
        if stopped:  # not while holding the lock, because open requests may need it
            stopped.join(10)

    def status(self) -> dict:
        now = time.monotonic()
        with self._lock:
            peers = {key: dict(peer) for key, peer in self._peers.items()}
            joining = self._joining and {**self._joining["talk"].details,
                                         **{name: self._joining[name]
                                            for name in ("agreed", "done", "problem")}}
            on = self._server is not None
        spaces = []
        for space in sorted({item["spaceId"] for item in self.store.list_bundles()}
                            | set(self.ledger.shared_spaces())):
            owner, members = self.ledger.owner(space), self.ledger.members(space)
            people = [{"key": key, **(members.get(key) or {"name": "Owner", "role": "owner"}),
                       "me": key == self.ledger.me,
                       "online": on and key in peers and now - peers[key]["seen"] < 3 * EVERY
                       and peers[key]["seen"] > 0}
                      for key in [owner, *(key for key in members if key != owner)]]
            spaces.append({"space": space, "role": self.ledger.role(space, self.ledger.me),
                           "members": [person for person in people if person["role"] != "removed"],
                           "models": [{"model": entry["model"], "sha256": fingerprint,
                                       "here": self._model_file(fingerprint) is not None,
                                       "problem": self._refused.get(fingerprint)}
                                      for fingerprint, entry in self.ledger.models(space).items()],
                           **{"lastTime": None, "problem": None, **self._spaces.get(space, {})}})
        return {"on": on, "problem": self.problem, "key": self.ledger.me,
                "addresses": [f"{address}:{self.port}" for address in own_addresses()] if on else [],
                "spaces": spaces, "waiting": self.invitations.waiting(), "joining": joining}

    # ---- Members of own spaces ----

    def invite(self, space: str, name: str, role: str, actor: str) -> dict:
        if not self._server:
            raise BundleError(OFF)
        return self.invitations.create(space, name, role, actor)

    def change_member(self, space: str, key: str, role: str, actor: str) -> None:
        with self.store.paused():
            member = self.ledger.members(space).get(key)
            if member is None:
                raise BundleError("This person is not a member of this space.")
            self.ledger.set_member(space, key, member["name"], role, actor)

    # ---- Models ----

    def share_model(self, space: str, version: str, actor: str) -> None:
        """Let the members of a space receive a finished model. Each decides about using it."""
        from ..neural_network import package  # PyTorch takes seconds to load
        fingerprint = package.pack(self._models(), version)
        with self.store.paused():
            if fingerprint not in self.ledger.models(space):
                self.ledger.share_model(space, version, fingerprint, True, actor)

    def stop_model(self, space: str, fingerprint: str, actor: str) -> None:
        with self.store.paused():
            entry = self.ledger.models(space).get(fingerprint)
            if entry is None:
                raise BundleError("This model is not shared.")
            self.ledger.share_model(space, entry["model"], fingerprint, False, actor)

    def _models(self):
        from ..neural_network.checkpoint import ModelStore
        return ModelStore(self.store.root)

    def _model_file(self, fingerprint: str):
        path = self.store.root / "Models" / "shared" / f"{fingerprint}.model"
        return path if path.exists() else None

    def _take_models(self, peer: Peer, space: str) -> None:
        for fingerprint, entry in self.ledger.models(space).items():
            if self._model_file(fingerprint) or fingerprint in self._refused:
                continue
            from ..neural_network import package
            if self.ledger.owner(space) == self.ledger.me:
                # Backups hold versions, not packages. So after a restore, it is made again.
                try:
                    same = package.pack(self._models(), entry["model"]) == fingerprint
                except ModelError:
                    same = False
                if not same:
                    self._refused[fingerprint] = "This model has changed. Stop sharing it."
                continue
            self.store.check_space(package.LARGEST)
            with self.store.staged_file() as staged:
                try:
                    peer.fetch("/v1/model", {"space": space, "sha256": fingerprint}, staged,
                               package.LARGEST)
                except BundleError:
                    continue  # this member does not have it yet
                try:
                    package.install(self._models(), staged, fingerprint)
                except ModelError as error:
                    if staged.exists() and _is(staged, fingerprint):
                        self._refused[fingerprint] = str(error)  # the same file would fail again
                    raise BundleError(str(error)) from error

    def leave(self, space: str) -> None:
        with self._round:  # not while a round is taking in this space
            self.store.leave_shared(space)
            self._spaces.pop(space, None)

    # ---- Joining another PC's space ----

    def join(self, code: str, address: str) -> None:
        """Look for the owner of the code, and prove that this PC knows it."""
        if not self._server:
            raise BundleError(OFF)
        talk = Joining(self.store, code)
        if address.strip():
            places = [_address(address)]
        else:
            with self._lock:
                places = [(peer["host"], peer["port"]) for peer in self._peers.values()
                          if time.monotonic() - peer["seen"] < 3 * EVERY]
        ends = time.monotonic() + LOOK_SECONDS
        problem = ("The other PC was not found. Check that both PCs use the same Wi-Fi and have "
                   "sharing turned on. You can also type its address.")
        for host, port in places:
            if time.monotonic() > ends:
                break  # somebody may be filling the Wi-Fi with false PCs
            try:
                with Peer(self.ledger, host, port, timeout=5) as peer:
                    offer = peer.ask("/v1/hello", talk.hello())
                    proof = talk.offer(offer)
                    if offer["owner"] != peer.key:  # someone passes on the owner's messages
                        raise BundleError("Another PC answered instead of the owner. Nothing was "
                                          "shared with it.")
                    peer.ask("/v1/proof", proof)
            except PeerError:
                continue
            except BundleError as error:
                problem = str(error)
                continue
            with self._lock:
                self._joining = {"talk": talk, "key": peer.key, "host": host, "port": port,
                                 "ends": time.monotonic() + JOIN_SECONDS,
                                 "agreed": False, "done": False, "problem": None}
            return
        raise BundleError(problem)

    def agree(self) -> None:
        """The person saw the same number on both screens."""
        with self._lock:
            if not self._joining:
                raise BundleError("No invitation is open.")
            self._joining["agreed"] = True
            threading.Thread(target=self._wait_for_owner, args=(self._joining, self._stop),
                             daemon=True).start()

    def cancel_join(self) -> None:
        with self._lock:
            self._joining = None

    def _wait_for_owner(self, joining: dict, stop: threading.Event) -> None:
        problem = "The owner did not accept in time. Ask for a new code."
        while time.monotonic() < joining["ends"] and self._joining is joining and not stop.is_set():
            try:
                with Peer(self.ledger, joining["host"], joining["port"], joining["key"]) as peer:
                    if joining["talk"].welcome(peer.ask("/v1/ask", joining["talk"].ask())):
                        joining["done"] = True
                        self._found(joining["key"], joining["host"], joining["port"])
                        self._save_settings(True)
                        self.sync_soon()
                        return
            except PeerError:
                pass  # the other PC may be back in a moment
            except BundleError as error:
                problem = str(error)
                break
            except Exception as error:  # otherwise the page would wait for ever
                problem = f"Joining had a problem: {type(error).__name__}"
                break
            stop.wait(2)
        joining["problem"] = problem

    # ---- Taking in what others have ----

    def sync_soon(self) -> None:
        self._wake.set()

    def sync(self) -> None:
        """One round: every shared space, with every member that can be reached."""
        with self._round:
            for space in self.ledger.shared_spaces():
                if self.ledger.role(space, self.ledger.me) is None:
                    self._spaces[space] = {**self._spaces.get(space, {}),
                                           "problem": "This PC is no longer a member."}
                    continue
                with self._lock:
                    peers = list(self._peers.items())
                problems, met, reached = [], False, set()
                # The short history of everyone comes first. So one slow file cannot hold back
                # the news that somebody was removed.
                for take in (self._take_history, self._take_files):
                    for key, peer in peers:
                        if key == self.ledger.me or self.ledger.role(space, key) is None \
                                or take == self._take_files and (
                                    key not in reached or not self._missing(space, problems)):
                            continue
                        try:
                            with Peer(self.ledger, peer["host"], peer["port"], key,
                                      own_port=self.port) as connection:
                                self._met(key, peer["host"], peer["port"])
                                reached.add(key)
                                take(connection, space)
                                met = True
                        except PeerError:
                            continue  # switched off, or not on this Wi-Fi now
                        except BundleError as error:
                            problems.append(str(error))
                            if str(error) == NOT_A_MEMBER:
                                reached.discard(key)
                        except OSError:
                            problems.append("A shared file could not be saved.")
                        except Exception as error:  # one PC must never stop the others
                            problems.append(f"Another PC caused a problem: {type(error).__name__}")
                if met:  # a member that has not yet heard that this PC belongs here
                    problems = [text for text in problems if text != NOT_A_MEMBER]
                before = self._spaces.get(space, {"lastTime": None})
                self._spaces[space] = {
                    "lastTime": _now() if met else before["lastTime"],
                    "problem": problems[0] if problems else None if met else before.get("problem")}

    def _missing(self, space: str, problems: list[str]) -> bool:
        """Use what is already here, and say whether a file must still be fetched."""
        try:
            return any(entry["sha256"] for entry in self.store.apply_shared(space)) or any(
                not self._model_file(fingerprint) and fingerprint not in self._refused
                for fingerprint in self.ledger.models(space))
        except (BundleError, OSError) as error:
            problems.append(str(error) if isinstance(error, BundleError)
                            else "A shared file could not be saved.")
            return False

    def _take_history(self, peer: Peer, space: str) -> None:
        theirs = peer.ask("/v1/heads", {"space": space}).get("heads")
        if not isinstance(theirs, dict):
            raise BundleError("The other PC sent an answer that is not correct.")
        split = False
        # The owner's lines come first, because they say whose lines may follow.
        owner = self.ledger.owner(space)
        for key in sorted(theirs, key=lambda key: key != owner):
            head = theirs[key]
            if not KEY.fullmatch(key) or not isinstance(head, list) or len(head) != 2 \
                    or type(head[0]) is not int:
                raise BundleError("The other PC sent an answer that is not correct.")
            ends = self.ledger.heads(space).get(key, [0, ""])[0] + LINES_IN_A_ROUND
            while (mine := self.ledger.heads(space).get(key, [0, ""]))[0] < min(
                    head[0], ends, self.ledger.wanted(space, key)):
                lines = peer.ask("/v1/lines", {"space": space, "key": key,
                                               "first": mine[0] + 1}).get("lines")
                if not isinstance(lines, list) or not lines \
                        or not all(isinstance(line, str) for line in lines):
                    raise BundleError("The other PC sent an answer that is not correct.")
                try:
                    with self.store.paused():
                        # Another program may have added lines since they were compared.
                        if self.ledger.heads(space).get(key, [0, ""]) == mine:
                            self.ledger.take(space, key, lines)
                except BundleError as error:
                    if str(error) != SPLIT:
                        raise
                    split = True  # the other chains can still be used
                    break
            else:
                if mine[0] == head[0] > 0 and mine[1] != head[1]:
                    # Only a signed line proves it. The member that says so could be lying.
                    lines = peer.ask("/v1/lines", {"space": space, "key": key,
                                                   "first": head[0]}).get("lines")
                    split |= isinstance(lines, list) and bool(lines) and isinstance(lines[0], str) \
                        and self.ledger.proves_split(space, key, head[0], lines[0])
        # A member that has fewer of our own lines than we do cannot know what we are missing.
        me = self.ledger.me
        if theirs.get(me, [0])[0] >= self.ledger.heads(space).get(me, [0])[0]:
            self.ledger.caught_up(space)
        if split:
            raise BundleError(SPLIT)

    def _take_files(self, peer: Peer, space: str) -> None:
        for entry in self.store.apply_shared(space):
            if not entry["sha256"]:
                continue
            self.store.check_space(self.store.limits.bundle_bytes)
            with self.store.staged_file() as staged:
                try:
                    peer.fetch("/v1/bundle", {"space": space, "sha256": entry["sha256"]}, staged,
                               self.store.limits.bundle_bytes)
                except BundleError:
                    continue  # this member does not have it yet; another one may
                self.store.receive(entry, staged)
        self._take_models(peer, space)

    def _rounds(self, stop: threading.Event) -> None:
        while not stop.is_set():
            self._wake.clear()
            try:
                self.sync()
            except Exception as error:  # sharing must go on after any single problem
                self.problem = f"Sharing had a problem: {type(error).__name__}"
            else:
                self.problem = None
            self._wake.wait(EVERY)

    # ---- Finding each other ----

    def _met(self, key: str, host: str, port: int | None) -> None:
        """A member proved its key from this address."""
        if port:
            return self._found(key, host, port)
        with self._lock:
            if key in self._peers:
                self._peers[key].update(host=host, seen=time.monotonic())

    def _found(self, key: str, host: str, port: int, seen: float | None = None) -> None:
        if not isinstance(key, str) or not KEY.fullmatch(key) or key == self.ledger.me \
                or type(port) is not int or not 1024 <= port <= 65535 or not is_near(host):
            return
        with self._lock:
            known = self._peers.get(key)
            if known is None and len(self._peers) >= MOST_PEERS:
                members = self._members()
                self._peers = {name: peer for name, peer in self._peers.items() if name in members
                               or time.monotonic() - peer["seen"] < 3 * EVERY}
                if len(self._peers) >= MOST_PEERS and key not in members:
                    return
            self._peers[key] = {**(known or {}), "host": host, "port": port,
                                "seen": time.monotonic() if seen is None else seen}
        if known is None:
            self._wake.set()

    def _members(self) -> set[str]:
        return {member for space in self.ledger.shared_spaces()
                for member in [self.ledger.owner(space), *self.ledger.members(space)]}

    def _call(self, address: str) -> bytes:
        call = {"key": self.ledger.me, "host": address, "port": self.port,
                "time": time.time_ns() // 1000}
        return json.dumps({"vthink": 1, **call,
                           "signature": self.ledger.seal(_call_text(call), CALLOUT)}).encode()

    def _heard(self, data: bytes, host: str) -> None:
        """Anyone on the Wi-Fi can send this. Without a signature, a stranger could send us to a
        wrong address and so keep us away from a member."""
        try:
            call = json.loads(data)
            if call["vthink"] != 1 or call["host"] != host or type(call["time"]) is not int \
                    or not is_sealed(call["key"], _call_text(call), call["signature"], CALLOUT):
                return
        except (ValueError, KeyError, TypeError, RecursionError):
            return
        with self._lock:
            if call["time"] <= self._peers.get(call["key"], {}).get("called", 0):
                return  # an old one, sent again by somebody else
            self._found(call["key"], host, call["port"])
            if call["key"] in self._peers:
                self._peers[call["key"]]["called"] = call["time"]

    def _call_out(self, stop: threading.Event) -> None:
        while not stop.is_set():
            for address in own_addresses():
                try:
                    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as caller:
                        caller.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                        caller.bind((address, 0))
                        caller.sendto(self._call(address), ("255.255.255.255", self.call_port))
                except OSError:
                    continue  # this network connection is not usable now
            stop.wait(EVERY)

    def _listen(self, stop: threading.Event) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
            try:
                listener.bind((self.host, self.call_port))
            except OSError:
                return  # PCs can still be reached by typing an address
            listener.settimeout(1)
            while not stop.is_set():
                try:
                    data, (host, _) = listener.recvfrom(1000)
                except OSError:
                    continue
                self._heard(data, host)

    # ---- Settings ----

    def _settings(self) -> dict:
        try:
            saved = json.loads(read(self.settings_path))
            return saved if isinstance(saved, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_settings(self, on: bool) -> None:
        """Members are remembered, because some routers do not pass on the calls."""
        with self._lock:
            members = self._members()
            peers = [{"key": key, "host": peer["host"], "port": peer["port"]}
                     for key, peer in self._peers.items() if key in members]
            temporary = self.settings_path.with_suffix(".tmp")
            temporary.write_text(json.dumps({"on": on, "peers": peers}), "utf-8")
            replace(temporary, self.settings_path)


def _is(path, fingerprint: str) -> bool:
    with open(path, "rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest() == fingerprint


def own_addresses() -> list[str]:
    """This PC's addresses in home or office networks."""
    try:
        found = socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        return []
    return [address for address in found if is_near(address) and not address.startswith("127.")]


def _call_text(call: dict) -> str:
    return f"{call['key']} {call['host']} {call['port']} {call['time']}"


def _address(text: str) -> tuple[str, int]:
    host, _, port = text.strip().partition(":")
    if not is_near(host) or port and not (
            port.isascii() and port.isdigit() and len(port) < 6 and 1024 <= int(port) <= 65535):
        raise BundleError("Type the address as the other PC shows it, for example "
                          f"192.168.1.20:{PORT}")
    return host, int(port or PORT)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

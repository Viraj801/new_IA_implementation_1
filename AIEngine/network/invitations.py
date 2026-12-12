"""Invite one person to a shared space. Both PCs prove who they are before anything is shared.

  new member                                     owner
     |                                             | makes a code, and tells it to the person
     |-- hello: a promise of my key -------------->|
     |<- offer: owner's key, space, proof of code -|
     |-- proof: my key, proof of code ------------>| the code is now used up
     |       both screens show the same 6-digit number, and both people compare it
     |                                             | the owner accepts; the member is signed in
     |-- ask: may I come in? --------------------->|    the history
     |<- welcome: the history of the space --------|

The code is 100 random bits, so listening to the messages does not reveal it. The number also
finds a person who learned the code and stands between the two PCs. They cannot choose keys
that give the same number, because the new member promises a key before seeing the owner's.

This module only makes and checks messages. Moving them between PCs is the network's work.
"""
import hashlib
import hmac
import json
import re
import secrets
import threading
import time

from ..bundles import BundleError, KnowledgeStore
from ..ledger.history import KEY, is_sealed

LETTERS = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # without I, L, O and U, which are easy to misread
MINUTES = 10
TRIES = 10
JOIN = b"vthink join 1\0"
NOT_VALID = "This invitation code is not valid, or its 10 minutes are over. Ask for a new one."
USED = "This invitation code was already used. Ask for a new one."


class Invitations:
    """The owner's side. Open invitations are kept only in memory and end with the program."""
    def __init__(self, store: KnowledgeStore, clock=time.monotonic):
        self.store, self.ledger, self._clock = store, store.ledger, clock
        self._open: dict[str, dict] = {}
        self._lock = threading.Lock()

    def create(self, space: str, name: str, role: str, actor: str) -> dict:
        name = name.strip()
        if role not in ("publisher", "reader") or not 1 <= len(name) <= 100:
            raise BundleError("Enter the person's name and what they may do.")
        if self.ledger.owner(space) != self.ledger.me:
            raise BundleError("Only the owner of this space can invite people.")
        if not self.ledger.lines(space):
            raise BundleError(f"There is no knowledge space named {space}.")
        code = "".join(secrets.choice(LETTERS) for _ in range(20))
        with self._lock:
            self._clean()
            self._open[_id_of(code)] = {
                "code": code, "space": space, "name": name, "role": role, "actor": actor,
                "ends": self._clock() + MINUTES * 60, "tries": 0, "offers": {}, "member": None,
                "accepted": False}
        return {"id": _id_of(code), "code": "-".join(code[i:i + 5] for i in range(0, 20, 5)),
                "minutes": MINUTES}

    def waiting(self) -> list[dict]:
        """People who used their code. The number must be the same on their screen."""
        with self._lock:
            self._clean()
            return [{"id": key, "space": item["space"], "name": item["name"],
                     "role": item["role"], "number": item["number"]}
                    for key, item in self._open.items() if item["member"] and not item["accepted"]]

    def hello(self, message: dict) -> dict:
        with self._lock:
            item = self._find(message)
            if item["member"]:
                raise BundleError(USED)
            promise = _field(message, "promise")
            item["tries"] += 1
            if item["tries"] > TRIES:
                del self._open[message["id"]]
                raise BundleError(NOT_VALID)
            offer = {"id": message["id"], "promise": promise, "owner": self.ledger.me,
                     "ownerNonce": secrets.token_hex(32), "space": item["space"],
                     "name": item["name"], "role": item["role"]}
            item["offers"][promise] = offer
            return {**offer, **self._proofs(item["code"], "offer", offer)}

    def proof(self, message: dict) -> None:
        with self._lock:
            item = self._find(message)
            if item["member"]:
                raise BundleError(USED)
            key, nonce = _field(message, "key"), _field(message, "nonce")
            offer = item["offers"].get(_promise(key, nonce))
            if offer is None or key == self.ledger.me:
                raise BundleError(NOT_VALID)
            talk = {**offer, "key": key, "nonce": nonce}
            _check(message, item["code"], "proof", talk, key)
            item.update(member=key, number=_number(talk), talk=talk, offers={})

    def accept(self, invitation: str) -> None:
        """The owner compared the numbers. Now the new member is signed into the history."""
        with self.store.paused(), self._lock:
            item = self._find({"id": invitation})
            if not item["member"]:
                raise BundleError("This person has not used the code yet.")
            if not item["accepted"]:
                self.ledger.set_member(item["space"], item["member"], item["name"], item["role"],
                                       item["actor"])
                item["accepted"] = True

    def cancel(self, invitation: str) -> None:
        with self._lock:
            self._open.pop(invitation, None)

    def ask(self, message: dict) -> dict:
        """The new member asks for the answer until the owner has accepted or cancelled."""
        with self._lock:
            item = self._find(message)
            if not item["member"]:
                raise BundleError(NOT_VALID)
            _check(message, item["code"], "ask", item["talk"], item["member"])
            if not item["accepted"]:
                return {"accepted": False}
            return {"accepted": True, "history": self.ledger.lines(item["space"])}

    # ---- Internal ----

    def _find(self, message: dict) -> dict:
        self._clean()
        key = message.get("id") if isinstance(message, dict) else None
        item = self._open.get(key) if isinstance(key, str) else None
        if item is None:
            raise BundleError(NOT_VALID)
        return item

    def _clean(self) -> None:
        self._open = {key: item for key, item in self._open.items()
                      if self._clock() < item["ends"]}

    def _proofs(self, code: str, step: str, talk: dict) -> dict:
        return _proofs(self.ledger, code, step, talk)


class Joining:
    """The new member's side, for one code."""
    def __init__(self, store: KnowledgeStore, code: str):
        self.store, self.ledger = store, store.ledger
        self._code = clean_code(code)
        self._nonce = secrets.token_hex(32)
        self._talk: dict | None = None

    def hello(self) -> dict:
        return {"id": _id_of(self._code), "promise": _promise(self.ledger.me, self._nonce)}

    def offer(self, message: dict) -> dict:
        """Check the owner's offer and return the proof to send back."""
        wrong = "The other PC does not know this invitation code. Nothing was shared with it."
        names = ("id", "promise", "owner", "ownerNonce", "space", "name", "role")
        if not isinstance(message, dict) \
                or any(not isinstance(message.get(name), str) for name in names) \
                or {"id": message["id"], "promise": message["promise"]} != self.hello():
            raise BundleError(wrong)
        offer = {name: message[name] for name in names}
        owner = _field(offer, "owner")
        _check(message, self._code, "offer", offer, owner, wrong)
        self._require_free(offer["space"])
        self._talk = {**offer, "key": self.ledger.me, "nonce": self._nonce}
        return {"id": offer["id"], "key": self.ledger.me, "nonce": self._nonce,
                **_proofs(self.ledger, self._code, "proof", self._talk)}

    @property
    def details(self) -> dict:
        """What the screen shows before the person agrees."""
        return {"space": self._talk["space"], "role": self._talk["role"],
                "number": _number(self._talk)}

    def ask(self) -> dict:
        return {"id": self._talk["id"], **_proofs(self.ledger, self._code, "ask", self._talk)}

    def welcome(self, message: dict) -> bool:
        """Take in the space. Call this only after the person agreed that the numbers match."""
        if not isinstance(message, dict) or message.get("accepted") is not True:
            return False
        history = message.get("history")
        if not isinstance(history, dict) or not all(
                isinstance(lines, list) and all(isinstance(line, str) for line in lines)
                for lines in history.values()):
            raise BundleError("The history of the shared space is not correct.")
        with self.store.paused():
            self._require_free(self._talk["space"])
            self.ledger.join(self._talk["space"], self._talk["owner"], history)
        return True

    def _require_free(self, space: str) -> None:
        """Two different spaces with one name must never be mixed."""
        if self.store.list_bundles(space) or self.ledger.lines(space):
            raise BundleError(f"You already have a space named {space}. Spaces are never mixed, so "
                              "this one cannot be added.")


def clean_code(code: str) -> str:
    """Accept small letters, spaces, and letters that look like numbers."""
    code = re.sub(r"[\s-]", "", code).upper().translate(str.maketrans("OIL", "011"))
    if len(code) != 20 or any(letter not in LETTERS for letter in code):
        raise BundleError("The code has 20 letters and numbers. Please check it.")
    return code


def _id_of(code: str) -> str:
    """Names an invitation without revealing its code."""
    return _mac(code, "id", {})[:32]


def _promise(key: str, nonce: str) -> str:
    return hashlib.sha256(f"promise {key} {nonce}".encode()).hexdigest()


def _number(talk: dict) -> str:
    number = int(hashlib.sha256(("number " + _text(talk)).encode()).hexdigest(), 16) % 1_000_000
    return f"{number // 1000:03d} {number % 1000:03d}"


def _proofs(ledger, code: str, step: str, talk: dict) -> dict:
    """Show that this PC knows the code and holds the secret half of its key."""
    return {"mac": _mac(code, step, talk), "signature": ledger.seal(step + _text(talk), JOIN)}


def _check(message: dict, code: str, step: str, talk: dict, key: str,
           problem: str = NOT_VALID) -> None:
    mac, signature = message.get("mac"), message.get("signature")
    if not isinstance(mac, str) or not isinstance(signature, str) \
            or not hmac.compare_digest(mac.encode("utf-8", "replace"), _mac(code, step, talk).encode()) \
            or not is_sealed(key, step + _text(talk), signature, JOIN):
        raise BundleError(problem)


def _mac(code: str, step: str, talk: dict) -> str:
    return hmac.new(code.encode(), (step + _text(talk)).encode(), hashlib.sha256).hexdigest()


def _field(message: dict, name: str) -> str:
    value = message.get(name)
    if not isinstance(value, str) or not KEY.fullmatch(value):
        raise BundleError(NOT_VALID)
    return value


def _text(value: dict) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))

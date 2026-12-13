"""Voice profiles on the local drive, and voice messages made from them.

Audio/voices/user_<id>/       one person's voice: profile.json and one .wav + .json per recording
Audio/messages/user_<voice>/user_<listener>/   voice messages, removed together with the voice
"""
import json
import os
import re
import shutil
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from ..config import Limits
from ..errors import VoiceError
from . import audio
from .align import combine
from .speech_text import Speech, Spoken, spoken

CONSENT = ("I agree that VThink.SI stores my recordings on this PC and may use my voice to speak "
           "answers. I can delete my voice at any time.")
MAX_RECORDINGS = 3000
KEPT_MESSAGES = 200  # per person
RECORDING_ID = re.compile(r"rec_[0-9a-f]{12}")
MESSAGE_ID = re.compile(r"msg_[0-9a-f]{12}")


@dataclass(frozen=True)
class Piece:
    """Words from one recording that will be played together."""
    recording: str
    first: int
    count: int


class VoiceStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.voices_folder = self.root / "Audio" / "voices"
        self.messages = self.root / "Audio" / "messages"
        self.active_path = self.root / "Audio" / "active_voice.json"
        self.voices_folder.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._loaded: dict[int, dict[str, dict]] = {}
        self._indexes: dict[int, dict[str, list[tuple[str, int]]]] = {}

    # ---- A person's own voice ----

    def profile(self, user: int) -> dict:
        with self._lock:
            profile = self._read_profile(user)
            if profile is None:
                return {"exists": False, "consent": CONSENT}
            recordings = self._recordings(user)
            return {"exists": True, "inUse": self.active() == user, "name": profile["name"],
                    "consent": profile["consent"]["text"], **_totals(recordings),
                    "recordings": [_shown(key, recording) for key, recording
                                   in sorted(recordings.items(), reverse=True,
                                             key=lambda item: item[1]["timeUtc"])]}

    def create(self, user: int, name: str) -> None:
        """Start a voice. The person has just agreed to CONSENT."""
        with self._lock:
            if self._read_profile(user) is None:
                self._folder(user).mkdir(exist_ok=True)
                _write_json(self._folder(user) / "profile.json", {
                    "name": name, "consent": {"text": CONSENT, "timeUtc": _now()}})
                self._audit("voice consent", user, user)

    def add(self, user: int, text: str, data: bytes) -> dict:
        speech = transcript(text)
        sound = audio.prepare(audio.read_wav(data))
        with self._lock:
            self._require(user)
            newest = sorted(self._recordings(user).values(), key=lambda r: r["timeUtc"])[-100:]
            known = combine([recording["sounds"] for recording in newest])
        cuts, sounds = audio.find_words(sound, [word.key for word in speech.words], known)
        recording = {
            "timeUtc": _now(), "text": " ".join(text.split()),
            "seconds": round(len(sound) / audio.RATE, 1),
            # Cuts that were only estimated wait until the person has listened to them.
            "checked": all(cut.sure_start and cut.sure_end for cut in cuts),
            "words": [{"show": word.show, "key": word.key, "start": cut.start, "end": cut.end,
                       "sureStart": cut.sure_start, "sureEnd": cut.sure_end}
                      for word, cut in zip(speech.words, cuts)],
            "sounds": sounds}  # what this voice is like, used to cut later recordings
        with self._lock:
            self._require(user)
            if len(self._recordings(user)) >= MAX_RECORDINGS:
                raise VoiceError("This voice has the largest allowed number of recordings.")
            self._check_space(len(data))
            key = f"rec_{uuid.uuid4().hex[:12]}"
            # The sound is written first: without its .json file a recording does not exist.
            _write(self._folder(user) / f"{key}.wav", audio.wav_bytes(sound))
            _write_json(self._folder(user) / f"{key}.json", recording)
            self._forget(user)
        return _shown(key, recording)

    def confirm(self, user: int, key: str) -> None:
        """The person listened to every word and the cuts are right."""
        with self._lock:
            recording = self._recording(user, key)
            _write_json(self._folder(user) / f"{key}.json", {**recording, "checked": True})
            self._forget(user)

    def delete_recording(self, user: int, key: str) -> None:
        with self._lock:
            self._recording(user, key)
            (self._folder(user) / f"{key}.json").unlink()
            (self._folder(user) / f"{key}.wav").unlink(missing_ok=True)
            self._forget(user)

    def recording_path(self, user: int, key: str) -> Path:
        with self._lock:
            self._recording(user, key)
            return self._folder(user) / f"{key}.wav"

    def delete(self, user: int, actor: str) -> None:
        """Remove a voice, its recordings and every message spoken with it."""
        with self._lock:
            self._require(user)
            if self.active() == user:
                self.active_path.unlink()
            self._forget(user)
            for folder in (self.messages / f"user_{user}", self._folder(user)):
                if folder.exists():
                    shutil.rmtree(folder)
            self._audit("voice deleted", user, actor)

    # ---- Choosing the voice for answers ----

    def voices(self) -> list[dict]:
        with self._lock:
            active = self.active()
            found = []
            for folder in self.voices_folder.glob("user_*"):
                user = int(folder.name[5:])
                if profile := self._read_profile(user):
                    found.append({"voiceId": user, "name": profile["name"],
                                  "inUse": user == active, **_totals(self._recordings(user))})
            return sorted(found, key=lambda voice: voice["name"].lower())

    def active(self) -> int | None:
        try:
            user = json.loads(self.active_path.read_text("utf-8"))["voiceId"]
        except (OSError, ValueError, KeyError):
            return None
        return user if self._read_profile(user) else None

    def use(self, user: int | None, actor: str) -> None:
        with self._lock:
            if user is None:
                self.active_path.unlink(missing_ok=True)
            else:
                self._require(user)
                _write_json(self.active_path, {"voiceId": user})
            self._audit("voice in use" if user is not None else "voice off", user, actor)

    # ---- Speaking ----

    def speak(self, listener: int, text: str) -> dict:
        """Make a voice message, or say exactly why it is not possible."""
        speech = spoken(text)
        with self._lock:
            voice = self.active()
            if voice is None:
                return _problem("No voice is in use yet.")
            if speech.unknown:
                return _problem("This answer has symbols that cannot be spoken: "
                                + " ".join(speech.unknown))
            pieces, missing = self.plan(voice, speech.words)
            if missing:
                return _problem("The voice has not been taught every word of this answer.",
                                missing)
            self._check_space(0)
            sound = self._say_with_model(voice, speech.words)
            if sound is None:
                sound = self.render(voice, speech.words, pieces)
            key = f"msg_{uuid.uuid4().hex[:12]}"
            folder = self.messages / f"user_{voice}" / f"user_{listener}"
            folder.mkdir(parents=True, exist_ok=True)
            _write(folder / f"{key}.wav", audio.wav_bytes(sound))
            for old in sorted(folder.glob("msg_*.wav"), key=os.path.getmtime)[:-KEPT_MESSAGES]:
                old.unlink(missing_ok=True)
        return {"messageId": key, "seconds": round(len(sound) / audio.RATE, 1)}

    def message_path(self, listener: int, key: str) -> Path | None:
        if not MESSAGE_ID.fullmatch(key):
            return None
        return next(self.messages.glob(f"*/user_{int(listener)}/{key}.wav"), None)

    def forget(self, listener: int, key: str) -> None:
        """Remove one voice message, because its chat was deleted."""
        if path := self.message_path(listener, key):
            path.unlink(missing_ok=True)

    def plan(self, voice: int, words: list[Spoken]) -> tuple[list[Piece], list[str]]:
        """Cover the text with as few recorded pieces as possible; fewer joins sound better."""
        recordings, index = self._recordings(voice), self._index(voice)
        best: list[tuple[float, Piece | None]] = [(float("inf"), None)] * len(words) + [(0, None)]
        alone = [False] * len(words)
        for place in range(len(words) - 1, -1, -1):
            for key, first in index.get(words[place].key, ()):
                recording = recordings[key]
                said = recording["words"]
                if not (recording["checked"] or said[first]["sureStart"]):
                    continue
                for count in range(1, min(len(said) - first, len(words) - place) + 1):
                    word = said[first + count - 1]
                    if word["key"] != words[place + count - 1].key:
                        break
                    if not (recording["checked"] or word["sureEnd"]):
                        continue
                    alone[place] |= count == 1
                    cost = 1 + best[place + count][0]
                    if cost < best[place][0]:
                        best[place] = cost, Piece(key, first, count)
        if best[0][0] == float("inf"):
            return [], list(dict.fromkeys(word.show for word, ok in zip(words, alone) if not ok))
        pieces, place = [], 0
        while place < len(words):
            piece = best[place][1]
            pieces.append(piece)
            place += piece.count
        return pieces, []

    # ---- Our own speech model, see learn.py ----

    def recordings(self, user: int) -> dict[str, dict]:
        with self._lock:
            return dict(self._recordings(user))

    def model_folder(self, user: int) -> Path:
        self._require(user)
        return self._folder(user) / "model"

    def use_model(self, user: int, use: bool) -> None:
        """The model may speak answers only after it won the listening test."""
        with self._lock:
            path = self.model_folder(user) / "in_use.json"
            if use:
                from .speech_model import SpeechModel  # PyTorch takes seconds to load
                _, info = SpeechModel.load(path.parent)
                if not info.get("test", {}).get("passed"):
                    raise VoiceError("The speech model must first win the listening test.")
                _write_json(path, {"sha256": info["sha256"]})
            else:
                path.unlink(missing_ok=True)

    def _say_with_model(self, voice: int, words: list[Spoken]) -> np.ndarray | None:
        """Speak with the model, or return None to join recordings instead.

        Every word was already checked to be recorded, so the model never guesses how to say
        a word that it has not heard from this person.
        """
        path = self._folder(voice) / "model" / "in_use.json"
        if not path.exists():
            return None
        from .speech_model import SpeechModel
        try:
            model, info = SpeechModel.load(path.parent)
            # A newly trained model needs a new test.
            if info["sha256"] != json.loads(path.read_text("utf-8"))["sha256"] \
                    or not model.knows(words):
                return None
            return model.speak(words)
        except (VoiceError, OSError, ValueError, KeyError):
            return None

    def render(self, voice: int, words: list[Spoken], pieces: list[Piece]) -> np.ndarray:
        parts, place = [], 0
        for piece in pieces:
            path = self._folder(voice) / f"{piece.recording}.wav"
            sound = audio.read_wav(path.read_bytes())
            said = self._recordings(voice)[piece.recording]["words"]
            start = said[piece.first]["start"]
            for number in range(piece.first, piece.first + piece.count):
                last = number == piece.first + piece.count - 1
                gap = 0 if last else said[number + 1]["start"] - said[number]["end"]
                # Keep flowing speech whole, but shorten the pauses of slow reading.
                if last or gap > audio.LONGEST_INNER_GAP * audio.HOP:
                    parts.append((sound[start:said[number]["end"]], words[place].pause))
                    if not last:
                        start = said[number + 1]["start"]
                place += 1
        return audio.join(parts)

    # ---- Internal ----

    def _folder(self, user: int) -> Path:
        return self.voices_folder / f"user_{int(user)}"

    def _read_profile(self, user: int) -> dict | None:
        try:
            return json.loads((self._folder(user) / "profile.json").read_text("utf-8"))
        except (OSError, ValueError):
            return None

    def _require(self, user: int) -> None:
        if self._read_profile(user) is None:
            raise VoiceError("This voice does not exist. Agree to the recording terms first.")

    def _recording(self, user: int, key: str) -> dict:
        recording = self._recordings(user).get(key) if RECORDING_ID.fullmatch(key) else None
        if recording is None:
            raise VoiceError("Recording not found.")
        return recording

    def _recordings(self, user: int) -> dict[str, dict]:
        if user not in self._loaded:
            found = {}
            for path in self._folder(user).glob("rec_*.json"):
                try:
                    if path.with_suffix(".wav").exists():
                        found[path.stem] = json.loads(path.read_text("utf-8"))
                except ValueError:
                    continue  # a damaged file must not stop the others
            self._loaded[user] = found
        return self._loaded[user]

    def _index(self, user: int) -> dict[str, list[tuple[str, int]]]:
        if user not in self._indexes:
            index: dict[str, list[tuple[str, int]]] = {}
            for key, recording in self._recordings(user).items():
                for number, word in enumerate(recording["words"]):
                    index.setdefault(word["key"], []).append((key, number))
            self._indexes[user] = index
        return self._indexes[user]

    def _forget(self, user: int) -> None:
        self._loaded.pop(user, None)
        self._indexes.pop(user, None)

    def _check_space(self, needed: int) -> None:
        if shutil.disk_usage(self.root).free < needed + Limits.min_free_bytes:
            raise VoiceError("There is not enough free space on the data drive.")

    def _audit(self, action: str, voice: int | None, actor) -> None:
        folder = self.root / "Audit"
        folder.mkdir(exist_ok=True)
        with open(folder / "voice.jsonl", "a", encoding="utf-8") as log:
            log.write(json.dumps({"timeUtc": _now(), "action": action, "voiceId": voice,
                                  "actor": str(actor)}) + "\n")


def transcript(text: str) -> Speech:
    """The words typed for a recording must be exactly the words that were said."""
    if any(character.isdigit() for character in text):
        raise VoiceError("Write numbers as words, the way they were said. For example: twelve.")
    speech = spoken(text)
    symbols = speech.unknown + [s for s in "%&+=@_°/₹$€£" if s in text]
    if symbols:
        raise VoiceError("Write these symbols as words, the way they were said: "
                         + " ".join(symbols))
    if not speech.words:
        raise VoiceError("Type the words that were said.")
    if len(speech.words) > 300:
        raise VoiceError("Use at most 300 words in one recording.")
    return speech


def _shown(key: str, recording: dict) -> dict:
    return {"recordingId": key, "seconds": recording["seconds"], "text": recording["text"],
            "checked": recording["checked"],
            "words": [{"show": word["show"], "start": word["start"] / audio.RATE,
                       "end": word["end"] / audio.RATE} for word in recording["words"]]}


def _totals(recordings: dict[str, dict]) -> dict:
    return {"minutes": round(sum(r["seconds"] for r in recordings.values()) / 60, 1),
            "wordCount": len({word["key"] for r in recordings.values() for word in r["words"]})}


def _problem(text: str, missing: list[str] | None = None) -> dict:
    return {"problem": text, "missing": missing or []}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _write(path: Path, data: bytes) -> None:
    temporary = path.with_name(path.name + ".tmp")
    with open(temporary, "wb") as output:
        output.write(data)
        output.flush()
        os.fsync(output.fileno())
    os.replace(temporary, path)


def _write_json(path: Path, value) -> None:
    _write(path, json.dumps(value, ensure_ascii=False).encode("utf-8"))

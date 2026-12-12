"""Work with recorded sound: check it, find the words in it, and join pieces together."""
import io
import wave
from dataclasses import dataclass

import numpy as np

from ..errors import VoiceError
from .align import borders, features

RATE = 24_000
HOP = RATE // 100       # one frame is 10 ms
MAX_SECONDS = 120
CLEAR_PAUSE = 20        # frames; shorter silences also happen inside words
LOUDNESS = 0.08
JOIN_GAP = 40           # ms between joined pieces
LONGEST_INNER_GAP = 12  # frames; a longer pause between two words is shortened


@dataclass
class Cut:
    start: int  # samples
    end: int
    sure_start: bool
    sure_end: bool


def read_wav(data: bytes) -> np.ndarray:
    try:
        with wave.open(io.BytesIO(data)) as source:
            if (source.getnchannels(), source.getsampwidth(), source.getframerate()) \
                    != (1, 2, RATE):
                raise VoiceError("The recording has the wrong sound format.")
            if source.getnframes() > MAX_SECONDS * RATE:
                raise VoiceError(f"A recording can be up to {MAX_SECONDS // 60} minutes long.")
            sound = np.frombuffer(source.readframes(source.getnframes()), "<i2")
    except (wave.Error, EOFError, ValueError) as error:
        raise VoiceError("The recording could not be read.") from error
    return sound.astype(np.float32) / 32768


def wav_bytes(sound: np.ndarray) -> bytes:
    output = io.BytesIO()
    with wave.open(output, "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(RATE)
        target.writeframes((np.clip(sound, -1, 1) * 32767).astype("<i2").tobytes())
    return output.getvalue()


def prepare(sound: np.ndarray) -> np.ndarray:
    """Refuse recordings that would sound bad, and bring the others to the same loudness."""
    if len(sound) < RATE // 5:
        raise VoiceError("The recording is too short.")
    if np.mean(np.abs(sound) > 0.985) > 0.002:
        raise VoiceError("The recording is too loud and distorted. Move back from the "
                         "microphone and record again.")
    sound = sound - sound.mean()
    level = _levels(sound)
    top = np.percentile(level, 95)
    if top < -50:
        raise VoiceError("The recording is too quiet. Speak closer to the microphone.")
    if top - np.percentile(level, 5) < 15:
        raise VoiceError("There is too much background noise, or no silence at the start and "
                         "end. Wait a moment before and after speaking.")
    speech = np.repeat(_speech(level), HOP)[:len(sound)]
    loudness = np.sqrt(np.mean(sound[:len(speech)][speech] ** 2))
    return sound * min(LOUDNESS / loudness, 0.97 / np.abs(sound).max())


def find_words(sound: np.ndarray, words: list[str],
               known: dict | None = None) -> tuple[list[Cut], dict]:
    """Find where each word starts and ends.

    When there is one clear pause between every two words, the cuts are sure. In flowing
    speech they are estimated from the kinds of sound (see align.py), so a person must listen.
    "known" and the second result describe the voice itself (see align.borders).
    """
    level = _levels(sound)
    speech = _speech(level)
    runs = _runs(speech)
    if not runs:
        raise VoiceError("No speech was found in the recording.")
    weights = np.array([_length(word) for word in words])
    speaking = sum(end - start for start, end in runs)
    if not 2.2 <= speaking / weights.sum() <= 40:
        raise VoiceError("The words do not fit the length of the recording. Type exactly "
                         "what was said.")
    first, last = runs[0][0], runs[-1][1]
    gaps = sorted(((b[0] - a[1], a[1], b[0]) for a, b in zip(runs, runs[1:])), reverse=True)
    needed = len(words) - 1
    sure = len(gaps) >= needed and (needed == 0 or gaps[needed - 1][0] >= CLEAR_PAUSE
                                    and (len(gaps) == needed
                                         or gaps[needed - 1][0] >= 1.5 * gaps[needed][0]))
    estimated, summary = _estimate(sound, level, speech, first, last, words, known)
    if sure:
        edges = sorted((start, end) for _, start, end in gaps[:needed])
    else:
        edges = estimated
        if len(edges) != needed:
            raise VoiceError("The words could not be found in the recording. Read again with a "
                             "short pause between words.")
    starts = [first] + [end for _, end in edges]
    ends = [start for start, _ in edges] + [last]
    cuts = []
    for number, (start, end) in enumerate(zip(starts, ends)):
        # Keep a little of the silence, so soft beginnings and endings are not lost.
        before = 0 if number == 0 else ends[number - 1]
        after = len(level) if number == needed else starts[number + 1]
        cuts.append(Cut(max(start - 3, (before + start + 1) // 2 if number else 0) * HOP,
                        min(end + 4, (end + after) // 2 if number < needed else after) * HOP,
                        sure or number == 0, sure or number == needed))
    return cuts, summary


def join(pieces: list[tuple[np.ndarray, int]]) -> np.ndarray:
    """Join (sound, pause after it in ms), softening each edge so it does not click."""
    result = [np.zeros(RATE // 10, np.float32)]
    fade = RATE // 125
    for sound, pause in pieces:
        sound = sound.astype(np.float32, copy=True)
        size = min(fade, len(sound) // 2)
        ramp = np.linspace(0, 1, size, dtype=np.float32)
        sound[:size] *= ramp
        sound[len(sound) - size:] *= ramp[::-1]
        result += [sound, np.zeros(max(pause, JOIN_GAP) * RATE // 1000, np.float32)]
    return np.concatenate(result)


# ---- Finding words ----

def _levels(sound: np.ndarray) -> np.ndarray:
    """Loudness of each 10 ms frame in decibels, over a 20 ms window."""
    count = len(sound) // HOP
    power = (sound[:count * HOP].reshape(count, HOP) ** 2).mean(axis=1)
    padded = np.pad(power, 1, mode="edge")
    return 10 * np.log10((padded[:-2] + 2 * padded[1:-1] + padded[2:]) / 4 + 1e-9)


def _speech(level: np.ndarray) -> np.ndarray:
    quiet, top = np.percentile(level, 5), np.percentile(level, 95)
    speech = level > max(quiet + 7, top - 35)
    for value, shortest in ((False, 5), (True, 3)):  # fill tiny gaps, then drop clicks
        for start, end in _runs(speech == value):
            if end - start < shortest and start > 0 and end < len(speech):
                speech[start:end] = not value
    return speech


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    changes = np.flatnonzero(np.diff(np.concatenate(([0], mask.astype(np.int8), [0]))))
    return [(int(a), int(b)) for a, b in zip(changes[::2], changes[1::2])]


def _length(word: str) -> float:
    """Roughly how long a word takes to say, in letters."""
    return 1.5 + len(word) * (2.5 if word.isascii() and word.isupper() else 1)


def _estimate(sound: np.ndarray, level: np.ndarray, speech: np.ndarray, first: int, last: int,
              words: list[str], known: dict | None) -> tuple[list[tuple[int, int]], dict]:
    quiet, top = np.percentile(level, 5), np.percentile(level, 95)
    loud = np.clip((level - quiet) / (top - quiet), 0, 1)
    hiss, shape = features(sound, RATE, HOP, len(level))
    part = slice(first, last)
    found, summary = borders(words, loud[part], hiss[part], shape[part], speech[part], known)
    return [(first + end, first + start) for end, start in found], summary

"""Find word borders in flowing speech, using the kind of sound each letter makes.

No trained speech model is used. The spelling gives the expected order of sounds (vowel,
hiss, hum, stop ...). The first guess uses loudness and hiss only. Then the recording
itself shows what each kind of sound is like in this voice, and the guess is improved.
"""
import re

import numpy as np

from ..retrieval.words import CONSONANTS, DEVANAGARI, _romanize, normalize

# How loud (0 to 1) and how hissing (0 to 1) each kind of sound is, and its usual length
# in 10 ms frames.
KINDS = {"A": (.95, .12, 10), "E": (.85, .20, 9), "O": (.88, .05, 9), "N": (.68, .08, 7),
         "L": (.75, .12, 6), "S": (.50, .95, 10), "F": (.35, .50, 7), "T": (.25, .45, 7)}
NAMES = list(KINDS)
SILENCE = len(NAMES)
ENGLISH = [(r"tion|sion|cian", "SEN"), (r"igh", "AE"), (r"ough", "O"), (r"sh|chh?|tch", "S"),
           (r"th|ph|gh|wh", "F"), (r"ck|qu", "T"), (r"ng", "N"), (r"c(?=[eiy])", "S"),
           (r"x", "TS"), (r"[aeiou]*a[aeiouwy]*", "A"), (r"[eiy][eiy]*", "E"),
           (r"o[aeiouwy]*|u[aeiouy]*", "O"), (r"w", "O"), (r"[mn]+", "N"), (r"[lr]+", "L"),
           (r"[szj]+", "S"), (r"[fvh]+", "F"), (r"[a-z]", "T")]
ENGLISH_RULES = re.compile("|".join(f"({pattern})" for pattern, _ in ENGLISH))
LETTER_NAMES = dict(zip("abcdefghijklmnopqrstuvwxyz", (
    "E TE SE TE E EF SE ES A SE TE EL EN EN O TE TEO AL ES TE EO TE TATEO ETS OA SET").split()))
LONGEST = 45  # frames for one sound


def sounds(word: str) -> str:
    if word.isascii() and word.isupper() and len(word) > 1:
        return "".join(LETTER_NAMES.get(c, "A") for c in word.lower())
    text = _romanize(word) if DEVANAGARI.search(word) else normalize(word)
    if len(word) > 1 and word[-1] in CONSONANTS:
        text = text[:-1]  # Hindi does not say the last "a": din, not dina
    text = re.sub(r"[^a-z]", "", text)
    if len(text) > 3 and not DEVANAGARI.search(word):
        text = re.sub(r"(?<=[^aeiou])e(?=s?$)", "", text)  # a silent last e
    return "".join(ENGLISH[m.lastindex - 1][1] for m in ENGLISH_RULES.finditer(text)) or "A"


def features(sound: np.ndarray, rate: int, hop: int, count: int) -> tuple[np.ndarray, np.ndarray]:
    """Hiss (0 to 1) and the shape of the spectrum for each frame."""
    size = 512
    padded = np.pad(sound, (size // 2, size))
    frames = padded[np.arange(count)[:, None] * hop + np.arange(size)[None, :]
                    + hop // 2] * np.hanning(size)
    power = np.abs(np.fft.rfft(frames)) ** 2 + 1e-7
    frequency = np.fft.rfftfreq(size, 1 / rate)
    high = power[:, (frequency > 3000) & (frequency < 9000)].sum(axis=1)
    low = power[:, (frequency > 150) & (frequency < 3000)].sum(axis=1)
    edges = 700 * (10 ** (np.linspace(80, 2900, 26) / 2595) - 1)
    bands = np.stack([np.maximum(0, np.minimum((frequency - a) / (b - a), (c - frequency) / (c - b)))
                      for a, b, c in zip(edges, edges[1:], edges[2:])])
    log = np.log(power @ bands.T + 1e-6)
    wave = np.cos(np.pi * np.arange(13)[:, None] * (np.arange(24) + .5) / 24)
    shape = log @ wave.T / 12
    change = np.zeros_like(shape)
    change[2:-2] = (shape[4:] - shape[:-4]) / 2
    return high / (high + low), np.hstack([shape, change])


def borders(words: list[str], loud: np.ndarray, hiss: np.ndarray, shape: np.ndarray,
            speech: np.ndarray, known: dict | None = None,
            rounds: int = 4) -> tuple[list[tuple[int, int]], dict]:
    """For each two neighbouring words: the end of the first and the start of the second.

    "known" is what earlier recordings showed about this voice. The second result is the
    same kind of summary for this recording.
    """
    known = known or {}
    units, starts = [], []
    for word in words:
        starts.append(len(units))
        units += [NAMES.index(kind) for kind in sounds(word)]
    table = np.array([KINDS[name] for name in NAMES])
    usual = table[units, 2]
    usual = usual * max(1, speech.sum()) / usual.sum()
    score = np.empty((len(loud), SILENCE + 1))
    score[:, :SILENCE] = -((loud[:, None] - table[:, 0]) / .22) ** 2 / 2 \
        - ((hiss[:, None] - table[:, 1]) / .25) ** 2 / 2
    score[:, SILENCE] = np.where(speech, -8, 0)
    first = score.copy()
    summary: dict = {}
    if known:
        _fit(score, first, shape, known)
    for turn in range(rounds + 1):
        spans = _path(units, set(starts[1:]), usual, score)
        if spans is None:
            return [], {}
        # Learn what each kind of sound is like in this recording.
        kinds = np.full(len(loud), SILENCE)
        for unit, (start, end) in zip(units, spans):
            kinds[start:end] = unit
        summary = {NAMES[kind]: _summary(shape[kinds == kind]) for kind in set(units)
                   if np.any(kinds == kind)}
        if turn < rounds:
            _fit(score, first, shape, combine([known, summary]))
    return [(spans[start - 1][1], spans[start][0]) for start in starts[1:]], summary


def _summary(frames: np.ndarray) -> list:
    return [len(frames), frames.mean(axis=0).round(4).tolist(),
            (frames ** 2).mean(axis=0).round(4).tolist()]


def combine(summaries: list[dict]) -> dict:
    """Join what several recordings showed about each kind of sound."""
    result = {}
    for name in NAMES:
        parts = [summary[name] for summary in summaries if name in summary]
        if parts:
            counts = np.array([part[0] for part in parts], float)
            result[name] = [int(counts.sum()), *(
                (counts @ np.array([part[place] for part in parts]) / counts.sum()).tolist()
                for place in (1, 2))]
    return result


def _fit(score: np.ndarray, first: np.ndarray, shape: np.ndarray, summary: dict) -> None:
    """Score every frame by how much it looks like each kind of sound in this voice."""
    spread = shape.std(axis=0) + 1e-3
    for kind, name in enumerate(NAMES):
        score[:, kind] = first[:, kind]
        if name in summary and summary[name][0] >= 15:
            _, middle, square = (np.array(value) for value in summary[name])
            width = np.sqrt((np.maximum(square - middle ** 2, 0) + .3 * spread ** 2) / 1.3)
            fit = -(((shape - middle) / width) ** 2 / 2 + np.log(width / spread)).sum(axis=1)
            score[:, kind] = .3 * first[:, kind] + .2 * fit

def _path(units: list[int], word_starts: set[int], usual: np.ndarray,
          score: np.ndarray) -> list[tuple[int, int]] | None:
    """The best way to give every sound, in order, its own stretch of time."""
    count = len(score)
    total = np.vstack([np.zeros(score.shape[1]), np.cumsum(score, axis=0)])
    best = np.full(count + 1, -np.inf)
    best[0] = 0
    lengths, silences = [], {}
    for number, unit in enumerate(units):
        if number in word_starts:  # there may be silence before a word
            quiet = best - total[:, SILENCE]
            reach = np.maximum.accumulate(quiet)
            silences[number] = np.maximum.accumulate(
                np.where(quiet >= reach, np.arange(count + 1), 0))
            best = reach + total[:, SILENCE]
        new, length = np.full(count + 1, -np.inf), np.zeros(count + 1, np.int32)
        for size in range(2, min(LONGEST, count) + 1):
            value = best[:-size] + total[size:, unit] - total[:-size, unit] \
                - 3 * np.log(size / usual[number]) ** 2
            better = value > new[size:]
            new[size:][better], length[size:][better] = value[better], size
        best = new
        lengths.append(length)
    if not np.isfinite(best[count]):
        return None
    spans, end = [], count
    for number in range(len(units) - 1, -1, -1):
        start = end - int(lengths[number][end])
        spans.append((start, end))
        end = int(silences[number][start]) if number in silences else start
    return spans[::-1]

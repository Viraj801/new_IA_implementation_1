"""Sound to picture and back: the form in which the speech model learns and writes speech.

A mel spectrum shows how strong 64 pitch bands are every 10 ms. Turning it back into sound
needs the phase, which is estimated by repeated guessing (the Griffin-Lim method).
"""
from functools import lru_cache

import numpy as np

from .audio import HOP, RATE

SIZE = 1024
BANDS = 64
FLOOR = 1e-4
PADDING = SIZE // 2 - HOP // 2  # puts the middle of frame n in the middle of its 10 ms


@lru_cache(maxsize=1)
def filters() -> np.ndarray:
    frequency = np.fft.rfftfreq(SIZE, 1 / RATE)
    to_mel, from_mel = (lambda f: 2595 * np.log10(1 + f / 700)), \
        (lambda m: 700 * (10 ** (m / 2595) - 1))
    edges = from_mel(np.linspace(to_mel(50), to_mel(11_000), BANDS + 2))
    bank = np.stack([np.maximum(0, np.minimum((frequency - a) / (b - a),
                                              (c - frequency) / (c - b)))
                     for a, b, c in zip(edges, edges[1:], edges[2:])])
    return bank / bank.sum(axis=1, keepdims=True)


def mel(sound: np.ndarray) -> np.ndarray:
    """Shape (frames, BANDS), in natural logarithm."""
    return np.log(np.maximum(np.abs(_forward(sound)) @ filters().T, FLOOR)).astype(np.float32)


def to_sound(spectrum: np.ndarray, rounds: int = 60) -> np.ndarray:
    strength = _unmel(np.exp(spectrum))
    random = np.random.default_rng(0)
    phase = np.exp(2j * np.pi * random.random(strength.shape))
    previous = np.zeros_like(phase)
    for _ in range(rounds):
        guess = _forward(_backward(strength * phase))
        phase = guess - 0.99 / 1.99 * previous
        phase /= np.maximum(np.abs(phase), 1e-9)
        previous = guess
    sound = _backward(strength * phase)
    return (sound * min(1.0, 0.97 / max(np.abs(sound).max(), 1e-9))).astype(np.float32)


def _unmel(bands: np.ndarray) -> np.ndarray:
    """Strengths of all frequencies that best explain the bands, never below zero."""
    bank = filters()
    result = np.maximum(bands @ np.linalg.pinv(bank).T, 1e-6)
    for _ in range(30):
        result *= (bands @ bank) / np.maximum(result @ bank.T @ bank, 1e-9)
    return result


def _forward(sound: np.ndarray) -> np.ndarray:
    count = len(sound) // HOP
    padded = np.pad(sound, (PADDING, SIZE))
    return np.fft.rfft(padded[np.arange(count)[:, None] * HOP + np.arange(SIZE)] * _window())


def _backward(spectrum: np.ndarray) -> np.ndarray:
    frames = np.fft.irfft(spectrum, SIZE) * _window()
    length = len(frames) * HOP
    sound, weight = np.zeros(length + 2 * SIZE), np.zeros(length + 2 * SIZE)
    for number, frame in enumerate(frames):
        place = number * HOP
        sound[place:place + SIZE] += frame
        weight[place:place + SIZE] += _window() ** 2
    return (sound / np.maximum(weight, 1e-3))[PADDING:PADDING + length]


@lru_cache(maxsize=1)
def _window() -> np.ndarray:
    return np.hanning(SIZE + 1)[:-1]

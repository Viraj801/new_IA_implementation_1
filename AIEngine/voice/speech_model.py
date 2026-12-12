"""Our own small speech model: letters in, mel spectrum out. It starts from random numbers.

  reader   looks at each letter together with its neighbours
  timer    decides how long each word lasts
  writer   for every 10 ms, looks at the letters of the word being said and draws the spectrum

It learns one person's voice from that person's checked recordings. The weights are kept in
the same folder, so deleting the voice also deletes the model.
"""
import hashlib
import json
import math
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch

from ..errors import VoiceError
from . import spectrum
from .audio import HOP
from .speech_text import Spoken

PAUSE = "_"  # silence is treated as a word of its own
WIDTH = 128
REACH = 5    # how many neighbours one step sees


@dataclass
class Example:
    words: list[str]
    frames: list[int]          # how long each word lasts
    picture: np.ndarray | None = None


class SpeechModel:
    def __init__(self, letters: str, mean: np.ndarray, spread: np.ndarray, seed: int = 0):
        self.letters, self.mean, self.spread = letters, mean, spread
        generator = torch.Generator().manual_seed(seed)

        def random(rows, columns, scale=1.0):
            return torch.randn(rows, columns, generator=generator) * scale / math.sqrt(rows)

        self.params = {
            "letter": torch.randn(len(letters) + 1, WIDTH, generator=generator) * 0.3,
            "place": random(8, WIDTH), "moment": random(24, WIDTH), "ask": random(24, WIDTH),
            "key": random(WIDTH, WIDTH), "sharp": torch.tensor([3.0]),
            "time": random(WIDTH, 1, 0.1), "time.shift": torch.tensor([3.3]),
            "out": random(WIDTH, spectrum.BANDS, 0.3), "out.shift": torch.zeros(spectrum.BANDS),
        }
        for name in [f"read{n}" for n in range(3)] + [f"write{n}" for n in range(5)]:
            self.params.update({
                f"{name}.in": random(WIDTH * REACH, WIDTH), f"{name}.gate": random(WIDTH * REACH, WIDTH),
                f"{name}.out": random(WIDTH, WIDTH, 0.3), f"{name}.scale": torch.ones(WIDTH)})
        for value in self.params.values():
            value.requires_grad_(True)

    def run(self, examples: list[Example]) -> tuple[torch.Tensor, torch.Tensor]:
        """The drawn spectrum (batch, frames, bands) and the logarithm of each word's length."""
        sides = [self._letters(example) for example in examples]
        count = max(len(side[0]) for side in sides)
        symbol, owner, place = (torch.stack([_fill(side[n], count, empty) for side in sides])
                                for n, empty in ((0, len(self.letters)), (1, -1), (2, 0.0)))
        p = self.params
        x = p["letter"][symbol] + _waves(place, 8) @ p["place"]
        for number in range(3):
            x = self._step(f"read{number}", x, 1)

        most = max(len(example.words) for example in examples)
        member = torch.nn.functional.one_hot(owner + 1, most + 1)[:, :, 1:].float()
        average = torch.einsum("blw,blk->bkw", x, member) / member.sum(1).clamp(min=1)[:, :, None]
        times = (average @ p["time"])[:, :, 0] + p["time.shift"]
        # A longer word takes longer: start from its number of letters.
        times = times + 0.5 * torch.log(member.sum(1).clamp(min=1) / 4)

        moments = [_moments(example.frames) for example in examples]
        length = max(len(moment[0]) for moment in moments)
        word, progress, size = (torch.stack([_fill(moment[n], length, empty) for moment in moments])
                                for n, empty in ((0, -2), (1, 0.0), (2, 1.0)))
        clock = torch.cat([_waves(progress, 12), _waves(torch.log(size) / 6, 12)], -1)
        scores = (clock @ p["ask"]) @ (x @ p["key"]).transpose(1, 2) / math.sqrt(WIDTH)
        # Letters are said in order, so the first guess is the letter at the same point.
        scores = scores - torch.exp(p["sharp"]) * (progress[:, :, None] - place[:, None, :]) ** 2
        allowed = word[:, :, None] == owner[:, None, :]
        scores = scores.masked_fill(~allowed, -1e4)
        y = torch.softmax(scores, -1) @ x + clock @ p["moment"]
        for number, gap in enumerate((1, 2, 4, 8, 1)):
            y = self._step(f"write{number}", y, gap)
        return y @ p["out"] + p["out.shift"], times

    @torch.no_grad()
    def speak(self, words: list[Spoken]) -> np.ndarray:
        """Sound for the words, with a pause after a word where the text has one."""
        said: list[str] = []
        pauses: dict[int, int] = {}
        for word in words:
            said.append(word.key)
            if word.pause:
                pauses[len(said)] = word.pause * 24 // HOP
                said.append(PAUSE)
        example = Example(said, [1] * len(said))
        _, times = self.run([example])
        example.frames = [pauses.get(n) or int(np.clip(round(math.exp(float(time))), 6, 150))
                          for n, time in enumerate(times[0])]
        picture, _ = self.run([example])
        drawn = picture[0].numpy() * self.spread + self.mean
        place = 0
        for number, length in enumerate(example.frames):
            if number in pauses:
                drawn[place + 3:place + length - 3] = math.log(spectrum.FLOOR)
            place += length
        return spectrum.to_sound(drawn)

    def knows(self, words: list[Spoken]) -> bool:
        return all(letter in self.letters for word in words for letter in word.key)

    def save(self, folder: Path, info: dict) -> None:
        folder.mkdir(exist_ok=True)
        path = folder / "weights.npz"
        temporary = folder / "weights.tmp.npz"
        np.savez(temporary, mean=self.mean, spread=self.spread,
                 **{f"p.{name}": value.detach().numpy() for name, value in self.params.items()})
        os.replace(temporary, path)
        text = json.dumps({**info, "letters": self.letters,
                           "sha256": hashlib.sha256(path.read_bytes()).hexdigest()},
                          ensure_ascii=False)
        (folder / "info.tmp").write_text(text, "utf-8")
        os.replace(folder / "info.tmp", folder / "info.json")

    @staticmethod
    def load(folder: Path) -> tuple["SpeechModel", dict]:
        try:
            info = json.loads((folder / "info.json").read_text("utf-8"))
            if hashlib.sha256((folder / "weights.npz").read_bytes()).hexdigest() != info["sha256"]:
                raise VoiceError("The speech model is damaged. Train it again.")
            with np.load(folder / "weights.npz", allow_pickle=False) as saved:
                model = SpeechModel(info["letters"], saved["mean"], saved["spread"])
                for name in model.params:
                    model.params[name] = torch.from_numpy(saved[f"p.{name}"])
            return model, info
        except (OSError, ValueError, KeyError) as error:
            raise VoiceError("This voice has no usable speech model yet.") from error

    # ---- Internal ----

    def _letters(self, example: Example):
        symbols, owners, places = [], [], []
        for number, word in enumerate(example.words):
            for position, letter in enumerate(word):
                symbols.append(self.letters.index(letter))
                owners.append(number)
                places.append((position + .5) / len(word))
        return torch.tensor(symbols), torch.tensor(owners), torch.tensor(places)

    def _step(self, name: str, x: torch.Tensor, gap: int) -> torch.Tensor:
        """Each place looks at its neighbours, then adds what it learned (a gated convolution)."""
        p = self.params
        level = x - x.mean(-1, keepdim=True)
        level = level / torch.sqrt((level * level).mean(-1, keepdim=True) + 1e-5) * p[f"{name}.scale"]
        side = REACH // 2 * gap
        wide = torch.cat([torch.zeros_like(level[:, :1]).expand(-1, side, -1), level,
                          torch.zeros_like(level[:, :1]).expand(-1, side, -1)], 1)
        seen = torch.cat([wide[:, n * gap:n * gap + x.shape[1]] for n in range(REACH)], -1)
        mixed = torch.tanh(seen @ p[f"{name}.in"]) * torch.sigmoid(seen @ p[f"{name}.gate"])
        return x + mixed @ p[f"{name}.out"]


def _moments(frames: list[int]):
    """For every 10 ms: which word is said, how far into it, and how long the word is."""
    word = torch.cat([torch.full((length,), number) for number, length in enumerate(frames)])
    progress = torch.cat([(torch.arange(length) + .5) / length for length in frames])
    size = torch.cat([torch.full((length,), float(length)) for length in frames])
    return word, progress, size


def _waves(value: torch.Tensor, count: int) -> torch.Tensor:
    angles = value[..., None] * math.pi * torch.arange(1, count // 2 + 1)
    return torch.cat([torch.sin(angles), torch.cos(angles)], -1)


def _fill(row: torch.Tensor, length: int, empty) -> torch.Tensor:
    result = torch.full((length,), empty, dtype=row.dtype)
    result[:len(row)] = row
    return result

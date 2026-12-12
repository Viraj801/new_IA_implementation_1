"""A small causal Transformer written from basic tensor operations.

PyTorch supplies only fast matrix maths and automatic gradients (the idea checked by
hand in foundations/network.py). No ready-made layers or downloaded weights are used.

The model has two outputs:
  next_word   scores for every token in the vocabulary, used to learn language
  choose      scores for every evidence sentence plus "no answer"
"""
import math
from dataclasses import asdict, dataclass

import torch

from ..tokenizer.bpe import SPECIAL

PAD, SENTENCE = SPECIAL.index("<pad>"), SPECIAL.index("<sentence>")


@dataclass(frozen=True)
class Config:
    vocabulary: int
    width: int = 192
    layers: int = 4
    heads: int = 6
    context: int = 320
    marks: int = 8  # kinds of word match, see inference/prompt.py

    def to_dict(self) -> dict:
        return asdict(self)


class Transformer:
    def __init__(self, config: Config, seed: int = 0):
        if config.width % config.heads:
            raise ValueError("The width must be divisible by the number of heads.")
        self.config = config
        generator = torch.Generator().manual_seed(seed)

        def random(*shape, scale=0.02):
            return torch.randn(*shape, generator=generator) * scale

        width = config.width
        # Outputs that are added to the main path start smaller in deeper models.
        small = 0.02 / math.sqrt(2 * config.layers)
        self.params: dict[str, torch.Tensor] = {
            # Larger starting values here made learning several times faster in tests.
            "token": random(config.vocabulary, width, scale=0.1),
            "position": random(config.context, width, scale=0.1),
            "mark": random(config.marks, width, scale=0.1),
            "final.scale": torch.ones(width), "final.shift": torch.zeros(width),
            "choose.answer": random(width, width, scale=width ** -0.5),
            "choose.sentence": random(width, width, scale=width ** -0.5),
            "choose.none": random(width, 1), "choose.none_shift": torch.zeros(1),
        }
        for layer in range(config.layers):
            self.params.update({
                f"{layer}.attention.scale": torch.ones(width),
                f"{layer}.attention.shift": torch.zeros(width),
                f"{layer}.attention.in": random(width, 3 * width),
                f"{layer}.attention.out": random(width, width, scale=small),
                f"{layer}.think.scale": torch.ones(width),
                f"{layer}.think.shift": torch.zeros(width),
                f"{layer}.think.in": random(width, 4 * width),
                f"{layer}.think.bias": torch.zeros(4 * width),
                f"{layer}.think.out": random(4 * width, width, scale=small),
            })
        for value in self.params.values():
            value.requires_grad_(True)

    @property
    def size(self) -> int:
        return sum(value.numel() for value in self.params.values())

    def hidden(self, tokens: torch.Tensor, marks: torch.Tensor | None = None,
               dropout: float = 0.0) -> torch.Tensor:
        """Read tokens of shape (batch, length) and return (batch, length, width).

        Padding must be at the end. Each position sees only itself and earlier positions,
        so padding cannot affect real tokens.
        """
        length = tokens.shape[1]
        if length > self.config.context:
            raise ValueError("The text is longer than the model can read.")
        p = self.params
        x = p["token"][tokens] + p["position"][:length]
        if marks is not None:
            x = x + p["mark"][marks]
        x = _drop(x, dropout)
        future = torch.ones(length, length, dtype=torch.bool).triu(1)
        for layer in range(self.config.layers):
            x = x + _drop(self._attention(layer, self._norm(f"{layer}.attention", x), future),
                          dropout)
            x = x + _drop(self._think(layer, self._norm(f"{layer}.think", x)), dropout)
        return self._norm("final", x)

    def next_word(self, hidden: torch.Tensor) -> torch.Tensor:
        # The same table turns tokens into vectors and vectors back into tokens.
        return hidden @ self.params["token"].T

    def choose(self, hidden: torch.Tensor, tokens: torch.Tensor) -> torch.Tensor:
        """Scores of shape (batch, length + 1).

        The last real token is <answer>. Scores exist only where a sentence ends; every
        other place is minus infinity. The extra last score means "no answer".
        """
        p = self.params
        last = (tokens != PAD).sum(1) - 1
        answer = hidden[torch.arange(len(tokens)), last]
        sentence_scores = torch.einsum("bw,blw->bl", answer @ p["choose.answer"],
                                       hidden @ p["choose.sentence"])
        sentence_scores = sentence_scores / math.sqrt(self.config.width)
        sentence_scores = sentence_scores.masked_fill(tokens != SENTENCE, -math.inf)
        none = answer @ p["choose.none"] + p["choose.none_shift"]
        return torch.cat([sentence_scores, none], 1)

    def _norm(self, name: str, x: torch.Tensor) -> torch.Tensor:
        """Layer normalisation: keep numbers in a steady range."""
        x = x - x.mean(-1, keepdim=True)
        x = x / torch.sqrt((x * x).mean(-1, keepdim=True) + 1e-5)
        return x * self.params[f"{name}.scale"] + self.params[f"{name}.shift"]

    def _attention(self, layer: int, x: torch.Tensor, future: torch.Tensor) -> torch.Tensor:
        """Each position looks for useful earlier positions and mixes in what they hold."""
        batch, length, width = x.shape
        heads = self.config.heads
        query, key, value = (
            part.reshape(batch, length, heads, width // heads).transpose(1, 2)
            for part in (x @ self.params[f"{layer}.attention.in"]).split(width, dim=-1))
        scores = query @ key.transpose(-1, -2) / math.sqrt(width // heads)
        scores = scores.masked_fill(future, -math.inf)
        mixed = torch.softmax(scores, -1) @ value
        return mixed.transpose(1, 2).reshape(batch, length, width) \
            @ self.params[f"{layer}.attention.out"]

    def _think(self, layer: int, x: torch.Tensor) -> torch.Tensor:
        """Two matrix steps with a bend (ReLU) between them."""
        p = self.params
        return (x @ p[f"{layer}.think.in"] + p[f"{layer}.think.bias"]).clamp(min=0) \
            @ p[f"{layer}.think.out"]


def _drop(x: torch.Tensor, share: float) -> torch.Tensor:
    """Dropout: hide random numbers while training so the model does not memorise."""
    if share == 0:
        return x
    return x * (torch.rand_like(x) >= share) / (1 - share)

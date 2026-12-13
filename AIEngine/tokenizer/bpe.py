"""Byte-pair encoding (BPE), written from scratch.

It starts with the 256 possible bytes, so any text in any language can be encoded
and decoded without loss. Training repeatedly joins the pair that appears most often,
so common words in the training text become one token.
"""
import heapq
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

# Tokens with a job in the model. They cannot be produced by ordinary text.
SPECIAL = ("<pad>", "<end>", "<question>", "<evidence>", "<heading>", "<sentence>",
           "<answer>", "<no_answer>")
FIRST_BYTE = len(SPECIAL)
FIRST_MERGE = FIRST_BYTE + 256

# A word keeps the space before it. Marks stay with Hindi letters; digits are separate.
PIECE = re.compile(r" ?(?:[^\W\d_]|[ऀ-ॣॱ-ॿ])+| ?\d| ?[^\w\sऀ-ॿ]+"
                   r"|\s|.", re.DOTALL)


class Tokenizer:
    def __init__(self, merges: list[tuple[int, int]] = ()):
        self.merges = [tuple(pair) for pair in merges]
        self.ranks = {pair: rank for rank, pair in enumerate(self.merges)}
        self.bytes = [b""] * FIRST_BYTE + [bytes([value]) for value in range(256)]
        for first, second in self.merges:
            self.bytes.append(self.bytes[first] + self.bytes[second])
        self.special = {name: number for number, name in enumerate(SPECIAL)}
        self._cache: dict[str, list[int]] = {}

    @property
    def size(self) -> int:
        return len(self.bytes)

    @classmethod
    def train(cls, texts, size: int) -> "Tokenizer":
        """Learn merges from text until the vocabulary has the wanted size."""
        if size < FIRST_MERGE:
            raise ValueError(f"The size must be at least {FIRST_MERGE}.")
        counts = Counter(piece for text in texts for piece in PIECE.findall(text))
        pieces = [[byte + FIRST_BYTE for byte in piece.encode("utf-8")] for piece in counts]
        amounts = list(counts.values())

        pairs: Counter = Counter()
        places: dict[tuple, set[int]] = defaultdict(set)
        for number, tokens in enumerate(pieces):
            for pair in zip(tokens, tokens[1:]):
                pairs[pair] += amounts[number]
                places[pair].add(number)
        # Old heap entries are skipped later instead of being searched for and removed.
        heap = [(-count, pair) for pair, count in pairs.items()]
        heapq.heapify(heap)

        merges: list[tuple[int, int]] = []
        while heap and FIRST_MERGE + len(merges) < size:
            count, pair = heapq.heappop(heap)
            if pairs[pair] != -count:
                continue
            if -count < 2:
                break
            new_token = FIRST_MERGE + len(merges)
            merges.append(pair)
            changed = set()
            for number in places.pop(pair):
                tokens, amount = pieces[number], amounts[number]
                for old in zip(tokens, tokens[1:]):
                    pairs[old] -= amount
                    changed.add(old)
                tokens = pieces[number] = _merge(tokens, pair, new_token)
                for new in zip(tokens, tokens[1:]):
                    pairs[new] += amount
                    places[new].add(number)
                    changed.add(new)
            for item in changed:
                if pairs[item] > 0:
                    heapq.heappush(heap, (-pairs[item], item))
                else:
                    del pairs[item]
        return cls(merges)

    def encode(self, text: str) -> list[int]:
        return [token for piece in PIECE.findall(text) for token in self._encode_piece(piece)]

    def decode(self, tokens: list[int]) -> str:
        return b"".join(self.bytes[token] for token in tokens).decode("utf-8", "replace")

    def save(self, path: Path) -> None:
        Path(path).write_text(json.dumps(
            {"format": "vthink-bpe", "version": 1, "merges": self.merges}), "utf-8")

    @classmethod
    def load(cls, path: Path) -> "Tokenizer":
        saved = json.loads(Path(path).read_text("utf-8"))
        # Files made before doc-v1.10 have the other name.
        if saved.get("format") not in ("vthink-bpe", "qkey-bpe") or saved.get("version") != 1:
            raise ValueError("This is not a supported tokenizer file.")
        return cls(saved["merges"])

    def _encode_piece(self, piece: str) -> list[int]:
        if piece in self._cache:
            return self._cache[piece]
        tokens = [byte + FIRST_BYTE for byte in piece.encode("utf-8")]
        while len(tokens) > 1:
            pair = min(zip(tokens, tokens[1:]), key=lambda p: self.ranks.get(p, len(self.ranks)))
            if pair not in self.ranks:
                break
            tokens = _merge(tokens, pair, FIRST_MERGE + self.ranks[pair])
        if len(self._cache) < 50_000:
            self._cache[piece] = tokens
        return tokens


def _merge(tokens: list[int], pair: tuple[int, int], new_token: int) -> list[int]:
    result, position = [], 0
    while position < len(tokens):
        if tuple(tokens[position:position + 2]) == pair:
            result.append(new_token)
            position += 2
        else:
            result.append(tokens[position])
            position += 1
    return result

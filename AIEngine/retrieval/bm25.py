"""BM25 keyword ranking, written from scratch.

A passage scores higher when it contains the question's words, when those words are
rare in the whole collection, and when the passage is not padded with other text.
"""
import math
from collections import Counter, defaultdict

from .words import Word

K1, B = 1.2, 0.6
SOUND_WEIGHT = 0.7


class Bm25:
    def __init__(self, passages: list[list[Word]]):
        self.lengths = [len(passage) for passage in passages]
        self.average = sum(self.lengths) / len(passages) if passages else 0.0
        # word -> {passage number: how many times it appears}
        self.exact: dict[str, dict[int, int]] = defaultdict(dict)
        self.sound: dict[str, dict[int, int]] = defaultdict(dict)
        for number, passage in enumerate(passages):
            for key, count in Counter(word.exact for word in passage).items():
                self.exact[key][number] = count
            for key, count in Counter(w.sound for w in passage if w.sound).items():
                self.sound[key][number] = count

    def rarity(self, matches: int) -> float:
        total = len(self.lengths)
        return math.log(1 + (total - matches + 0.5) / (matches + 0.5))

    def word_scores(self, word: Word) -> dict[int, float]:
        """The score of one question word in every passage that contains it."""
        scores = self._scores(self.exact.get(word.exact, {}), 1.0)
        if word.sound:
            for number, score in self._scores(self.sound.get(word.sound, {}),
                                              SOUND_WEIGHT).items():
                scores[number] = max(score, scores.get(number, 0.0))
        return scores

    def _scores(self, matches: dict[int, int], weight: float) -> dict[int, float]:
        rarity = self.rarity(len(matches))
        return {
            number: weight * rarity * count * (K1 + 1)
            / (count + K1 * (1 - B + B * self.lengths[number] / self.average))
            for number, count in matches.items()}

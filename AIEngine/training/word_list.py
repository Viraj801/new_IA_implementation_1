"""Make the list of ordinary words that question correction must leave alone.

Run: python -m AIEngine.training.word_list

The list comes from our own training text only, see Documentation/DATA_LICENSES.md.
"""
import random
from collections import Counter
from pathlib import Path

from ..config import data_root
from ..retrieval.words import DEVANAGARI, WORD, normalize
from .data import load_all
from .hinglish import to_hinglish

FILE = Path(__file__).parent.parent / "inference" / "known_words.txt"
LEAST = {"english": 8, "hindi": 3}  # a rare word may be a spelling mistake in the text
SPELLINGS = 4                       # Hinglish has no fixed spelling


def collect(paragraphs: dict, rng: random.Random) -> list[str]:
    english, hindi = Counter(), Counter()
    for key in ("en_train", "hi_train", "cross_train"):
        for paragraph in paragraphs[key]:
            texts = [*paragraph.sentences, *(question[0] for question in paragraph.questions)]
            for token in WORD.findall(normalize(" ".join(texts))):
                if not any(letter.isdigit() for letter in token) and len(token) > 1:
                    (hindi if DEVANAGARI.search(token) else english)[token] += 1
    found = {word for word, count in english.items()
             if count >= LEAST["english"] and word.isascii()}
    common = [word for word, count in hindi.items() if count >= LEAST["hindi"]]
    found.update(common)
    for word in common:
        for _ in range(SPELLINGS):
            found.update(WORD.findall(normalize(to_hinglish(word, rng))))
    return sorted(word for word in found if len(word) > 1)


if __name__ == "__main__":
    words = collect(load_all(data_root() / "Models" / "training_data"), random.Random(11))
    FILE.write_text("\n".join(words) + "\n", "utf-8", newline="\n")
    print(f"Saved {len(words):,} words in {FILE.name}")

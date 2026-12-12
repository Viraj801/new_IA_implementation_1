"""Turn a question and one passage into the numbers the model reads.

<question> ... <evidence> heading <heading> sentence <sentence> sentence <sentence> <answer>

Every token also gets a mark that says whether its word appears on the other side.
This lets a small model compare words across Hindi script, Hinglish and English
without having seen those words in training.
"""
import re
from dataclasses import dataclass

from ..ingestion.passages import sentences
from ..retrieval.words import _STOPWORDS, Word, normalize, words
from ..tokenizer import Tokenizer

COMMON, ABSENT, SOUND, EXACT, NUMBER, Q_ABSENT, Q_SOUND, Q_EXACT = range(8)
MAX_QUESTION = 60
CHUNK = re.compile(r"\s*\S+")


@dataclass
class Prompt:
    tokens: list[int]
    marks: list[int]
    sentences: list[str]   # sentences that fitted, in order
    positions: list[int]   # where each one ends in tokens


class _Side:
    """The words of one side, for matching."""
    def __init__(self, found: list[Word]):
        self.exact = {word.exact for word in found}
        self.sound = {word.sound for word in found if word.sound}

    def match(self, word: Word, results: tuple[int, int, int]) -> int:
        absent, sound, exact = results
        if word.exact in self.exact:
            return exact
        return sound if word.sound and word.sound in self.sound else absent


def build_prompt(tokenizer: Tokenizer, question: str, text: str, heading: str | None = None,
                 context: int = 320) -> Prompt:
    special = tokenizer.special
    question_side = _Side(words(question, drop_stopwords=True))
    evidence_side = _Side(words(f"{heading or ''}\n{text}", drop_stopwords=True))

    tokens, marks = [special["<question>"]], [COMMON]

    def add(part: str, side: _Side, results: tuple[int, int, int], numbers: bool):
        for token, mark in _encode(tokenizer, part, side, results, numbers):
            tokens.append(token)
            marks.append(mark)

    def add_special(name: str):
        tokens.append(special[name])
        marks.append(COMMON)

    add(question, evidence_side, (Q_ABSENT, Q_SOUND, Q_EXACT), False)
    del tokens[MAX_QUESTION:], marks[MAX_QUESTION:]
    add_special("<evidence>")
    if heading:
        start = len(tokens)
        add(heading, question_side, (ABSENT, SOUND, EXACT), True)
        del tokens[start + 30:], marks[start + 30:]
        add_special("<heading>")
    kept, positions = [], []
    for sentence in sentences(text):
        before = len(tokens)
        add(sentence, question_side, (ABSENT, SOUND, EXACT), True)
        if len(tokens) + 2 > context:
            del tokens[before:], marks[before:]
            break
        add_special("<sentence>")
        kept.append(sentence)
        positions.append(len(tokens) - 1)
    add_special("<answer>")
    return Prompt(tokens, marks, kept, positions)


def _encode(tokenizer: Tokenizer, text: str, side: _Side, results: tuple[int, int, int],
            numbers: bool):
    for chunk in CHUNK.findall(" " + text.strip()):
        found = words(chunk)
        mark = COMMON
        useful = [word for word in found if normalize(word.exact) not in _STOPWORDS]
        if useful:
            mark = max(side.match(word, results) for word in useful)
            if numbers and mark == results[0] and any(c.isdigit() for c in chunk):
                mark = NUMBER
        for token in tokenizer.encode(chunk):
            yield token, mark

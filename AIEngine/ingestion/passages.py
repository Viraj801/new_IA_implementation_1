"""Join text blocks into searchable passages without losing where they came from."""
import re
from dataclasses import dataclass, field

MAX_WORDS = 120
# A full stop ends a sentence only before a space, so "3.5" and "a.b" stay whole.
# The Hindi full stop has no other use, so it needs no space.
SENTENCE_END = re.compile(r"(?<=[.!?])[\"'”’)]*\s+|(?<=[।॥])\s*(?![\"'”’)।॥])")


@dataclass
class Block:
    text: str
    # Where it came from, for example {"page": 2} or {"sheet": "Staff", "row": 4}.
    location: dict = field(default_factory=dict)
    heading: str | None = None


def clean(text: str) -> str:
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f﻿￾￿\xad]", "", text)
    return re.sub(r"[^\S\n]+", " ", text).strip()


def sentences(text: str) -> list[str]:
    return [part.strip() for line in text.splitlines()
            for part in SENTENCE_END.split(line) if part.strip()]


def build_passages(blocks: list[Block]) -> list[dict]:
    """Pack blocks together, but never across a page, sheet row, slide or heading."""
    passages: list[dict] = []
    current, words, key = [], 0, None

    def finish():
        nonlocal current, words
        if current:
            block = key_block
            passage = {"text": "\n".join(current), **block.location}
            if block.heading:
                passage["heading"] = block.heading
            passages.append(passage)
        current, words = [], 0

    key_block = None
    for block in blocks:
        text = clean(block.text)
        if not text:
            continue
        block_key = (tuple(block.location.items()), block.heading)
        if block_key != key:
            finish()
            key, key_block = block_key, block
        for piece in _pieces(text):
            count = len(piece.split())
            if current and words + count > MAX_WORDS:
                finish()
            current.append(piece)
            words += count
    finish()
    return passages


def _pieces(text: str) -> list[str]:
    """Keep a block whole when it fits; otherwise split it between sentences."""
    if len(text.split()) <= MAX_WORDS:
        return [text]
    pieces, current = [], []
    for sentence in sentences(text):
        words = sentence.split()
        if current and len(current) + len(words) > MAX_WORDS:
            pieces.append(" ".join(current))
            current = []
        while len(words) > MAX_WORDS:  # one extremely long sentence
            pieces.append(" ".join(words[:MAX_WORDS]))
            words = words[MAX_WORDS:]
        current += words
    if current:
        pieces.append(" ".join(current))
    return pieces

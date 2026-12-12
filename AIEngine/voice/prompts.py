"""Choose the sentences that are most useful for a person to read aloud next."""
from collections import Counter

from ..config import NO_ANSWER
from ..ingestion.passages import sentences
from .speech_text import Spoken, spoken
from .store import VoiceStore

PROMPTS = 8
LONGEST = 12  # words
STARTERS = [NO_ANSWER, *"""
one, two, three, four, five, six, seven, eight, nine, ten
eleven, twelve, thirteen, fourteen, fifteen, sixteen, seventeen, eighteen, nineteen
twenty, thirty, forty, fifty, sixty, seventy, eighty, ninety
zero, hundred, thousand, lakh, crore, point, percent, rupees
Monday, Tuesday, Wednesday, Thursday, Friday, Saturday, Sunday
January, February, March, April, May, June
July, August, September, October, November, December
शून्य, एक, दो, तीन, चार, पाँच, छह, सात, आठ, नौ, दस
ग्यारह, बारह, पंद्रह, बीस, पच्चीस, तीस, पचास, सौ, हज़ार, लाख
सोमवार, मंगलवार, बुधवार, गुरुवार, शुक्रवार, शनिवार, रविवार
""".strip().splitlines()]


def suggest(voices: VoiceStore, user: int, passages: list[dict]) -> dict:
    """Sentences to read, and how much of the knowledge this voice can already speak."""
    wanted: dict[str, list[Spoken]] = {}
    for passage in passages:
        for sentence in sentences(passage["text"]):
            speech = spoken(sentence)
            if speech.words and not speech.unknown:
                wanted.setdefault(speech.text(), speech.words)
    lacking: dict[str, list[Spoken]] = {}
    needs: Counter[str] = Counter()
    for text, words in wanted.items():
        missing = set(voices.plan(user, words)[1])
        if missing:
            lacking[text] = words
            needs.update({word.key for word in words if word.show in missing})

    prompts = []
    while lacking and len(prompts) < PROMPTS and needs:
        # The part of a sentence that teaches the most needed words for the effort of reading it.
        score, part = max(((sum(needs[key] for key in {w.key for w in part}) / (len(part) + 3),
                            part) for words in lacking.values() for part in _parts(words)),
                          key=lambda item: item[0])
        if not score:
            break
        prompts.append(_text(part))
        for word in part:
            needs.pop(word.key, None)
    starters = [text for text in STARTERS if voices.plan(user, spoken(text).words)[1]]
    return {"prompts": prompts, "starters": starters,
            "total": len(wanted), "ready": len(wanted) - len(lacking)}


def _parts(words: list[Spoken]) -> list[list[Spoken]]:
    return [words[start:start + LONGEST] for start in range(0, len(words), LONGEST)]


def _text(words: list[Spoken]) -> str:
    return " ".join(word.show + ("," if word.pause and number < len(words) - 1 else "")
                    for number, word in enumerate(words))

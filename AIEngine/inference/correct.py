"""Correct the spelling and simple grammar of a question before the search.

A word changes only when it is unknown and one word of the approved files is clearly the
closest. Known words come from the files and from known_words.txt, a list made from our own
training text. The person always sees the corrected question and can ask exactly as typed.
Answers are never corrected.
"""
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

from ..retrieval.search import file_label
from ..retrieval.words import DEVANAGARI, STOPWORDS, WORD, normalize, words

SHORTEST = 4        # shorter words have too many neighbours
LONG = 8            # from this length two mistakes are allowed
SHORTEST_NAME = 5   # for words that are only in the files, such as names

MISTAKES = {
    "wat": "what", "waht": "what", "whta": "what", "wht": "what", "wich": "which",
    "whcih": "which", "wen": "when", "whn": "when", "wher": "where", "whre": "where",
    "hwo": "how", "hom": "how", "u": "you", "ur": "your", "r": "are", "abt": "about",
    "abot": "about", "abut": "about", "teh": "the", "hte": "the", "pls": "please",
    "plz": "please", "thier": "their", "recieve": "receive", "recieved": "received",
    "whats": "what is", "wheres": "where is", "whos": "who is", "hows": "how is",
    "whens": "when is", "dont": "don't", "doesnt": "doesn't", "cant": "can't",
    "kia": "kya", "kyaa": "kya", "kitane": "kitne", "kitana": "kitna", "kitani": "kitni",
    "kese": "kaise", "nhi": "nahi", "kahn": "kahan",
}
HINGLISH = set("""hai hain kya kab kahan kaise kaisa kaisi kitna kitni kitne kaun kaunsa kis ka ki ke
ko se mein aur nahi batao hota hoti hote milta milti milte kyu kyun kyon tha thi wala wale""".split())
ASKING = set("""what when where who whom whose which why how is are was were do does did can could
will would should may""".split())
ASKING_HINDI = set("""kya kab kahan kaise kaisa kaisi kitna kitni kitne kaun kaunsa kis kyu kyun kyon
क्या कब कहाँ कहां कैसे कैसा कैसी कितना कितनी कितने कौन किस किसे किसको किसने क्यों""".split())

COUNTED = """days hours weeks months years minutes people employees students workers members rooms
times holidays files pages books seats kilometres kilograms""".split()
MEASURED = "money time salary water work information experience electricity".split()
VERBS = "open close start begin end work cost live arrive leave".split()
HELPING = "is are was were do does did can could will would should may has have the".split()
NOT_PLURAL = set("""news maths mathematics physics economics process address business status access
gas bus this his its yes less class pass express campus bonus analysis series always""".split())


def _any(items) -> str:
    return "|".join(sorted(items, key=len, reverse=True))


THING = rf"((?:(?:the|my|your|our) )?(?!(?:{_any(HELPING)})\b)\w+)"
GRAMMAR = [(re.compile(pattern, re.IGNORECASE), replacement) for pattern, replacement in (
    (r"\b(the|is|are|a|an|of|to|in|for|what|how|when|where|do|does|my) \1\b", r"\1"),
    (rf"\bhow much (?=(?:{_any(COUNTED)})\b)", "how many "),
    (rf"\bhow many (?=(?:{_any(MEASURED)})\b|(?:do|does|is)\b.* cost\b)", "how much "),
    (rf"^(when|where|what time|how much) {THING} ({_any(VERBS)})s?(?=\W*$)", r"\1 does \2 \3"),
    (rf"\b(does|did) ([\w ]{{1,40}}?) ({_any(VERBS)})s\b", r"\1 \2 \3"),
    (r"\ba (?=(?:hour|honest)|(?!one\b|once\b|uni|use|usu|eu)[aeiou]\w{2})", "an "),
    (r"\ban (?=(?:one\b|uni|use|usu|eu)|[b-df-gj-np-tv-z][a-z]*[aeiouy])", "a "),
    (r"\bi\b", "I"),
)]
# "what is the timings": only when the last word is clearly what the question is about.
ONE_FOR_MANY = re.compile(r"^(what|where|when) is ((?:the |my |your )?(?:\w+ ){0,2}?)(\w+s)(?=\W*$| of\b)",
                          re.IGNORECASE)


@lru_cache(maxsize=1)
def known_words() -> frozenset[str]:
    return frozenset(Path(__file__).with_name("known_words.txt").read_text("utf-8").split())


class Corrector:
    """Knows the words of one knowledge space."""

    def __init__(self, passages: list[dict], synonyms: list[list[str]] = ()):
        self.passages, self.synonyms = passages, synonyms
        texts = [f"{file_label(p)} {p.get('heading', '')} {p['text']}" for p in passages]
        texts += [phrase for group in synonyms for phrase in group]
        written = Counter(token for text in texts for token in WORD.findall(text))
        self.counts: Counter = Counter()
        self.shown: dict[str, str] = {}  # "viraj" is shown as "Viraj"
        for token, count in written.most_common():
            word = normalize(token)
            self.counts[word] += count
            self.shown.setdefault(word, _as_shown(token, word))
        self._stems = {found.exact for word in self.counts for found in words(word)}
        self._by_letter: dict[str, list[str]] = {}
        for word in self.counts:
            if len(word) >= SHORTEST and not any(letter.isdigit() for letter in word):
                self._by_letter.setdefault(word[0], []).append(word)

    def correct(self, question: str) -> str | None:
        """The corrected question, or None when there was nothing to correct."""
        spelled = WORD.sub(lambda match: self._word(match[0]), question)
        tokens = [normalize(token) for token in WORD.findall(spelled)]
        is_english = not set(tokens) & HINGLISH and not DEVANAGARI.search(spelled)
        if is_english:
            for pattern, replacement in GRAMMAR:
                spelled = pattern.sub(replacement, spelled)
            spelled = ONE_FOR_MANY.sub(self._many, spelled)
        if _plain(spelled) == _plain(question):
            return None
        return _finish(spelled, tokens)

    def _word(self, token: str) -> str:
        word = normalize(token)
        if word in self.counts:
            return self.shown[word] if token == word else token
        if word in MISTAKES:
            return MISTAKES[word]
        if len(word) < SHORTEST or any(letter.isdigit() for letter in word) \
                or word in known_words() or word in STOPWORDS \
                or any(found.exact in self._stems for found in words(word)):
            return token
        best = self._closest(word)
        return self.shown[best] if best else token

    def _closest(self, word: str) -> str | None:
        allowed = 2 if len(word) >= LONG else 1
        found: dict[int, list[str]] = {}
        for other in self._by_letter.get(word[0], ()):
            if abs(len(other) - len(word)) > allowed or _ending_only(word, other):
                continue
            if other not in known_words() and not _slip(word, other):
                continue  # "Virat" is another person, not a wrongly spelled "Viraj"
            steps = distance(word, other, allowed)
            if steps <= allowed:
                found.setdefault(steps, []).append(other)
        if not found:
            return None
        closest = found[min(found)]
        if len({words(other)[0].exact for other in closest}) > 1:
            return None  # two different words are equally close, so do not guess
        return max(closest, key=lambda other: (self.counts[other], other))

    def _many(self, match) -> str:
        last = match[3].lower()
        single = words(last)[0].exact
        if last in NOT_PLURAL or single == last or single not in known_words():
            return match[0]
        return f"{match[1]} are {match[2]}{match[3]}"


def _as_shown(token: str, word: str) -> str:
    """SQL stays SQL, VIRAJ becomes Viraj, and Membership or PAY become ordinary words."""
    if len(word) == 1 or word in STOPWORDS or word in known_words() or not token[:1].isupper():
        return word
    return token if token.isupper() and len(token) < SHORTEST_NAME else word.capitalize()


def distance(first: str, second: str, most: int) -> int:
    """Letters added, left out, replaced or swapped. Stops counting above `most`."""
    before, row = None, list(range(len(second) + 1))
    for i, a in enumerate(first, 1):
        before, above, row = row, before, [i]
        for j, b in enumerate(second, 1):
            value = min(before[j] + 1, row[j - 1] + 1, before[j - 1] + (a != b))
            if above and j > 1 and a == second[j - 2] and first[i - 2] == b:
                value = min(value, above[j - 2] + 1)
            row.append(value)
        if min(row) > most:
            return most + 1
    return row[-1]


def _slip(typed: str, name: str) -> bool:
    """For names: letters swapped, doubled or left out in the middle, but none replaced."""
    if min(len(typed), len(name)) < SHORTEST_NAME:
        return False
    if len(typed) == len(name):
        return sorted(typed) == sorted(name)
    if typed[-1] != name[-1]:
        return False
    short, long = sorted((typed, name), key=len)
    letters = iter(long)
    return all(letter in letters for letter in short)


def _ending_only(first: str, second: str) -> bool:
    """"khulta" and "khulti" are two correct forms of one word."""
    vowels = "aeiouyािीुूेैोौंँ"
    return first.rstrip(vowels) == second.rstrip(vowels)


def _plain(text: str) -> str:
    return " ".join(text.split()).strip(" ?.!").lower()


def _finish(text: str, tokens: list[str]) -> str:
    """Capital letter at the start, and a question mark after a question."""
    text = " ".join(text.split())
    asks = bool(tokens) and (tokens[0] in ASKING or bool(set(tokens) & ASKING_HINDI))
    if asks and text[-1:] not in "?.!।":
        text += "?"
    return text[:1].upper() + text[1:]

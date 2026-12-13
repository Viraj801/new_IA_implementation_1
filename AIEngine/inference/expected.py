"""Questions that people are likely to ask about the approved files, with prepared answers.

Simple rules make questions from headings, tables and sentences. Our own model then answers
each one, and a question is kept only if the answer is the text the question was made from.
So every question shown to people is one the bot is known to answer.

The prepared answers are for the administrator. A pressed question is asked again, so people
never see an old answer.
"""
import json
import re
import threading
import traceback
import uuid
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import zip_longest
from pathlib import Path

from ..errors import ReadError
from ..ingestion.passages import sentences
from ..retrieval.words import DEVANAGARI, STOPWORDS, WORD, normalize, words
from ..windows import replace
from .answer import Answer, Answerer
from .correct import HINGLISH, known_words
from .topics import is_question, is_taught

PER_PASSAGE = 2
MOST_TRIED = 300
MOST_KEPT = 120
MOST_ADDED = 100
RELATED = 3
SHORTEST, LONGEST = 3, 14  # words in a question

NUMBER = r"\d[\d,.:/]*"
DAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
MONTHS = """january february march april may june july august september october november
december""".split()
YEAR = r"(?<!\d)(?:1\d{3}|20\d\d)(?!\d)"
TIME = rf"(?:{NUMBER}|noon|midnight|{'|'.join(DAYS)}|{'|'.join(MONTHS)})"
# Not "it", "they" or "this": alone they do not say what the question is about.
THING = (r"((?!(?:it|they|this|that|these|those|he|she|we|you|i|there|if|when|after|before|in|on|"
         r"at|for|all|only|no|not|please|and|but|or)\b)[^\W\d_]"
         r"(?:(?! (?:is|are|and|or|must|can|may|will|has|have|who|that|which)\b)[\w'’\- ]){0,50}?)")
ENGLISH = [(re.compile(pattern, re.IGNORECASE), question) for pattern, question in (
    (rf"^{THING} (opens?|closes?|starts?|begins?|ends?) (?:at|on|from|by) .*?{TIME}",
     "When {do} {0} {1:base}?"),
    (rf"^{THING} (costs?) (?:only |about )?{NUMBER}", "How much {do} {0} cost?"),
    (rf"^{THING} (gets?|receives?) (?:up to )?{NUMBER} (?:percent )?(\w+)(?! of \d)",
     "How many {2} {do} {0} {1:base}?"),
    (rf"^{THING} must be (\w+) (?:within|before|by|after|at|on) .*?{TIME}", "When must {0} be {1}?"),
    (rf"^{THING} (is|are) (\w+(?:ed|en|ready|open|closed|due|paid|held|sent|made)|open|due) "
     rf"(?:\w+ ){{0,2}}?(?:from|at|on|by|between|before|after|until|within|every) .*?{TIME}",
     "When {1} {0} {2}?"),
    (rf"^{THING} (was|were) (\w+ed|born|built|made|held|begun) (?:[\w ]+ )?(?:in|on) (?:\w+ )?{YEAR}",
     "When {1} {0} {2}?"),
    (rf"^{THING} (is|are) (?:not )?allowed( to [\w ]{{2,30}}?)?(?= (?:in|on|at|only|from)\b|[.,]|$)",
     "{1:title} {0} allowed{2}?"),
    (rf"^{THING} (is|are) (?:about |only |up to )?{NUMBER}", "What {1} {0}?"),
    (rf"^{THING} (is|are) (?:an?|the) ", "What {1} {0}?"),
)]

# Hindi and Hinglish keep the order of the words: only the fact becomes a question word.
UNITS = {
    "बजे": "कितने", "रुपये": "कितने", "रुपए": "कितने", "दिन": "कितने", "दिनों": "कितने",
    "घंटे": "कितने", "मिनट": "कितने", "महीने": "कितने", "साल": "कितने", "वर्ष": "कितने",
    "प्रतिशत": "कितने", "लोग": "कितने", "किलो": "कितने", "छुट्टियाँ": "कितनी",
    "छुट्टियां": "कितनी", "यूनिट": "कितनी", "किताबें": "कितनी", "तारीख": "कौन सी", "नंबर": "किस",
    "baje": "kitne", "rupaye": "kitne", "rupaya": "kitne", "rupay": "kitne", "rupees": "kitne",
    "din": "kitne", "dino": "kitne", "ghante": "kitne", "minute": "kitne", "mahine": "kitne",
    "saal": "kitne", "percent": "kitne", "pratishat": "kitne", "log": "kitne", "kilo": "kitne",
    "chuttiyan": "kitni", "chhuttiyan": "kitni", "tarikh": "kaun si", "number": "kis",
}
AMOUNT = re.compile(rf"(?:(?:सुबह|दोपहर|शाम|रात|केवल|subah|dopahar|shaam|sham|raat|sirf) )?"
                    rf"{NUMBER}(?: (?:से|और|या|se|aur|ya|-|–) {NUMBER})? "
                    rf"({'|'.join(map(re.escape, UNITS))})(?![\wऀ-ॿ])", re.IGNORECASE)
HINDI_DAY = "(?:सोम|मंगल|बुध|गुरु|शुक्र|शनि|रवि)वार"
WEEKDAY = re.compile(rf"(?:हर )?{HINDI_DAY}(?: (?:और|या) {HINDI_DAY})*(?: को)?")
HINDI_YEAR = re.compile(rf"(?:(?:सन्?|वर्ष|साल|san|saal) )?{YEAR}(?: ई\.?)? (में|mein|me)(?![\wऀ-ॿ])")
POINTING = set("""यह वह ये वे इस उस इसे उसे इसके उसके इसकी उन्होंने उन्हें इन्हें उनके उनका उनकी इनके इनका इनकी का की के को जन्म
ka ki ke ko yeh ye woh wo iska iski iske uska""".split())
HINDI_END = set("""है हैं था थी थे चाहिए होगा होगी करें दें hai hain tha thi the chahiye hoga hogi
karein karen""".split())
CLEAN = re.compile(r"[\w\sऀ-ॿ'’,.?:@/&+-]+")  # scanned pages often contain other signs
KNOWN = 0.75  # part of a question that must be ordinary words, numbers or names
PAIR = re.compile(r"^([^\W\d_][^:;.?!]{1,40}): (\S.*)$")


@dataclass(frozen=True)
class Idea:
    """A question, and the text its answer must come from."""
    question: str
    passage: dict
    text: str | None  # None: a topic, which gets the whole section


@dataclass
class Prepared:
    question: str
    answer: Answer
    added: bool = False


# ---- Making questions ----

def ideas(passages: list[dict]) -> Iterator[Idea]:
    """Topics and facts in turn. Every passage gets one question before any gets a second."""
    seen: set[str] = set()

    def new(idea: Idea) -> bool:
        key = normalize(idea.question)
        return not (key in seen or seen.add(key))

    documents: dict[tuple, list[list[Idea]]] = {}
    for passage in passages:
        documents.setdefault((passage["bundleId"], passage["documentId"]), []).append(
            [idea for idea in _facts(passage) if readable(idea.question)])
    facts = [[found[turn] for turn in range(PER_PASSAGE) for found in each if len(found) > turn]
             for each in documents.values()]
    topics: dict[tuple, list[Idea]] = {}
    for idea in _topics(passages):
        if readable(idea.question):
            topics.setdefault((idea.passage["bundleId"], idea.passage["documentId"]), []).append(idea)
    for pair in zip_longest(_in_turn(topics.values()), _in_turn(facts)):
        yield from (idea for idea in pair if idea and new(idea))


def _in_turn(files) -> Iterator[Idea]:
    """One from each file, then the next, so a large book does not push out the others."""
    for group in zip_longest(*files):
        yield from (idea for idea in group if idea)


def readable(question: str) -> bool:
    """No damaged text: badly scanned pages must not become questions."""
    if not CLEAN.fullmatch(question):
        return False
    tokens = [token for token in WORD.findall(question) if not token[0].isdigit()]
    if any(len(token) == 1 and token.lower() not in ("a", "व") for token in tokens):
        return False
    if any(DEVANAGARI.search(t) for t in tokens) and any(t.isascii() for t in tokens):
        return False
    good = sum(token[:1].isupper() or _is_known(token) for token in tokens)
    return good >= KNOWN * len(tokens)


def _is_known(token: str) -> bool:
    return normalize(token) in known_words() or normalize(token) in STOPWORDS \
        or words(token)[0].exact in known_words()


def _topics(passages: list[dict]) -> Iterator[Idea]:
    headings = Counter()
    first: dict[tuple, dict] = {}
    for passage in passages:
        heading = passage.get("heading")
        place = (passage["bundleId"], passage["documentId"], heading)
        if heading and place not in first:
            first[place] = passage
            headings[normalize(heading)] += 1
    files: dict[tuple, dict] = {}
    for passage in passages:
        files.setdefault((passage["bundleId"], passage["documentId"]), passage)
    for passage in files.values():
        if is_taught(passage):
            continue
        name = passage["title"].replace("_", " ")
        yield Idea(f"{name}: पूरी जानकारी" if DEVANAGARI.search(name) else f"Tell me about {re.sub(r'^about ', '', name, flags=re.IGNORECASE)}",
                   passage, None)
    for (_, _, heading), passage in first.items():
        name = " ".join(heading.split()).strip(" :.-–")
        if is_question(name) or is_taught(passage):  # the file itself gives the question
            yield Idea(name, passage, None)
            continue
        if not words(name, drop_stopwords=True) or len(name.split()) > 8:
            continue
        if name.isupper() and len(name) > 4:
            name = name.capitalize()
        if headings[normalize(heading)] > 1:
            name = f"{name}, {passage['title']}"
        yield Idea(f"{name}: पूरी जानकारी" if DEVANAGARI.search(name)
                   else f"Tell me about {name[:1].lower() + name[1:] if _is_plain(name) else name}",
                   passage, None)


def _facts(passage: dict) -> Iterator[Idea]:
    for line in passage["text"].splitlines():
        cells = [PAIR.match(cell.strip()) for cell in line.split("; ")]
        if all(cells):
            yield from (Idea(question, passage, line) for question in _from_row(cells))
            continue
        for sentence in sentences(line):
            question = from_sentence(sentence)
            if question:
                yield Idea(question, passage, sentence)


def _from_row(cells: list[re.Match]) -> Iterator[str]:
    """"Name: Asha; Phone: 98" gives "What is the phone of Asha?"."""
    if len(cells) == 1:
        # A Hindi line such as "जन्म: 1910" does not say whose, so it gives no question.
        if not DEVANAGARI.search(cells[0][1]):
            yield f"What is the {_small(cells[0][1])}?"
        return
    for cell in cells[1:]:
        if DEVANAGARI.search(cells[0][2] + cell[1]):
            yield f"{cells[0][2]} का {cell[1]} क्या है?"
        else:
            yield f"What is the {_small(cell[1])} of {cells[0][2]}?"


def from_sentence(sentence: str) -> str | None:
    sentence = " ".join(sentence.split()).strip()
    tokens = [normalize(token) for token in WORD.findall(sentence)]
    if not tokens or tokens[0] in POINTING or sentence.endswith("?"):
        return None
    if DEVANAGARI.search(sentence) or tokens[-1] in HINDI_END \
            or len(set(tokens) & HINGLISH) >= 2:
        question = _from_hindi(sentence)
    else:
        question = _from_english(sentence)
    return question if question and SHORTEST <= len(question.split()) <= LONGEST else None


def _from_english(sentence: str) -> str | None:
    for pattern, question in ENGLISH:
        match = pattern.match(sentence)
        if match is None:
            continue
        thing = _small(match[1])
        many = _is_plural(thing)
        values = [thing] + [part or "" for part in match.groups()[1:]]
        result = question.replace("{do}", "do" if many else "does")
        for number, value in enumerate(values):
            result = result.replace(f"{{{number}:base}}", value.removesuffix("s")) \
                .replace(f"{{{number}:title}}", value.capitalize()).replace(f"{{{number}}}", value)
        return result
    return None


def _from_hindi(sentence: str) -> str | None:
    """Only the first part of "… खुलता है और … बंद होता है", so that one fact is asked."""
    body = sentence.rstrip(" ।.!")
    for part in (re.split(r"(?<=है) और |(?<=हैं) और |(?<=hai) aur |(?<=hain) aur |, ", body)[0], body):
        asked, count = AMOUNT.subn(lambda match: f"{UNITS[match[1].lower()]} {match[1]}", part, 1)
        if not count:
            asked, count = HINDI_YEAR.subn(
                lambda match: "किस वर्ष में" if match[1] == "में" else f"kis saal {match[1]}", part, 1)
        if not count:
            asked, count = WEEKDAY.subn("किस दिन", part, 1)
        if count and not re.search(NUMBER, asked) and normalize(asked.split()[-1]) in HINDI_END:
            return f"{asked}?"
    return None


def _small(thing: str) -> str:
    """"The gym" inside a question is "the gym", but names keep their capital letter."""
    first, _, rest = thing.strip().partition(" ")
    if first.lower() in ("the", "a", "an", "my", "our", "each", "every") or _is_plain(first):
        first = first.lower()
    return f"{first} {rest}".strip()


def _is_plain(text: str) -> bool:
    """An ordinary word, not a name or a short form such as SQL."""
    first = text.split()[0]
    return first[1:] == first[1:].lower() and _is_known(first)


def _is_plural(thing: str) -> bool:
    last = re.split(r" (?:of|for|in|on|at|above|below|under|with|from) ", thing)[0].split()[-1].lower()
    return last in ("people", "children", "men", "women") \
        or last.endswith("s") and words(last)[0].exact != last


# ---- Preparing answers ----

def prepare(answerer: Answerer, space: str, passages: list[dict]) -> Iterator[Prepared]:
    """Let the model answer each question, and keep those it answers from the right place."""
    tried = kept = 0
    for idea in ideas(passages):
        if tried == MOST_TRIED or kept == MOST_KEPT:
            return
        tried += 1
        answer = answerer.ask(space, idea.question, as_typed=True)
        if _is_right(answer, idea):
            kept += 1
            yield Prepared(idea.question, answer)


def _is_right(answer: Answer, idea: Idea) -> bool:
    if not answer.answered or answer.conflict:
        return False
    place = answer.sources[0]
    if any(place.get(key) != idea.passage.get(key) for key in ("bundleId", "documentId")):
        return False
    if idea.text is None:
        return idea.passage["text"] in answer.text
    return " ".join(answer.text.split()) == " ".join(idea.text.split())


@dataclass
class _Space:
    passages: list[dict]
    version: str
    items: list[Prepared] = field(default_factory=list)
    added: dict[str, Answer] = field(default_factory=dict)
    ready: bool = False


class ExpectedQuestions:
    """Prepares each space in the background when it is first needed, and again after a change.

    Prepared answers stay in memory only, so nothing remains of knowledge that was deleted.
    What the administrator hid or added is kept in Conversations/questions.json.
    """

    def __init__(self, root: Path, answerer):
        self.path = Path(root) / "Conversations" / "questions.json"
        self._answerer = answerer       # a function: the active model can change
        self._spaces: dict[str, _Space] = {}
        self._lock = threading.Lock()
        self._one_at_a_time = threading.Lock()

    def look(self, space: str) -> tuple[bool, list[Prepared]]:
        """Whether everything is ready, and the questions ready so far, also hidden ones."""
        answerer = self._answerer()
        passages = answerer.engine.passages(space)
        with self._lock:
            state = self._spaces.get(space)
            if state is None or state.passages is not passages \
                    or state.version != answerer.checkpoint.version:
                state = self._spaces[space] = _Space(passages, answerer.checkpoint.version)
                threading.Thread(target=self._prepare, args=(answerer, space, state),
                                 daemon=True).start()
            items = list(state.items)
        mine = self._choices(space)["added"]
        for question in mine:
            if question not in state.added:
                state.added[question] = answerer.ask(space, question, as_typed=True)
        return state.ready, [Prepared(question, state.added[question], True) for question in mine] \
            + [item for item in items if item.question not in mine]

    def shown(self, space: str) -> tuple[bool, list[str]]:
        """For everyone: no hidden questions, and none without an answer."""
        ready, items = self.look(space)
        hidden = set(self._choices(space)["hidden"])
        return ready, list(dict.fromkeys(item.question for item in items
                                         if item.answer.answered and item.question not in hidden))

    def related(self, space: str, question: str) -> list[str]:
        """Questions that share words with a refused one. Never waits for the preparation."""
        with self._lock:
            state = self._spaces.get(space)
            items = list(state.items) if state else []
        hidden = set(self._choices(space)["hidden"])
        asked = _forms(question)
        scores = {item.question: len(asked & _forms(item.question)) for item in items
                  if item.question not in hidden and normalize(item.question) != normalize(question)}
        best = sorted((name for name in scores if scores[name]), key=lambda name: -scores[name])
        return best[:RELATED]

    def hidden(self, space: str) -> list[str]:
        return self._choices(space)["hidden"]

    def change(self, space: str, question: str, action: str) -> None:
        question = " ".join(question.split())
        if not words(question):
            raise ReadError("Type a question.")
        with self._lock:
            saved = self._read()
            choices = {"hidden": [], "added": [], **saved.get(space, {})}
            name, keep = {"hide": ("hidden", True), "show": ("hidden", False),
                          "add": ("added", True), "remove": ("added", False)}[action]
            rest = [other for other in choices[name] if other != question]
            if keep and len(rest) >= MOST_ADDED and name == "added":
                raise ReadError(f"At most {MOST_ADDED} questions can be added.")
            choices[name] = rest + [question] if keep else rest
            saved[space] = choices
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_name(f"{self.path.name}.{uuid.uuid4().hex}.tmp")
            temporary.write_text(json.dumps(saved, ensure_ascii=False, indent=1), "utf-8")
            replace(temporary, self.path)

    def _prepare(self, answerer: Answerer, space: str, state: _Space) -> None:
        try:
            with self._one_at_a_time:  # people asking questions need the processor too
                for item in prepare(answerer, space, state.passages):
                    if self._spaces.get(space) is not state:
                        return  # the files changed meanwhile
                    with self._lock:
                        state.items.append(item)
        except Exception:  # asking still works, so show what was ready before the problem
            traceback.print_exc()
        state.ready = True

    def _choices(self, space: str) -> dict[str, list[str]]:
        return {"hidden": [], "added": [], **self._read().get(space, {})}

    def _read(self) -> dict:
        return json.loads(self.path.read_text("utf-8")) if self.path.exists() else {}


def _forms(text: str) -> set[str]:
    return {form for word in words(text, drop_stopwords=True) for form in {word.exact, word.sound}
            if form}

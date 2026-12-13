"""Find the section of a file that a topic asks for.

People type topics such as "technical skills" or "about viraj" as often as questions.
One sentence is a poor answer to a topic, so the whole section under a matching heading
is used. Questions that need one fact, such as "when" or "how many", are left alone.
"""
from dataclasses import dataclass

from ..retrieval.search import file_label
from ..retrieval.words import WORD, Word, normalize, words

# These ask for one fact, so a whole section would be the wrong kind of answer.
ONE_FACT = {normalize(word) for word in """
when where why how many much which kab kahan kahaan kaise kaisa kaisi kyu kyun kyon kitna kitni
kitne कब कहाँ कहां कैसे कैसा कैसी क्यों कितना कितनी कितने
""".split()}
YES_OR_NO = set("is are was were do does did can may should will".split())
OPEN = {normalize(word) for word in "what who whose whom kya kaun kon क्या कौन".split()}
# Words about the request itself, not about the topic.
REQUEST = {word.exact for word in words("""
detail details detailed explain describe description information info full complete all show list
give more know jankari jaankari vistar samjhao samjhaiye dikhao poora puri sab sabhi
जानकारी विस्तार समझाओ समझाइए दिखाओ पूरा पूरी सब सभी
""")}
ENOUGH = 2 / 3       # part of a topic that the heading must contain
MOST_WORDS = 250     # a longer section is cut between passages
SHORT_START = 40     # a file that begins with fewer words also shows its next section


@dataclass
class Section:
    heading: str
    passages: list[dict]
    cut: bool = False

    @property
    def text(self) -> str:
        """Headings above their text, as in the file."""
        parts, above = [], None
        for passage in self.passages:
            heading = passage.get("heading")
            if heading and heading != above and heading != passage["text"] \
                    and not is_question(heading):
                parts.append(heading)
            above = heading
            parts.append(passage["text"])
        return "\n".join(parts) + ("\n…" if self.cut else "")


def find_sections(question: str, passages: list[dict]) -> list[Section]:
    """The sections that match best. Empty when this is not a topic or nothing matches."""
    if exact := _written_question(question, passages):
        return exact
    asked = {normalize(token) for token in WORD.findall(normalize(question))}
    open_question = bool(asked & OPEN)
    if asked & ONE_FACT or asked & YES_OR_NO and not open_question:
        return []
    topic = [word for word in dict.fromkeys(words(question, drop_stopwords=True))
             if word.exact not in REQUEST]
    if not topic:
        return []
    needed = 1.0 if open_question else ENOUGH
    best, found = (0.0, 0.0), []
    for document in _documents(passages):
        # A taught answer is named after its question, which does not name a whole file.
        name = [] if is_taught(document[0]) else words(file_label(document[0]))
        rest = [word for word in topic if not _among(word, name)]
        groups = _group(document)
        if not rest:  # only the file was named, so show how it begins
            options = [((1.0, 1.0), 0)]
        else:
            options = []
            for place, group in enumerate(groups):
                heading = words(group[0].get("heading") or "", drop_stopwords=True)
                hits = [word for word in rest if _among(word, heading)]
                if hits and len(hits) / len(rest) >= needed:
                    # "skills" fits "Skills" better than "Skills of the trainers".
                    options.append(((len(hits) / len(rest), len(hits) / len(heading)), place))
        for score, place in options:
            if score > best:
                best, found = score, []
            if score == best:
                found.append(_section(groups, place))
    return found


def is_question(heading: str) -> bool:
    return heading.rstrip().endswith("?")


def is_taught(passage: dict) -> bool:
    """One question with its answer, see DraftStore.teach."""
    return passage.get("heading") == passage["title"]


def _written_question(question: str, passages: list[dict]) -> list[Section]:
    """A heading that is this very question, as in a list of questions or a taught answer."""
    def key(text: str) -> list[str]:
        return [word.sound or word.exact for word in words(text)]
    asked, found = key(question), []
    for document in _documents(passages) if asked else ():
        groups = _group(document)
        for place, group in enumerate(groups):
            if key(group[0].get("heading") or "") == asked:
                found.append(_section(groups, place))
    return found


def _documents(passages: list[dict]) -> list[list[dict]]:
    documents: dict[tuple, list[dict]] = {}
    for passage in passages:
        documents.setdefault((passage["bundleId"], passage["documentId"]), []).append(passage)
    return list(documents.values())


def _group(document: list[dict]) -> list[list[dict]]:
    """Neighbouring passages under the same heading belong together."""
    groups: list[list[dict]] = []
    for passage in document:
        if groups and passage.get("heading") == groups[-1][0].get("heading"):
            groups[-1].append(passage)
        else:
            groups.append([passage])
    return groups


def _section(groups: list[list[dict]], place: int) -> Section:
    chosen = list(groups[place])
    if place == 0 and len(groups) > 1 and _length(chosen) < SHORT_START:
        chosen += groups[1]  # a name and an address alone say little
    kept = chosen[:1]
    for passage in chosen[1:]:
        if _length(kept) + _length([passage]) > MOST_WORDS:
            break
        kept.append(passage)
    return Section(chosen[0].get("heading") or "", kept, len(kept) < len(chosen))


def _length(passages: list[dict]) -> int:
    return sum(len(passage["text"].split()) for passage in passages)


def _among(word: Word, others: list[Word]) -> bool:
    return any(word.exact == other.exact or word.sound and word.sound == other.sound
               for other in others)

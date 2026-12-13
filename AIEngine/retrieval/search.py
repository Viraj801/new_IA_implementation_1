"""Search the active bundles of one knowledge space.

The saved index is only a cache. It records which bundle versions it was built from
and is rebuilt whenever those change, so deleted knowledge cannot be found.
"""
import json
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path

from ..bundles import BundleError, KnowledgeStore, read_bundle, read_extracted
from ..bundles.format import SPACE_ID, require_id
from ..windows import replace
from .bm25 import Bm25
from .words import Word, words

INDEX_VERSION = 2
SYNONYM_WEIGHT = 0.8


@dataclass(frozen=True)
class Result:
    passage: dict       # text, source and place in the file
    score: float
    coverage: float     # how much of the question the passage mentions, 0 to 1
    missing: list[str]  # question words the passage does not mention


class SearchEngine:
    def __init__(self, store: KnowledgeStore):
        self.store = store
        self.folder = store.root / "SearchIndex" / "active_index"
        self.folder.mkdir(exist_ok=True)
        self.synonyms_path = store.knowledge / "synonyms.json"
        self._loaded: dict[str, tuple[list, list[dict], Bm25]] = {}
        self._lock = threading.Lock()

    def search(self, space_id: str, question: str, limit: int = 5) -> list[Result]:
        passages, index = self._index(space_id)
        query = list(dict.fromkeys(words(question, drop_stopwords=True)))
        if not passages or not query:
            return []
        totals: dict[int, float] = {}
        matched: dict[int, set[int]] = {}
        alternatives = self._alternatives(space_id, query)
        importance = []
        for position, word in enumerate(query):
            best = index.word_scores(word)
            for phrase in alternatives[position]:
                for number, score in self._phrase_scores(index, phrase).items():
                    best[number] = max(best.get(number, 0.0), SYNONYM_WEIGHT * score)
            importance.append(index.rarity(len(best)))
            for number, score in best.items():
                totals[number] = totals.get(number, 0.0) + score
                matched.setdefault(number, set()).add(position)
        ranked = sorted(totals, key=lambda number: (-totals[number], number))[:limit]
        return [Result(passages[number], totals[number],
                       sum(importance[p] for p in matched[number]) / sum(importance),
                       [query[p].exact for p in range(len(query)) if p not in matched[number]])
                for number in ranked]

    def passages(self, space_id: str) -> list[dict]:
        return self._index(space_id)[0]

    def rebuild(self, space_id: str) -> int:
        with self._lock:
            return len(self._build(space_id, self._fingerprint(space_id))[1])

    # ---- Synonyms ----

    def synonyms(self, space_id: str) -> list[list[str]]:
        require_id(SPACE_ID, space_id, "knowledge space")
        if not self.synonyms_path.exists():
            return []
        return json.loads(self.synonyms_path.read_text("utf-8")).get(space_id, [])

    def set_synonyms(self, space_id: str, groups: list[list[str]]) -> None:
        """Each group lists words or phrases with the same meaning."""
        require_id(SPACE_ID, space_id, "knowledge space")
        if any(len(group) < 2 or not all(words(phrase) for phrase in group) for group in groups):
            raise BundleError("Each synonym group needs at least two words or phrases.")
        saved = json.loads(self.synonyms_path.read_text("utf-8")) \
            if self.synonyms_path.exists() else {}
        saved[space_id] = groups
        _write_json(self.synonyms_path, saved)

    def _alternatives(self, space_id: str, query: list[Word]) -> list[list[list[Word]]]:
        """For each question word, the phrases that mean the same."""
        result: list[list[list[Word]]] = [[] for _ in query]
        for group in self.synonyms(space_id):
            phrases = [words(phrase) for phrase in group]
            for phrase in phrases:
                positions = [next((i for i, word in enumerate(query) if _same(word, part)), None)
                             for part in phrase]
                if None not in positions:
                    for position in positions:
                        result[position] += [p for p in phrases if p is not phrase]
        return result

    @staticmethod
    def _phrase_scores(index: Bm25, phrase: list[Word]) -> dict[int, float]:
        """Passages containing every word of the phrase, with the average word score."""
        scores = [index.word_scores(word) for word in phrase]
        common = set(scores[0]).intersection(*scores[1:])
        return {number: sum(s[number] for s in scores) / len(scores) for number in common}

    # ---- Index ----

    def _fingerprint(self, space_id: str) -> list:
        return [INDEX_VERSION, [path.name for path in self.store.active_paths(space_id)]]

    def _index(self, space_id: str) -> tuple[list[dict], Bm25]:
        with self._lock:
            fingerprint = self._fingerprint(space_id)
            loaded = self._loaded.get(space_id)
            if loaded is None or loaded[0] != fingerprint:
                loaded = self._load(space_id, fingerprint) or self._build(space_id, fingerprint)
            return loaded[1], loaded[2]

    def _path(self, space_id: str) -> Path:
        return self.folder / f"space_{space_id}.json"

    def _load(self, space_id: str, fingerprint: list):
        try:
            saved = json.loads(self._path(space_id).read_text("utf-8"))
            ledger = self.store.ledger  # a changed index could put false text into answers
            if ledger and not ledger.seal_is_mine(_sealed(saved), saved["seal"]):
                return None
            if saved["fingerprint"] != fingerprint:
                return None
            return self._remember(space_id, fingerprint, saved["passages"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _build(self, space_id: str, fingerprint: list):
        passages = []
        for path in self.store.active_paths(space_id):
            info = read_bundle(path, self.store.limits)
            for document in info.documents:
                if document["processingStatus"] != "processed":
                    continue
                extracted = read_extracted(path, document["documentId"], self.store.limits)
                passages += [{**passage, "bundleId": info.bundle_id,
                              "bundleVersion": info.version,
                              "documentId": document["documentId"],
                              "fileName": document["fileName"], "number": number,
                              "title": info.metadata["title"]}
                             for number, passage in enumerate(extracted["passages"], 1)]
        saved = {"space": space_id, "fingerprint": fingerprint, "passages": passages}
        if self.store.ledger:
            saved["seal"] = self.store.ledger.seal(_sealed(saved))
        self.folder.mkdir(parents=True, exist_ok=True)  # it may have been deleted to start again
        _write_json(self._path(space_id), saved)
        return self._remember(space_id, fingerprint, passages)

    def _remember(self, space_id: str, fingerprint: list, passages: list[dict]):
        # Every part of "Viraj Resume" is about Viraj, even where the name is not repeated.
        index = Bm25([words(f"{file_label(p)}\n{p.get('heading', '')}\n{p['text']}")
                      for p in passages])
        self._loaded[space_id] = (fingerprint, passages, index)
        return self._loaded[space_id]


def file_label(passage: dict) -> str:
    """The title and file name, which say what the whole file is about."""
    return f"{passage['title']} {Path(passage['fileName']).stem}"


def _same(first: Word, second: Word) -> bool:
    return first.exact == second.exact or (first.sound is not None
                                           and first.sound == second.sound)


def _sealed(saved: dict) -> str:
    return json.dumps([saved["space"], saved["fingerprint"], saved["passages"]],
                      ensure_ascii=False)


def _write_json(path: Path, value) -> None:
    temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False), "utf-8")
    replace(temporary, path)

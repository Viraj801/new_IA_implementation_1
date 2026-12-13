"""Give the system the exam. Run: python -m AIEngine.evaluation.run exam

Files are taught through the same steps as real uploads, in a temporary folder.
"""
import argparse
import re
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from ..bundles import DocumentInput, KnowledgeStore
from ..config import Limits, data_root
from ..inference.answer import PASSAGES, Answerer
from ..ingestion import read_document
from ..ingestion.passages import sentences
from ..neural_network.checkpoint import ModelStore
from ..retrieval import SearchEngine
from ..retrieval.words import words

LANGUAGES = {"en": "English", "hi": "Hindi", "hl": "Hinglish"}


@dataclass
class Question:
    language: str
    wanted: str | None  # words the answer must contain; None = the files do not say
    text: str


def load(name: str) -> tuple[dict[str, str], list[Question]]:
    content = Path(__file__).with_name(f"{name}.txt").read_text("utf-8")
    files, questions = content.split("\n---\n")
    documents = {}
    for part in re.split(r"^# ", files, flags=re.MULTILINE)[1:]:
        title, _, body = part.partition("\n")
        documents[title.strip()] = body
    result = []
    for line in questions.strip().splitlines():
        language, wanted, text = (part.strip() for part in line.split("|"))
        result.append(Question(language, None if wanted == "-" else wanted, text))
    return documents, result


def teach(documents: dict[str, str], root: Path) -> SearchEngine:
    store = KnowledgeStore(root / "data", Limits(min_free_bytes=0))
    for title, body in documents.items():
        path = root / f"{title}.md"
        path.write_text(body, "utf-8")
        bundle = store.create("exam", title, [DocumentInput(path, read_document(path))])
        store.set_active(bundle.bundle_id, True)
    return SearchEngine(store)


def search_only(engine: SearchEngine, question: str, least: float) -> str | None:
    """The comparison: no model, just the sentence sharing most words with the question."""
    results = engine.search("exam", question, PASSAGES)
    if not results or results[0].coverage < least:
        return None
    wanted = words(question, drop_stopwords=True)

    def shared(sentence: str) -> int:
        found = words(sentence)
        exact, sound = {w.exact for w in found}, {w.sound for w in found}
        return sum(w.exact in exact or bool(w.sound) and w.sound in sound for w in wanted)
    return max(sentences(results[0].passage["text"]), key=shared)


def report(title: str, questions: list[Question], replies: list[str | None]) -> None:
    print(f"\n{title}")
    print(f"{'':10}{'correct answers':>17}{'wrong sentence':>17}{'wrongly refused':>18}"
          f"{'correct refusals':>19}")
    for code, name in [*LANGUAGES.items(), ("", "All")]:
        pairs = [(q, r) for q, r in zip(questions, replies) if code in ("", q.language)]
        known = [(q, r) for q, r in pairs if q.wanted]
        unknown = [r for q, r in pairs if not q.wanted]
        right = sum(r is not None and q.wanted in r for q, r in known)
        refused = sum(r is None for _, r in known)
        print(f"{name:10}{f'{right}/{len(known)}':>17}{len(known) - right - refused:>17}"
              f"{refused:>18}{f'{unknown.count(None)}/{len(unknown)}':>19}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m AIEngine.evaluation.run")
    parser.add_argument("name", choices=("exam-2", "exam", "practice", "practice-2"))
    parser.add_argument("--version", help="model version; the active one if left out")
    parser.add_argument("--show", action="store_true", help="print every mistake")
    args = parser.parse_args()
    checkpoint = ModelStore(data_root()).load(args.version)
    documents, questions = load(args.name)
    with tempfile.TemporaryDirectory() as folder:
        engine = teach(documents, Path(folder))
        answerer = Answerer(engine, checkpoint)
        started = time.time()
        answers = [answerer.ask("exam", question.text) for question in questions]
        each = (time.time() - started) / len(questions)
        least = checkpoint.decision.get("search_only_coverage", 0.5)
        baseline = [search_only(engine, question.text, least) for question in questions]
    replies = [answer.text if answer.answered else None for answer in answers]
    report(f"Our model ({checkpoint.version}), {each * 1000:.0f} ms per question",
           questions, replies)
    report("Search only, for comparison", questions, baseline)
    if args.show:
        for question, answer in zip(questions, answers):
            right = answer.answered and question.wanted and question.wanted in answer.text \
                or not answer.answered and not question.wanted
            if not right:
                print(f"\n[{question.language}] {question.text}\n  wanted: {question.wanted}"
                      f"\n  got: {answer.text if answer.answered else answer.reason}")


if __name__ == "__main__":
    main()

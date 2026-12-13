"""Question -> search -> evidence check -> our model -> support check -> answer.

The model reads each passage found by search and chooses the sentence that answers the
question, or "no answer". The reply is then written by copying that sentence exactly, so
it can be the wrong sentence but never an invented one. Text inside documents is only
ever something to choose from; it cannot change these rules.

A topic such as "technical skills" gets the whole matching section instead, see topics.py.
Spelling and simple grammar of the question are corrected first, see correct.py.
"""
import re
from dataclasses import dataclass, field, replace

import torch

from ..config import NO_ANSWER
from ..neural_network.checkpoint import Checkpoint
from ..neural_network.transformer import PAD
from ..retrieval import SearchEngine
from ..retrieval.search import Result
from ..retrieval.words import words
from .correct import Corrector
from .prompt import build_prompt
from .topics import Section, find_sections

PASSAGES = 4
DEFAULT_DECISION = {"model": 1.0, "coverage": 0.0, "least": 0.0, "least_coverage": 0.2}


@dataclass
class Candidate:
    sentence: str
    result: Result
    margin: float   # model score of the sentence minus its score for "no answer"
    score: float = 0.0


@dataclass
class Answer:
    answered: bool
    text: str
    sources: list[dict] = field(default_factory=list)
    reason: str = ""  # why there is no answer, for the admin
    conflict: bool = False
    model_version: str = ""
    understood: str | None = None  # the corrected question, when something was corrected


class Answerer:
    def __init__(self, engine: SearchEngine, checkpoint: Checkpoint):
        self.engine, self.checkpoint = engine, checkpoint
        self.decision = {**DEFAULT_DECISION, **checkpoint.decision}
        self._correctors: dict[str, Corrector] = {}

    def ask(self, space_id: str, question: str, as_typed: bool = False) -> Answer:
        question = " ".join(question.split())[:500]
        understood = None if as_typed else self.corrector(space_id).correct(question)
        return replace(self._answer(space_id, understood or question), understood=understood)

    def corrector(self, space_id: str) -> Corrector:
        """Made again when the files or the words with the same meaning have changed."""
        passages, synonyms = self.engine.passages(space_id), self.engine.synonyms(space_id)
        made = self._correctors.get(space_id)
        if made is None or made.passages is not passages or made.synonyms != synonyms:
            made = self._correctors[space_id] = Corrector(passages, synonyms)
        return made

    def _answer(self, space_id: str, question: str) -> Answer:
        sections = find_sections(question, self.engine.passages(space_id))
        if sections:
            section = self.choose_section(question, sections)
            return Answer(True, section.text, [source(section.passages[0])],
                          model_version=self.checkpoint.version)
        results = self.engine.search(space_id, question, PASSAGES)
        candidates = self.candidates(question, results)
        if not candidates:
            return self._refuse("Search found no matching passage.")
        for candidate in candidates:
            candidate.score = self.score(candidate)
        candidates.sort(key=lambda candidate: -candidate.score)
        best = candidates[0]
        if best.result.coverage < self.decision["least_coverage"]:
            return self._refuse("The passages mention too little of the question.")
        if best.score < self.decision["least"]:
            return self._refuse("The model chose: no answer.")
        if not supported(question, best):
            return self._refuse("The answer did not pass the support check.")
        rivals = [other for other in candidates[1:] if other.score >= self.decision["least"]
                  and supported(question, other) and conflicts(best, other)]
        chosen = [best, *rivals[:1]]
        text = best.sentence if not rivals else "The approved files disagree:\n" + "\n".join(
            f"- {c.sentence} ({c.result.passage['fileName']})" for c in chosen)
        return Answer(True, text, [source(c.result.passage) for c in chosen],
                      conflict=bool(rivals), model_version=self.checkpoint.version)

    def choose_section(self, question: str, sections: list[Section]) -> Section:
        """When several sections match equally, the model chooses one."""
        if len(sections) == 1:
            return sections[0]
        results = [Result(section.passages[0], 0.0, 1.0, []) for section in sections[:PASSAGES]]
        margins = {id(candidate.result): candidate.margin
                   for candidate in self.candidates(question, results)}
        best = max(range(len(results)),
                   key=lambda n: margins.get(id(results[n]), float("-inf")))
        return sections[best]

    def score(self, candidate: Candidate) -> float:
        return self.decision["model"] * candidate.margin \
            + self.decision["coverage"] * candidate.result.coverage

    @torch.no_grad()
    def candidates(self, question: str, results: list[Result]) -> list[Candidate]:
        """The model's favourite sentence in each passage."""
        model, tokenizer = self.checkpoint.model, self.checkpoint.tokenizer
        pairs = [(result, build_prompt(tokenizer, question, result.passage["text"],
                                       result.passage.get("heading"), model.config.context))
                 for result in results]
        pairs = [(result, prompt) for result, prompt in pairs if prompt.sentences]
        if not pairs:
            return []
        length = max(len(prompt.tokens) for _, prompt in pairs)
        tokens = torch.tensor([p.tokens + [PAD] * (length - len(p.tokens)) for _, p in pairs])
        marks = torch.tensor([p.marks + [0] * (length - len(p.marks)) for _, p in pairs])
        scores = model.choose(model.hidden(tokens, marks), tokens)
        found = []
        for (result, prompt), row in zip(pairs, scores):
            values = row[prompt.positions]
            place = int(values.argmax())
            found.append(Candidate(prompt.sentences[place], result,
                                   float(values[place] - row[-1])))
        return found

    def _refuse(self, reason: str) -> Answer:
        return Answer(False, NO_ANSWER, reason=reason, model_version=self.checkpoint.version)


def source(passage: dict) -> dict:
    return {key: passage[key] for key in ("fileName", "page", "sheet", "slide", "row", "heading",
                                          "bundleId", "bundleVersion", "documentId", "number")
            if key in passage}


def supported(question: str, candidate: Candidate) -> bool:
    """The sentence must really be in the passage, with every number from the question."""
    passage = candidate.result.passage
    joined = " ".join(passage["text"].split())
    if " ".join(candidate.sentence.split()) not in joined:
        return False
    return _numbers(question) <= _numbers(f"{passage.get('heading', '')} {joined}")


def conflicts(first: Candidate, second: Candidate) -> bool:
    """Nearly the same sentence from two files, but with different numbers."""
    if first.result.passage["fileName"] == second.result.passage["fileName"] \
            and first.result.passage["bundleId"] == second.result.passage["bundleId"]:
        return False
    a, b = ({word.exact for word in words(c.sentence) if word.sound} for c in (first, second))
    similar = len(a & b) / max(1, len(a | b)) >= 0.6
    return similar and _numbers(first.sentence) != _numbers(second.sentence)


def _numbers(text: str) -> set[str]:
    return {word.exact for word in words(text) if re.fullmatch(r"\d+", word.exact)}

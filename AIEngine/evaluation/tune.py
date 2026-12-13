"""Choose how sure the model must be, using only the practice questions.

Run: python -m AIEngine.evaluation.tune --version vthink-0.1
"""
import argparse
import itertools
import sys
import tempfile
from pathlib import Path

from ..config import data_root
from ..inference.answer import PASSAGES, Answerer, supported
from ..neural_network.checkpoint import ModelStore
from .run import load, search_only, teach

# A wrong answer is worse than a refusal, so it costs more.
WRONG, REFUSED = 2.0, 1.0


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m AIEngine.evaluation.tune")
    parser.add_argument("--version", required=True)
    tune(parser.parse_args().version)


def tune(version: str) -> None:
    models = ModelStore(data_root())
    checkpoint = models.load(version)
    documents, questions = load("practice")
    with tempfile.TemporaryDirectory() as folder:
        engine = teach(documents, Path(folder))
        answerer = Answerer(engine, checkpoint)
        found = [[c for c in answerer.candidates(
            q.text, engine.search("exam", q.text, PASSAGES)) if supported(q.text, c)]
            for q in questions]

        def cost(reply, question):
            if reply is None:
                return REFUSED if question.wanted else 0.0
            return 0.0 if question.wanted and question.wanted in reply else WRONG

        def total(coverage, least, least_coverage):
            result = 0.0
            for question, candidates in zip(questions, found):
                best = max(candidates, default=None,
                           key=lambda c: c.margin + coverage * c.result.coverage)
                ok = best and best.margin + coverage * best.result.coverage >= least \
                    and best.result.coverage >= least_coverage
                result += cost(best.sentence if ok else None, question)
            return result

        grid = list(itertools.product((0, 2, 4, 8), [n / 2 for n in range(-12, 25)],
                                      (0.0, 0.2, 0.3, 0.4, 0.5)))
        costs = {point: total(*point) for point in grid}
        lowest = min(costs.values())
        # Many settings tie on a small set. Take the middle one, not an extreme one.
        ties = sorted(point for point in grid if costs[point] == lowest)
        coverage, least, least_coverage = ties[len(ties) // 2]
        simple = min((n / 20 for n in range(21)), key=lambda n: sum(
            cost(search_only(engine, q.text, n), q) for q in questions))
    decision = {"model": 1.0, "coverage": coverage, "least": least,
                "least_coverage": least_coverage, "search_only_coverage": simple}
    models.save_decision(version, decision)
    print(f"Saved {decision} (practice cost {lowest}, {len(ties)} equal settings)")


if __name__ == "__main__":
    main()

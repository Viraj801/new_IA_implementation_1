"""Choose how sure the model must be, using only the practice questions.

Run: python -m AIEngine.evaluation.tune --version vthink-0.1 --refuse 0.9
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

PRACTICE = ("practice", "practice-2")
REFUSALS = 0.95  # wanted share of unanswerable questions that are refused
# Used only when no setting refuses enough. A wrong answer is worse than a refusal.
WRONG, REFUSED = 2.0, 1.0


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m AIEngine.evaluation.tune")
    parser.add_argument("--version", required=True)
    parser.add_argument("--refuse", type=float, default=REFUSALS,
                        help="share of unanswerable questions that must be refused, 0 to 1")
    args = parser.parse_args()
    if not 0 <= args.refuse <= 1:
        parser.error("--refuse must be between 0 and 1")
    tune(args.version, args.refuse)


def choose(results: dict, refuse: float = REFUSALS) -> tuple[tuple, bool]:
    """The best setting, and whether it refuses enough.

    results: setting -> (right answers, wrong replies, wrong refusals, share refused)
    Many settings tie on a small set. The middle one is taken, not an extreme one.
    """
    enough = {point: (right, -wrong) for point, (right, wrong, _, share) in results.items()
              if share >= refuse}
    value = enough or {point: -(WRONG * wrong + REFUSED * refused)
                       for point, (_, wrong, refused, _) in results.items()}
    best = max(value.values())
    ties = sorted(point for point in value if value[point] == best)
    return ties[len(ties) // 2], bool(enough)


def tune(version: str, refuse: float = REFUSALS) -> None:
    models = ModelStore(data_root())
    checkpoint = models.load(version)
    cases, simple_cases = [], []
    for name in PRACTICE:
        documents, questions = load(name)
        with tempfile.TemporaryDirectory() as folder:
            engine = teach(documents, Path(folder))
            answerer = Answerer(engine, checkpoint)
            for question in questions:
                found = engine.search("exam", question.text, PASSAGES)
                cases.append((question, [c for c in answerer.candidates(question.text, found)
                                         if supported(question.text, c)]))
                simple_cases.append((question, [search_only(engine, question.text, n / 20)
                                                for n in range(21)]))

    def count(replies) -> tuple:
        right = wrong = refused = kept = 0
        for question, reply in replies:
            if reply is None:
                refused, kept = refused + bool(question.wanted), kept + (not question.wanted)
            elif question.wanted and question.wanted in reply:
                right += 1
            else:
                wrong += 1
        return right, wrong, refused, kept / sum(not q.wanted for q, _ in cases)

    def replies(coverage, least, least_coverage):
        for question, candidates in cases:
            best = max(candidates, default=None,
                       key=lambda c: c.margin + coverage * c.result.coverage)
            ok = best and best.margin + coverage * best.result.coverage >= least \
                and best.result.coverage >= least_coverage
            yield question, best.sentence if ok else None

    grid = itertools.product((0, 2, 4, 8), [n / 2 for n in range(-12, 33)],
                             (0.0, 0.2, 0.3, 0.4, 0.5))
    results = {point: count(replies(*point)) for point in grid}
    (coverage, least, least_coverage), enough = choose(results, refuse)
    (simple,), _ = choose({(n / 20,): count((q, found[n]) for q, found in simple_cases)
                           for n in range(21)}, refuse)
    decision = {"model": 1.0, "coverage": coverage, "least": least,
                "least_coverage": least_coverage, "search_only_coverage": simple}
    models.save_decision(version, decision)
    right, wrong, refused, share = results[coverage, least, least_coverage]
    print(f"Saved {decision}\nPractice: {right} right, {wrong} wrong, {refused} wrongly refused, "
          f"{share:.0%} of unanswerable questions refused"
          + ("" if enough else f". No setting refused {refuse:.0%}."))


if __name__ == "__main__":
    main()

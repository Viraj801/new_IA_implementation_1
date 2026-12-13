"""Training examples must be right, because the model learns whatever they say."""
import random

import numpy as np
import pytest
import torch

from AIEngine.evaluation.run import load
from AIEngine.evaluation.tune import choose
from AIEngine.neural_network import Config, Transformer
from AIEngine.neural_network.checkpoint import ModelStore
from AIEngine.tokenizer import Tokenizer
from AIEngine.training import train
from AIEngine.training.data import Paragraph, encode_items, everyday_items, missing_items, window
from AIEngine.training.everyday import (CHECK_PLACES, FACTS, ITEMS, PLACES, everyday_examples)

PARAGRAPH = Paragraph("Bridge", ["The bridge is long.", "It was opened in 1931.", "Boats pass below.",
                                 "It is painted red.", "The colour is red again."],
                      [("When was it opened?", "1931", 1), ("What colour is it?", "red", 3),
                       ("Who built it?", "", -1)])


def test_the_answer_is_really_taken_out():
    for seed in range(50):
        [item] = missing_items([PARAGRAPH], random.Random(seed), 1.0)
        # "red" is still in another sentence and "Who built it?" never had an answer.
        assert item.question == "When was it opened?" and item.target == -1
        assert item.sentences and "1931" not in " ".join(item.sentences)
        assert set(item.sentences) <= set(PARAGRAPH.sentences)


def test_the_rest_comes_from_the_same_place():
    parts = [f"Sentence {n} " + "word " * 30 for n in range(20)]
    for seed in range(20):
        found, target = window(parts, -1, random.Random(seed), near=12)
        assert parts[12] in found and target == -1


def test_everyday_targets_are_right():
    rng, answered, count = random.Random(5), 0, 4000
    labels = {label for fact in FACTS.values() for label in fact.label}
    seen = set()
    for question, sentences, target, _ in everyday_examples(count, rng):
        assert question and all(sentences) and "{" not in question + "".join(sentences)
        assert -1 <= target < len(sentences)
        answered += target >= 0
        seen |= {sentence.split(":")[0] for sentence in sentences} & labels
    assert 0.45 < answered / count < 0.55
    assert len(seen) == len(labels)


def test_a_price_question_gets_its_own_item():
    names = [name for item in ITEMS for name in item]
    checked = {True: 0, False: 0}
    for question, sentences, target, _ in everyday_examples(6000, random.Random(2)):
        asked = [name for name in names if f"{name} " in f"{question} ".replace("?", " ")]
        if len(asked) != 1 or not any(word in question for word in ("cost", "price", "दाम")):
            continue
        holds = [number for number, text in enumerate(sentences) if asked[0] in text.lower()]
        assert holds == ([target] if target >= 0 else [])
        checked[target >= 0] += 1
    assert min(checked.values()) > 20


def test_training_does_not_contain_the_exam():
    documents, questions = load("exam-2")
    exam = {question.text.lower().strip("? ") for question in questions}
    made = {item.question.lower().strip("? ") for places in (PLACES, CHECK_PLACES)
            for item in everyday_items(20_000, random.Random(1), places)}
    assert not exam & made
    for title in documents:
        assert not any(name in title.lower() for place in PLACES for name in place)
    assert not set(PLACES) & set(CHECK_PLACES)


@pytest.fixture
def tiny(tmp_path, monkeypatch):
    """A very small earlier model with its own examples."""
    monkeypatch.setenv("VTHINK_DATA_ROOT", str(tmp_path))
    store, tokenizer = ModelStore(tmp_path), Tokenizer()
    config = Config(tokenizer.size, 24, 1, 2)
    store.save("first", Transformer(config, seed=5), tokenizer, {"purpose": "answers"})
    folder = train.folder() / "second"
    folder.mkdir(parents=True)
    tokenizer.save(folder / "tokenizer.json")
    for name in ("train", *(f"check_{name}" for name in train.CHECK_SETS)):
        np.savez(folder / f"{name}.npz", **encode_items(
            everyday_items(64, random.Random(3)), tokenizer, config.context))
    return store, config


def weights(model):
    return {name: value.detach().clone() for name, value in model.params.items()}


def test_training_continues_an_earlier_model(tiny):
    store, config = tiny
    first = weights(store.load("first").model)
    progress = train.Progress(train.folder() / "progress-x.pt", config)
    progress.begin_with(store.load("first").model)
    assert progress.stage == "answers" and progress.step == 0
    assert all(torch.equal(first[name], value) for name, value in weights(progress.model).items())
    train.run("second", config, 0, 2, 16, 1e-3, start_from="first")
    made = store.load("second")
    assert made.info["startedFrom"] == "first"
    assert any(not torch.equal(first[name], value) for name, value in weights(made.model).items())
    assert all(torch.equal(first[name], value)
               for name, value in weights(store.load("first").model).items())


def test_a_trial_is_continued_by_the_full_run(tiny):
    store, config = tiny
    train.run("second", config, 0, 2, 16, 1e-3, start_from="first", stop_at=3)
    assert store.versions() == ["first"]
    assert train.Progress(train.folder() / "progress-second.pt", config).step == 3
    train.run("second", config, 0, 2, 16, 1e-3, start_from="first")
    assert "second" in store.versions()


def test_settings_must_refuse_enough_first():
    results = {"bold": (60, 9, 0, 0.80), "good": (50, 3, 8, 0.95), "shy": (30, 1, 30, 1.0)}
    assert choose(results) == ("good", True)
    del results["good"], results["shy"]
    assert choose({**results, "other": (50, 12, 2, 0.75)}) == ("bold", False)

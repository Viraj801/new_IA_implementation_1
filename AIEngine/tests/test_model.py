import math
import random

import numpy as np
import pytest
import torch

from AIEngine.inference.prompt import (ABSENT, EXACT, NUMBER, Q_ABSENT, Q_EXACT, SOUND,
                                       build_prompt)
from AIEngine.neural_network import Config, Transformer
from AIEngine.neural_network.checkpoint import ModelError, ModelStore
from AIEngine.neural_network.optimizer import Adam
from AIEngine.retrieval.words import words
from AIEngine.tokenizer import Tokenizer
from AIEngine.training.hinglish import to_hinglish
from AIEngine.training.train import cross_entropy

SMALL = Config(vocabulary=300, width=32, layers=2, heads=4, context=64)
SENTENCE, ANSWER = 5, 6


@pytest.fixture
def model():
    return Transformer(SMALL)


def batch(rows=3, length=20, seed=0):
    return torch.randint(10, 300, (rows, length), generator=torch.Generator().manual_seed(seed))


def test_shapes_and_random_start(model):
    tokens = batch()
    hidden = model.hidden(tokens, torch.zeros_like(tokens))
    assert hidden.shape == (3, 20, 32)
    scores = model.next_word(hidden)
    assert scores.shape == (3, 20, 300)
    # An untrained model should be about as good as guessing.
    loss = cross_entropy(scores[:, :-1].flatten(0, 1), tokens[:, 1:].flatten())
    assert float(loss.detach()) == pytest.approx(math.log(300), abs=0.3)


def test_model_cannot_see_the_future(model):
    first = batch()
    second = first.clone()
    second[:, 12:] = 11
    a, b = model.hidden(first), model.hidden(second)
    torch.testing.assert_close(a[:, :12], b[:, :12])
    assert not torch.allclose(a[:, 12:], b[:, 12:])


def test_padding_does_not_change_the_choice(model):
    row = [2, 50, 3, 60, 61, SENTENCE, 62, SENTENCE, ANSWER]
    short = torch.tensor([row])
    long = torch.tensor([row + [0] * 5])
    a, b = (model.choose(model.hidden(t), t)[0] for t in (short, long))
    places = [5, 7]
    torch.testing.assert_close(a[places], b[places])
    torch.testing.assert_close(a[-1], b[-1])
    assert torch.isfinite(a).nonzero().flatten().tolist() == [5, 7, 9]


def test_automatic_gradients_match_measured_ones():
    model = Transformer(Config(20, 8, 1, 2, 16))
    for name in model.params:
        model.params[name] = (model.params[name].detach().double() * 5).requires_grad_(True)
    tokens = torch.tensor([[2, 9, 3, 10, SENTENCE, 11, SENTENCE, ANSWER]])
    target = torch.tensor([4])

    def loss():
        return cross_entropy(model.choose(model.hidden(tokens, tokens % 8), tokens), target)

    loss().backward()
    for value in model.params.values():
        flat, index = value.detach().view(-1), int(value.grad.abs().argmax())
        original = float(flat[index])
        flat[index] = original + 1e-5
        higher = float(loss().detach())
        flat[index] = original - 1e-5
        lower = float(loss().detach())
        flat[index] = original
        assert (higher - lower) / 2e-5 == pytest.approx(float(value.grad.view(-1)[index]),
                                                         rel=1e-3, abs=1e-8)


def test_adam_matches_the_reference():
    start = torch.randn(4, 3, generator=torch.Generator().manual_seed(1))
    ours = {"w": start.clone().requires_grad_(True)}
    theirs = start.clone().requires_grad_(True)
    reference = torch.optim.AdamW([theirs], lr=0.01, betas=(0.9, 0.99), weight_decay=0.01)
    optimizer = Adam(ours)
    for _ in range(20):
        for value in (ours["w"], theirs):
            (value ** 2).sum().mul(0.01).backward()
        optimizer.step(0.01)
        reference.step()
        reference.zero_grad()
    torch.testing.assert_close(ours["w"], theirs)


def test_model_learns_to_choose(model):
    """It must learn to pick the sentence holding the question's token, or no answer."""
    rng, optimizer = np.random.default_rng(0), Adam(model.params)

    def example():
        values = rng.choice(np.arange(10, 60), 4, replace=False)
        wanted = rng.integers(0, 4)  # 3 means it is absent
        row = [2, values[wanted], 3]
        for value in values[:3]:
            row += [value, SENTENCE]
        return row + [ANSWER], 4 + 2 * wanted if wanted < 3 else len(row) + 1

    def make(count):
        rows, targets = zip(*(example() for _ in range(count)))
        return torch.tensor(np.array(rows)), torch.tensor(np.array(targets))

    for _ in range(1000):
        tokens, targets = make(32)
        cross_entropy(model.choose(model.hidden(tokens), tokens), targets).backward()
        optimizer.step(2e-3)
    tokens, targets = make(300)
    right = (model.choose(model.hidden(tokens), tokens).argmax(1) == targets).float().mean()
    assert right > 0.95


# ---- Prompt ----

@pytest.fixture(scope="module")
def tokenizer():
    return Tokenizer.train(["some words to learn"], 280)


def mark_of(tokenizer, prompt, word):
    encoded = tokenizer.encode(" " + word)
    for start in range(len(prompt.tokens)):
        if prompt.tokens[start:start + len(encoded)] == encoded:
            return prompt.marks[start]


def test_prompt_marks_matching_words(tokenizer):
    prompt = build_prompt(tokenizer, "chutti leave parking", "Paid leave.\nछुट्टी 12 दिन", "Rules")
    assert prompt.sentences == ["Paid leave.", "छुट्टी 12 दिन"]
    assert [prompt.tokens[p] for p in prompt.positions] == [SENTENCE, SENTENCE]
    assert prompt.tokens[-1] == ANSWER and len(prompt.tokens) == len(prompt.marks)
    assert mark_of(tokenizer, prompt, "parking") == Q_ABSENT
    assert mark_of(tokenizer, prompt, "leave") == Q_EXACT
    assert mark_of(tokenizer, prompt, "leave.") == EXACT
    assert mark_of(tokenizer, prompt, "Paid") == ABSENT
    assert mark_of(tokenizer, prompt, "छुट्टी") == SOUND
    assert mark_of(tokenizer, prompt, "12") == NUMBER


def test_long_prompt_fits(tokenizer):
    prompt = build_prompt(tokenizer, "why " * 100, "One sentence here. " * 100, "title " * 50)
    assert len(prompt.tokens) <= 320 and prompt.tokens[-1] == ANSWER
    assert len(prompt.sentences) == len(prompt.positions) > 0


def test_hinglish_spelling_keeps_the_sound():
    rng = random.Random(0)
    for word in ("छुट्टी", "कर्मचारी", "किताब", "वेतन", "सरकार", "विद्यालय", "पुस्तकालय"):
        for _ in range(10):
            assert words(to_hinglish(word, rng))[0].sound == words(word)[0].sound


# ---- Checkpoints ----

def test_checkpoint_round_trip_activation_and_rollback(model, tokenizer, tmp_path):
    store = ModelStore(tmp_path)
    with pytest.raises(ModelError, match="No model"):
        store.load()
    store.save("v1", model, tokenizer, {"checks": {}})
    store.save("v2", Transformer(SMALL, seed=5), tokenizer, {})
    with pytest.raises(ModelError, match="already exists"):
        store.save("v1", model, tokenizer, {})
    store.activate("v1")
    store.activate("v2")
    assert store.load().version == "v2"
    assert store.rollback() == "v1"
    tokens = batch()
    torch.testing.assert_close(store.load().model.hidden(tokens), model.hidden(tokens))


def test_damaged_model_is_not_activated(model, tokenizer, tmp_path):
    store = ModelStore(tmp_path)
    store.save("v1", model, tokenizer, {})
    path = store.save("v2", model, tokenizer, {}) / "weights.npz"
    store.activate("v1")
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 0xFF
    path.write_bytes(data)
    with pytest.raises(ModelError, match="damaged"):
        store.activate("v2")
    assert store.active()["version"] == "v1"
    with pytest.raises(ModelError):
        store.load("../v1")

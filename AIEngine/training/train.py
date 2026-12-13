"""Train our own model from random weights.

Run: python -m AIEngine.training.train prepare --version vthink-0.2 --start-from vthink-0.1
     python -m AIEngine.training.train run --version vthink-0.2 --start-from vthink-0.1
Without --start-from, training begins with random weights and first learns language.
Running the second command again continues from the last saved point.
"""
import argparse
import io
import json
import math
import random
import sys
import time
from pathlib import Path

import numpy as np
import torch

from ..config import data_root
from ..errors import ModelError
from ..evaluation.tune import tune
from ..neural_network import Config, Transformer
from ..neural_network.checkpoint import ModelStore
from ..neural_network.optimizer import Adam, learning_rate
from ..neural_network.transformer import PAD
from ..tokenizer import Tokenizer
from . import data as data_module
from .everyday import CHECK_PLACES
from .hinglish import to_hinglish

SAVE_SECONDS = 600
VOCABULARY = 8192
CHECK_SETS = ("en", "hi", "hl", "table", "missing_en", "missing_hi", "missing_hl", "everyday")


def folder() -> Path:
    """The downloaded texts. Each model version has a folder in it with its own examples."""
    return data_root() / "Models" / "training_data"


# ---- Prepare ----

def prepare(version: str, start_from: str | None = None) -> None:
    _stay_awake()
    started, rng = time.time(), random.Random(7)
    data = data_module.load_all(folder())
    (folder() / version).mkdir(exist_ok=True)
    if start_from:  # the weights fit only the tokenizer they were trained with
        tokenizer = ModelStore(data_root()).load(start_from).tokenizer
        tokenizer.save(folder() / version / "tokenizer.json")
    else:
        tokenizer = _prepare_language(version, data, rng, started)

    make, missing = data_module.make_items, data_module.missing_items
    everyday = data_module.everyday_items
    english = rng.sample(data["en_train"], len(data["en_train"]) * 6 // 10)
    items = make(english, rng, 0.1) + missing(english, rng, 0.4)
    items += data_module.table_items(8_000, rng) + everyday(60_000, rng)
    # Few questions with a wrong passage: those are already refused well, and more of them
    # made the first trial refuse too many questions that do have an answer.
    for _ in range(3):  # new windows and spellings each time
        items += make(data["hi_train"], rng, 0.15) + missing(data["hi_train"], rng, 0.8)
        for key in ("hi_train", "cross_train"):
            items += make(data[key], rng, 0.15, lambda q: to_hinglish(q, rng))
            items += missing(data[key], rng, 0.8, lambda q: to_hinglish(q, rng))
    context = Config(VOCABULARY).context
    _save_items(version, "train", items, tokenizer, context)

    check = random.Random(11)
    sample, hindi = check.sample(data["en_dev"], 250), data["hi_dev"]

    def spelled(q):
        return to_hinglish(q, check)
    for name, found in {
            "en": make(sample, check, 0.0), "hi": make(hindi, check, 1.0),
            "hl": make(hindi, check, 1.0, spelled), "table": data_module.table_items(800, check),
            "missing_en": missing(sample, check, 1.0), "missing_hi": missing(hindi, check, 1.0),
            "missing_hl": missing(hindi, check, 1.0, spelled),
            "everyday": everyday(1_200, check, CHECK_PLACES)}.items():
        _save_items(version, f"check_{name}", found, tokenizer, context)
    print(f"Finished in {time.time() - started:.0f}s", flush=True)


def _prepare_language(version: str, data: dict, rng: random.Random, started: float) -> Tokenizer:
    texts = data_module.language_text(data)

    hindi_questions = [q for key in ("hi_train", "cross_train") for p in data[key]
                       for q, _, _ in p.questions]
    english = texts[:len(data["en_train"])]
    hindi = texts[len(data["en_train"]):]
    tokenizer = Tokenizer.train(
        english + [q for p in data["en_train"] for q, _, _ in p.questions]
        # Repeated so that Hindi and Hinglish receive a fair share of the vocabulary.
        + 4 * hindi + 4 * hindi_questions
        + [to_hinglish(q, rng) for q in hindi_questions for _ in range(6)], VOCABULARY)
    tokenizer.save(folder() / version / "tokenizer.json")
    print(f"Tokenizer: {tokenizer.size} tokens ({time.time() - started:.0f}s)", flush=True)

    end = tokenizer.special["<end>"]
    rng.shuffle(texts)
    stream = [token for text in texts for token in (*tokenizer.encode(text), end)]
    np.save(folder() / version / "language.npy", np.array(stream, np.uint16))
    print(f"Language text: {len(stream):,} tokens", flush=True)
    return tokenizer


def _save_items(version: str, name: str, items, tokenizer, context) -> None:
    arrays = data_module.encode_items(items, tokenizer, context)
    np.savez(folder() / version / f"{name}.npz", **arrays)
    targets = arrays["targets"]
    print(f"{name}: {len(targets):,} examples, {np.mean(targets < 0):.0%} without an answer, "
          f"{len(arrays['tokens']) / max(1, len(targets)):.0f} tokens each", flush=True)


# ---- Batches ----

class Examples:
    def __init__(self, version: str, name: str):
        with np.load(folder() / version / f"{name}.npz") as saved:
            self.tokens, self.marks = saved["tokens"], saved["marks"]
            self.starts, self.targets = saved["starts"], saved["targets"]

    def __len__(self):
        return len(self.targets)

    def batches(self, size: int, seed: int) -> list[np.ndarray]:
        """Group examples of similar length, so little time is spent on padding."""
        rng = np.random.default_rng(seed)
        lengths = np.diff(self.starts) + rng.integers(0, 12, len(self))
        order = rng.permutation(len(self))
        groups = []
        for start in range(0, len(order), size * 64):
            part = order[start:start + size * 64]
            part = part[np.argsort(lengths[part], kind="stable")]
            groups += [part[n:n + size] for n in range(0, len(part), size)]
        rng.shuffle(groups)
        return groups

    def load(self, numbers: np.ndarray):
        lengths = self.starts[numbers + 1] - self.starts[numbers]
        tokens = np.full((len(numbers), lengths.max()), PAD, np.int64)
        marks = np.zeros_like(tokens)
        for row, number in enumerate(numbers):
            place = slice(self.starts[number], self.starts[number + 1])
            tokens[row, :lengths[row]] = self.tokens[place]
            marks[row, :lengths[row]] = self.marks[place]
        targets = self.targets[numbers].astype(np.int64)
        targets = np.where(targets < 0, tokens.shape[1], targets)  # last place: no answer
        return torch.from_numpy(tokens), torch.from_numpy(marks), torch.from_numpy(targets)


def cross_entropy(scores: torch.Tensor, targets: torch.Tensor) -> torch.Tensor:
    """How surprised the model is by the right choice."""
    right = scores.gather(1, targets[:, None])[:, 0]
    return (torch.logsumexp(scores, 1) - right).mean()


@torch.no_grad()
def check(model: Transformer, examples: Examples) -> dict[str, float]:
    right_answer = answers = right_refusal = refusals = 0
    for start in range(0, len(examples), 64):
        numbers = np.arange(start, min(start + 64, len(examples)))
        tokens, marks, targets = examples.load(numbers)
        chosen = model.choose(model.hidden(tokens, marks), tokens).argmax(1)
        none = targets == tokens.shape[1]
        right_answer += int(((chosen == targets) & ~none).sum())
        right_refusal += int(((chosen == targets) & none).sum())
        answers += int((~none).sum())
        refusals += int(none.sum())
    return {"answered": round(right_answer / max(1, answers), 3),
            "refused": round(right_refusal / max(1, refusals), 3)}


# ---- Run ----

class Progress:
    """Training state that can be saved and continued."""
    def __init__(self, path: Path, config: Config):
        self.path = path
        self.model = Transformer(config)
        self.start_stage("language")
        if path.exists():
            saved = torch.load(path, weights_only=True)
            if saved["config"] != config.to_dict():
                raise SystemExit("The saved progress belongs to a different model size.")
            self.start_stage(saved["stage"])
            self.step, self.optimizer.steps = saved["step"], saved["step"]
            with torch.no_grad():
                for name in self.model.params:
                    self.model.params[name].copy_(saved["weights"][name])
                    self.optimizer.average[name].copy_(saved["average"][name])
                    self.optimizer.square[name].copy_(saved["square"][name])

    def begin_with(self, model: Transformer) -> None:
        """Continue to teach an earlier model of our own, which already knows language."""
        if model.config != self.model.config:
            raise SystemExit("The earlier model has a different size.")
        with torch.no_grad():
            for name, value in model.params.items():
                self.model.params[name].copy_(value)
        self.start_stage("answers")

    def start_stage(self, stage: str) -> None:
        self.stage, self.step = stage, 0
        self.optimizer = Adam(self.model.params)

    def save(self) -> None:
        temporary = self.path.with_suffix(".tmp")
        torch.save({"config": self.model.config.to_dict(), "stage": self.stage,
                    "step": self.step, "weights": self.model.params,
                    "average": self.optimizer.average, "square": self.optimizer.square}, temporary)
        temporary.replace(self.path)


def run(version: str, config: Config, language_steps: int, epochs: int, batch: int,
        highest: float, start_from: str | None = None, stop_at: int | None = None) -> None:
    _stay_awake()
    store = ModelStore(data_root())
    tokenizer = Tokenizer.load(folder() / version / "tokenizer.json")
    progress = Progress(folder() / f"progress-{version}.pt", config)
    if start_from and not progress.path.exists():
        progress.begin_with(store.load(start_from).model)
    log_path = folder() / f"log-{version}.jsonl"

    def log(record: dict) -> None:
        line = json.dumps({"stage": progress.stage, "step": progress.step, **record})
        print(line, flush=True)
        with open(log_path, "a", encoding="utf-8") as output:
            output.write(line + "\n")

    log({"parameters": progress.model.size, "time": time.strftime("%Y-%m-%d %H:%M")})
    if progress.stage == "language":
        stream = np.load(folder() / version / "language.npy")
        _loop(progress, language_steps, 1e-3, log,
              lambda step: _language_loss(progress.model, stream, step))
        store.save(f"{version}-language", progress.model, tokenizer, {"purpose": "language"})
        progress.start_stage("answers")
        progress.save()

    examples = Examples(version, "train")
    checks = {name: Examples(version, f"check_{name}") for name in CHECK_SETS}
    groups = [group for epoch in range(epochs) for group in examples.batches(batch, epoch)]

    def answer_loss(step: int) -> torch.Tensor:
        tokens, marks, targets = examples.load(groups[step])
        hidden = progress.model.hidden(tokens, marks, dropout=0.1)
        return cross_entropy(progress.model.choose(hidden, tokens), targets)

    def measure() -> dict:
        return {name: check(progress.model, value) for name, value in checks.items()}

    if progress.step == 0:
        log({"check": measure()})
    _loop(progress, len(groups), highest, log, answer_loss, measure, stop_at)
    if stop_at and progress.step < len(groups):
        progress.save()  # the full run continues from here
        log({"trial": measure()})
        return
    results = measure()
    log({"finished": results})
    store.save(version, progress.model, tokenizer,
               {"purpose": "answers", "checks": results, "examples": len(examples),
                "epochs": epochs, **({"startedFrom": start_from} if start_from else {})})
    progress.save()


def preview(version: str) -> str:
    """Use the newest saved point of a running training as an early, weaker model."""
    path = folder() / f"progress-{version}.pt"
    age = time.time() - path.stat().st_mtime if path.exists() else None
    if age is None:
        raise ModelError("Training has not saved anything yet. Try again in 10 minutes.")
    # Training replaces this file every 10 minutes. Reading it at that moment could stop
    # the training, so only read it when the next save is not close.
    if SAVE_SECONDS - 90 < age < SAVE_SECONDS + 120:
        raise ModelError("Training is about to save. Try again in 4 minutes.")
    saved = torch.load(io.BytesIO(path.read_bytes()), weights_only=True)
    if saved["stage"] != "answers" or saved["step"] < 500:
        raise ModelError("The model is still learning language and cannot answer yet. "
                         "Try again later.")
    model = Transformer(Config(**saved["config"]))
    with torch.no_grad():
        for name, value in model.params.items():
            value.copy_(saved["weights"][name])
    name = f"{version}-preview-{saved['step']}"
    store = ModelStore(data_root())
    if name not in store.versions():
        store.save(name, model, Tokenizer.load(folder() / version / "tokenizer.json"),
                   {"purpose": "answers", "preview": True})
    tune(name)
    store.activate(name)
    return name


def _stay_awake() -> None:
    """Ask Windows not to sleep until this program ends. Closing the lid may still do so."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)


def _language_loss(model: Transformer, stream: np.ndarray, step: int) -> torch.Tensor:
    starts = np.random.default_rng(step).integers(0, len(stream) - 257, 16)
    rows = torch.from_numpy(np.stack([stream[s:s + 257] for s in starts]).astype(np.int64))
    inputs = rows[:, :-1]
    scores = model.next_word(model.hidden(inputs, torch.zeros_like(inputs)))
    return cross_entropy(scores.flatten(0, 1), rows[:, 1:].flatten())


def _loop(progress: Progress, total: int, highest: float, log, loss_for, measure=None,
          stop_at: int | None = None) -> None:
    started = saved = time.time()
    first, recent = progress.step, []
    while progress.step < min(total, stop_at or total):
        loss = loss_for(progress.step)
        loss.backward()
        progress.optimizer.step(learning_rate(progress.step, total, highest, 300))
        progress.step += 1
        recent.append(float(loss.detach()))
        if progress.step % 200 == 0:
            each = (time.time() - started) / (progress.step - first)
            log({"loss": round(sum(recent) / len(recent), 4), "of": total,
                 "hours_left": round(each * (total - progress.step) / 3600, 2)})
            recent = []
        if measure and progress.step % 2000 == 0:
            log({"check": measure()})
        if time.time() - saved > SAVE_SECONDS:
            progress.save()
            saved = time.time()
    if not math.isfinite(sum(recent)):
        raise FloatingPointError("Training became unstable.")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m AIEngine.training.train")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("prepare")
    command.add_argument("--version", required=True)
    command.add_argument("--start-from", help="an earlier version of our own model")
    commands.add_parser("preview").add_argument("--version", required=True)
    command = commands.add_parser("run")
    command.add_argument("--version", required=True)
    command.add_argument("--width", type=int, default=192)
    command.add_argument("--layers", type=int, default=4)
    command.add_argument("--language-steps", type=int, default=3000)
    command.add_argument("--epochs", type=int, default=2)
    command.add_argument("--batch", type=int, default=32)
    command.add_argument("--rate", type=float, default=6e-4)
    command.add_argument("--start-from", help="an earlier version of our own model")
    command.add_argument("--stop-at", type=int, help="trial: stop and measure after this step")
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args.version, args.start_from)
    elif args.command == "preview":
        try:
            print(f"Active: {preview(args.version)}. This early model makes more mistakes.")
        except ModelError as error:
            sys.exit(f"Error: {error}")
    else:
        run(args.version, Config(VOCABULARY, args.width, args.layers), args.language_steps,
            args.epochs, args.batch, args.rate, args.start_from, args.stop_at)


if __name__ == "__main__":
    main()

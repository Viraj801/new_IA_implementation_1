"""One finished model as a single file, to give to another PC.

Models/shared/<fingerprint>.model is a ZIP without compression that holds exactly:
    info.json  weights.npz  tokenizer.json  decision.json

A package from another PC is only data, and every part of it is checked before it is used:
names, sizes, shapes and values. So it can be a bad model, but it cannot run a program, fill
the memory or crash the bot. An administrator must still choose to use it.
"""
import hashlib
import io
import json
import math
import os
import shutil
import uuid
import zipfile
from pathlib import Path

import numpy as np
import torch

from ..errors import ModelError
from ..tokenizer.bpe import FIRST_BYTE, FIRST_MERGE, SPECIAL
from ..windows import replace
from .checkpoint import VERSION, ModelStore
from .transformer import Config, Transformer

LARGEST = 300 * 1024 * 1024
SMALL_FILES = {"info.json": 100_000, "decision.json": 10_000, "tokenizer.json": 5_000_000}
PARTS = ("info.json", "weights.npz", "tokenizer.json", "decision.json")
LONGEST_TOKEN = 1000  # bytes
DECISIONS = {"model", "coverage", "least", "least_coverage", "search_only_coverage"}


def path_of(store: ModelStore, fingerprint: str) -> Path:
    return store.folder.parent / "shared" / f"{fingerprint}.model"


def pack(store: ModelStore, version: str) -> str:
    """Make the package of a version and return its fingerprint. Again gives the same file."""
    info = store.load(version).info  # also checks the files
    if info.get("purpose") != "answers" or info.get("preview"):
        raise ModelError("Only a finished model can be shared, not an early or unfinished one.")
    folder = store.checkpoints / version
    parts = {
        # Only what another PC needs, and nothing about how or where it was made.
        "info.json": json.dumps({name: info[name] for name in ("version", "config", "sha256",
                                                               "purpose")}, sort_keys=True).encode(),
        "weights.npz": (folder / "weights.npz").read_bytes(),
        "tokenizer.json": (folder / "tokenizer.json").read_bytes(),
        "decision.json": (folder / "decision.json").read_bytes()
        if (folder / "decision.json").exists() else b"{}"}
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_STORED) as archive:
        for name in PARTS:
            archive.writestr(zipfile.ZipInfo(name), parts[name])  # with one fixed date
    fingerprint = hashlib.sha256(data.getvalue()).hexdigest()
    target = path_of(store, fingerprint)
    target.parent.mkdir(exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_bytes(data.getvalue())
    check(temporary)  # what this PC would refuse must not be given to others
    replace(temporary, target)
    return fingerprint


def installed(store: ModelStore) -> dict[str, str]:
    """{fingerprint: version} of models that came from other PCs."""
    return {info["package"]: version for version, info in store.describe().items()
            if "package" in info}


def install(store: ModelStore, source: Path, fingerprint: str) -> str:
    """Check a received package and keep it as a version. It is not used until activated."""
    with open(source, "rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != fingerprint:
            raise ModelError("The other PC sent a model that does not match the history.")
    parts = check(source)
    if fingerprint in (known := installed(store)):  # it stopped before the package was kept
        path_of(store, fingerprint).parent.mkdir(exist_ok=True)
        replace(source, path_of(store, fingerprint))
        return known[fingerprint]
    info = json.loads(parts["info.json"])
    version = info["version"]
    if version in store.versions():  # a model of this PC is never replaced
        version = f"{version[:32]}-{fingerprint[:8]}"
    info.update(version=version, package=fingerprint)
    staging = store.checkpoints / f".{uuid.uuid4().hex}"
    staging.mkdir()
    try:
        for name in PARTS:
            (staging / name).write_bytes(parts[name])
        (staging / "info.json").write_text(json.dumps(info, indent=2), "utf-8")
        target = path_of(store, fingerprint)
        target.parent.mkdir(exist_ok=True)
        os.rename(staging, store.checkpoints / version)
        replace(source, target)  # kept, so this PC can give it to other members
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return version


def check(path: Path) -> dict[str, bytes]:
    """Return the parts of a package, or say that it cannot be used."""
    try:
        if path.stat().st_size > LARGEST:
            raise ValueError("it is too large")
        parts = _read_zip(path.read_bytes(), set(PARTS))
        for name, limit in SMALL_FILES.items():
            if len(parts[name]) > limit:
                raise ValueError(f"{name} is too large")
        info = json.loads(parts["info.json"])
        if set(info) != {"version", "config", "sha256", "purpose"} \
                or info["purpose"] != "answers" or not VERSION.fullmatch(info["version"]):
            raise ValueError("its description is not valid")
        if info["sha256"] != {name: hashlib.sha256(parts[name]).hexdigest()
                              for name in ("weights.npz", "tokenizer.json")}:
            raise ValueError("a part is damaged")
        config = _config(info["config"], len(parts["weights.npz"]))
        _check_tokenizer(json.loads(parts["tokenizer.json"]), config.vocabulary)
        _check_decision(json.loads(parts["decision.json"]))
        _check_weights(parts["weights.npz"], config)
        return parts
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError,
            RuntimeError, NotImplementedError, zipfile.BadZipFile) as error:
        raise ModelError(f"The shared model cannot be used: {error}") from error


def _read_zip(data: bytes, names: set[str]) -> dict[str, bytes]:
    """Without compression, the contents can never be larger than the file itself."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) != len(names) or {entry.filename for entry in entries} != names:
            raise ValueError("it does not have the expected parts")
        if any(entry.compress_type != zipfile.ZIP_STORED or entry.file_size != entry.compress_size
               for entry in entries) or sum(entry.file_size for entry in entries) > len(data):
            raise ValueError("it is packed in an unexpected way")
        return {entry.filename: archive.read(entry) for entry in entries}


def _config(values: dict, weight_bytes: int) -> Config:
    if set(values) != set(Config(1).to_dict()) or any(type(v) is not int for v in values.values()):
        raise ValueError("its settings are not valid")
    c = Config(**values)
    if not (FIRST_MERGE <= c.vocabulary <= 65_536 and 8 <= c.width <= 1024 and 1 <= c.layers <= 24
            and 1 <= c.heads <= 64 and c.width % c.heads == 0 and 64 <= c.context <= 4096
            and c.marks == Config(1).marks):
        raise ValueError("it does not fit this program")
    least = 4 * (c.width * (c.vocabulary + c.context) + 12 * c.layers * c.width ** 2)
    if least > weight_bytes:  # checked before any memory is used for the model
        raise ValueError("its size does not fit its settings")
    return c


def _check_tokenizer(saved: dict, vocabulary: int) -> None:
    if set(saved) != {"format", "version", "merges"} or saved["format"] != "vthink-bpe" \
            or saved["version"] != 1 or FIRST_MERGE + len(saved["merges"]) > vocabulary:
        raise ValueError("its tokenizer is not valid")
    # Each merge joins two earlier tokens. Without a limit, a few lines could fill the memory.
    lengths = [0] * FIRST_BYTE + [1] * 256
    for pair in saved["merges"]:
        if type(pair) is not list or len(pair) != 2 or any(
                type(token) is not int or not len(SPECIAL) <= token < len(lengths) for token in pair):
            raise ValueError("its tokenizer is not valid")
        lengths.append(lengths[pair[0]] + lengths[pair[1]])
        if lengths[-1] > LONGEST_TOKEN:
            raise ValueError("its tokenizer is not valid")


def _check_decision(saved: dict) -> None:
    if not set(saved) <= DECISIONS or any(
            type(value) not in (int, float) or not abs(value) <= 1000 for value in saved.values()):
        raise ValueError("its decision settings are not valid")


def _check_weights(data: bytes, config: Config) -> None:
    model = Transformer(config)
    arrays = _read_zip(data, {f"{name}.npy" for name in model.params})
    with torch.no_grad():
        for name, value in model.params.items():
            file = io.BytesIO(arrays[f"{name}.npy"])
            if np.lib.format.read_magic(file) != (1, 0):
                raise ValueError("its weights have an unknown form")
            shape, by_column, kind = np.lib.format.read_array_header_1_0(file)
            body = file.read()
            if shape != tuple(value.shape) or by_column or kind != np.dtype("<f4") \
                    or len(body) != 4 * math.prod(shape):
                raise ValueError("its weights do not fit its settings")
            numbers = np.frombuffer(body, "<f4")
            if not np.isfinite(numbers).all():
                raise ValueError("its weights hold values that are not numbers")
            value.copy_(torch.from_numpy(numbers.reshape(shape).copy()))
        # One small question, to see that it can calculate.
        tokens = torch.tensor([[SPECIAL.index("<question>"), FIRST_BYTE + 65,
                                SPECIAL.index("<sentence>"), SPECIAL.index("<answer>")]])
        scores = model.choose(model.hidden(tokens, torch.zeros_like(tokens)), tokens)[0]
        if not torch.isfinite(scores[[2, 4]]).all():
            raise ValueError("it cannot calculate an answer")


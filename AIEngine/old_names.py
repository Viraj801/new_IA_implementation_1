"""Names used before doc-v1.10, when the project was called QKey.

New files never use them. They are needed only to open old backups and bundles, and to copy
the data of an older installation to the new names.
"""
import hashlib
import json
from pathlib import Path

from .tokenizer import Tokenizer

KEY_FOLDER = "QKeyAI"
MODELS = "Models/qkey_base_model"
BUNDLE = ".qkb"
MODEL = "qkey-"

NEW_MODELS = "Models/vthink_base_model"
NEW_BUNDLE = ".vkb"
NEW_MODEL = "vthink-"


def convert(root: Path) -> None:
    """Give a copied or restored data folder the new names. The copy must not be in use.

    Bundles are signed, so only the ending of their file name changes, never their content.
    """
    bundles = sorted((root / "Knowledge").glob(f"*{BUNDLE}"))
    if not bundles and not (root / MODELS).exists():
        return  # it has the new names already
    for path in bundles:
        path.rename(path.with_suffix(NEW_BUNDLE))
    if (root / MODELS).exists():
        (root / MODELS).rename(root / NEW_MODELS)
    models = root / NEW_MODELS
    for folder in sorted((models / "checkpoints").glob("*")):
        if folder.name.startswith(MODEL):
            folder = folder.rename(folder.with_name(_model(folder.name)))
            _convert_model(folder)
    active = models / "active.json"
    if active.exists():
        saved = json.loads(active.read_text("utf-8"))
        active.write_text(json.dumps({key: _model(value) for key, value in saved.items()}), "utf-8")
    training = root / "Models" / "training_data"
    for path in sorted(training.glob(f"*-{MODEL}*")):
        path.rename(path.with_name(path.name.replace(f"-{MODEL}", f"-{NEW_MODEL}")))
    if (training / "tokenizer.json").exists():
        _convert_tokenizer(training / "tokenizer.json")


def _model(version: str | None) -> str | None:
    return version and (NEW_MODEL + version.removeprefix(MODEL) if version.startswith(MODEL)
                        else version)


def _convert_model(folder: Path) -> None:
    path = folder / "info.json"
    info = json.loads(path.read_text("utf-8"))
    tokenizer = folder / "tokenizer.json"
    if _hash(tokenizer) == info["sha256"]["tokenizer.json"]:  # a damaged file stays noticed
        _convert_tokenizer(tokenizer)
        info["sha256"]["tokenizer.json"] = _hash(tokenizer)
    info["version"] = _model(info["version"])
    path.write_text(json.dumps(info, ensure_ascii=False, indent=2), "utf-8")


def _convert_tokenizer(path: Path) -> None:
    Tokenizer.load(path).save(path)


def _hash(path: Path) -> str:
    with open(path, "rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()

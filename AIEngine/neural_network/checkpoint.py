"""Saved model versions, with checksums, activation and rollback.

Models/vthink_base_model/
    active.json                 which version is in use, and the one before it
    checkpoints/<version>/      weights.npz, tokenizer.json, info.json
                                decision.json: how sure the model must be to answer
"""
import hashlib
import json
import os
import re
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import torch

from ..errors import ModelError
from ..tokenizer import Tokenizer
from .transformer import Config, Transformer

VERSION = re.compile(r"[a-z0-9][a-z0-9._-]{0,40}")


@dataclass
class Checkpoint:
    version: str
    model: Transformer
    tokenizer: Tokenizer
    info: dict
    decision: dict = field(default_factory=dict)


class ModelStore:
    def __init__(self, root: Path):
        self.folder = Path(root) / "Models" / "vthink_base_model"
        self.checkpoints = self.folder / "checkpoints"
        self.checkpoints.mkdir(parents=True, exist_ok=True)
        self.active_path = self.folder / "active.json"

    def save(self, version: str, model: Transformer, tokenizer: Tokenizer, info: dict) -> Path:
        target = self._path(version)
        if target.exists():
            raise ModelError(f"Model version {version} already exists.")
        staging = self.checkpoints / f".{uuid.uuid4().hex}"
        staging.mkdir()
        try:
            # Plain arrays, so loading a model can never run code.
            np.savez(staging / "weights.npz",
                     **{name: value.detach().numpy() for name, value in model.params.items()})
            tokenizer.save(staging / "tokenizer.json")
            hashes = {name: _hash(staging / name) for name in ("weights.npz", "tokenizer.json")}
            (staging / "info.json").write_text(json.dumps(
                {"version": version, "config": model.config.to_dict(), "sha256": hashes, **info},
                ensure_ascii=False, indent=2), "utf-8")
            os.rename(staging, target)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        return target

    def load(self, version: str | None = None) -> Checkpoint:
        version = version or self.active()["version"]
        folder = self._path(version)
        try:
            info = json.loads((folder / "info.json").read_text("utf-8"))
            for name in ("weights.npz", "tokenizer.json"):
                if _hash(folder / name) != info["sha256"][name]:
                    raise ModelError(f"Model {version} is damaged: {name}")
            model = Transformer(Config(**info["config"]))
            with np.load(folder / "weights.npz", allow_pickle=False) as weights:
                if set(weights.files) != set(model.params):
                    raise ModelError(f"Model {version} does not fit this program.")
                with torch.no_grad():
                    for name, value in model.params.items():
                        value.copy_(torch.from_numpy(weights[name]))
                        value.requires_grad_(False)
            decision = folder / "decision.json"
            return Checkpoint(version, model, Tokenizer.load(folder / "tokenizer.json"), info,
                              json.loads(decision.read_text("utf-8")) if decision.exists() else {})
        except FileNotFoundError as error:
            raise ModelError(f"Model version not found: {version}") from error
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
            raise ModelError(f"Model {version} cannot be loaded: {error}") from error

    def save_decision(self, version: str, decision: dict) -> None:
        path = self._path(version) / "decision.json"
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(decision, indent=2), "utf-8")
        os.replace(temporary, path)

    def versions(self) -> list[str]:
        return sorted(path.name for path in self.checkpoints.iterdir()
                      if not path.name.startswith("."))

    def describe(self) -> dict[str, dict]:
        """{version: what info.json says}. A version that cannot be read is left out."""
        found = {}
        for version in self.versions():
            try:
                info = json.loads((self.checkpoints / version / "info.json").read_text("utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(info, dict):
                found[version] = info
        return found

    def active(self) -> dict:
        if not self.active_path.exists():
            raise ModelError("No model is active yet. Answers will work when training is finished.")
        return json.loads(self.active_path.read_text("utf-8"))

    def activate(self, version: str) -> None:
        self.load(version)  # never switch to a damaged model
        previous = self.active()["version"] if self.active_path.exists() else None
        if previous != version:
            self._set_active(version, previous)

    def use_for_answers(self, version: str) -> None:
        if self.load(version).info.get("purpose") != "answers":
            raise ModelError("This version only learned language and cannot answer.")
        self.activate(version)

    def rollback(self) -> str:
        current = self.active()
        if not current["previous"]:
            raise ModelError("There is no previous model to go back to.")
        self.load(current["previous"])
        self._set_active(current["previous"], current["version"])
        return current["previous"]

    def _set_active(self, version: str, previous: str | None) -> None:
        temporary = self.active_path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"version": version, "previous": previous}), "utf-8")
        os.replace(temporary, self.active_path)

    def _path(self, version: str) -> Path:
        if not VERSION.fullmatch(version):
            raise ModelError(f"Invalid model version: {version!r}")
        return self.checkpoints / version


def _hash(path: Path) -> str:
    with open(path, "rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()

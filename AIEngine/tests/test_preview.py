import os
import time

import pytest

from AIEngine.errors import ModelError
from AIEngine.neural_network import Config
from AIEngine.neural_network.checkpoint import ModelStore
from AIEngine.tokenizer import Tokenizer
from AIEngine.training import train


def test_preview_waits_for_a_useful_and_safe_moment(tmp_path, monkeypatch):
    monkeypatch.setenv("VTHINK_DATA_ROOT", str(tmp_path))
    (train.folder() / "t").mkdir(parents=True)
    with pytest.raises(ModelError, match="not saved anything"):
        train.preview("t")
    Tokenizer().save(train.folder() / "t" / "tokenizer.json")
    path = train.folder() / "progress-t.pt"
    progress = train.Progress(path, Config(264, 16, 1, 2))
    progress.save()
    with pytest.raises(ModelError, match="still learning language"):
        train.preview("t")
    progress.start_stage("answers")
    progress.step = 600
    progress.save()
    os.utime(path, (time.time() - 600,) * 2)
    with pytest.raises(ModelError, match="about to save"):
        train.preview("t")
    os.utime(path)
    name = train.preview("t")
    assert ModelStore(tmp_path).load().version == name == "t-preview-600"
    assert train.preview("t") == name  # running it twice is harmless

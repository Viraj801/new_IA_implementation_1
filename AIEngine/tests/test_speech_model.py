import numpy as np
import pytest
import torch

from AIEngine.errors import VoiceError
from AIEngine.voice import VoiceStore, audio, learn, spectrum
from AIEngine.voice.speech_model import PAUSE, Example, SpeechModel
from AIEngine.voice.speech_text import spoken

from .test_voice import read_aloud

TEXTS = ["staff get twelve paid holidays", "office opens every day", "send the bill to finance",
         "holidays are paid every year"]


@pytest.fixture
def voices(tmp_path, monkeypatch):
    monkeypatch.setattr("AIEngine.config.Limits.min_free_bytes", 0)
    store = VoiceStore(tmp_path)
    store.create(1, "Asha")
    store.use(1, "user:1")
    for number in range(12):
        text = TEXTS[number % 4]
        store.add(1, text, read_aloud(text))
    return store


def test_spectrum_and_back_keep_the_pitch():
    time = np.arange(audio.RATE) / audio.RATE
    for pitch in (220, 900, 3000):
        sound = 0.2 * np.sin(2 * np.pi * pitch * time).astype(np.float32)
        again = spectrum.to_sound(spectrum.mel(sound))
        assert len(again) == len(sound)
        heard = np.abs(np.fft.rfft(again)).argmax()
        assert abs(heard - pitch) < 0.05 * pitch
        assert np.abs(spectrum.mel(again) - spectrum.mel(sound)).mean() < 0.7


def test_examples_follow_the_recording(voices):
    train, held, minutes = learn.examples(voices, 1)
    assert len(train) + len(held) == 12 and minutes > 0.2
    for example in train:
        assert sum(example.frames) == len(example.picture)
        assert len(example.words) == len(example.frames)
        assert PAUSE in example.words  # read with pauses


def test_padding_does_not_change_the_result():
    model = SpeechModel("_ab", np.zeros(spectrum.BANDS), np.ones(spectrum.BANDS))
    short, long = Example(["ab"], [12]), Example(["a", "_", "bab"], [10, 5, 30])
    with torch.no_grad():
        alone, time = model.run([short])
        together, times = model.run([short, long])
    # Far from the padding. Near it, neighbours are part of what the model sees.
    assert torch.allclose(time[0, 0], times[0, 0], atol=0.2)
    assert together.shape == (2, 45, spectrum.BANDS) and alone.shape[1] == 12


def test_training_learns_and_is_gated(voices, monkeypatch):
    with pytest.raises(VoiceError, match="at least 20"):
        learn.train(voices, 1, 10)
    lines = []
    learn.train(voices, 1, 250, least_minutes=0, say=lines.append)
    model, info = SpeechModel.load(voices.model_folder(1))
    _, held, _ = learn.examples(voices, 1)
    blank = np.abs((held[0].picture - model.mean) / model.spread).mean()
    assert info["error"] < 0.6 * blank  # much better than always drawing the average sound
    sound = model.speak(spoken("staff get paid, every day").words)
    assert 0.3 < len(sound) / audio.RATE < 6 and np.abs(sound).max() > 0.01

    words = "staff get twelve paid holidays"
    with pytest.raises(VoiceError, match="listening test"):
        voices.use_model(1, True)
    # A listener who always prefers the first sound is only guessing.
    assert len(learn.sentences(voices, 1)) >= learn.PAIRS
    heard = []
    result = learn.compare(voices, 1, heard.append, lambda _, play: (play(), "1")[1])
    assert len(heard) == 2 * learn.PAIRS and 0 <= result["wins"] <= learn.PAIRS

    model, info = SpeechModel.load(voices.model_folder(1))
    model.save(voices.model_folder(1), {**info, "test": {"passed": True}})
    voices.use_model(1, True)
    used = []
    monkeypatch.setattr(SpeechModel, "speak", lambda self, words: used.append(1) or np.zeros(2400))
    assert voices.speak(5, words)["messageId"] and used == [1]
    assert voices.speak(5, "staff get nothing")["missing"] == ["nothing"]  # still never guessed
    learn.train(voices, 1, 1, least_minutes=0, say=lines.append)  # a new model is not yet trusted
    voices.speak(5, words)
    assert used == [1]
    voices.use_model(1, False)
    voices.delete(1, "user:1")
    with pytest.raises(VoiceError):
        voices.model_folder(1)


def test_a_damaged_model_is_refused(tmp_path):
    model = SpeechModel("_a", np.zeros(spectrum.BANDS), np.ones(spectrum.BANDS))
    model.save(tmp_path, {})
    path = tmp_path / "weights.npz"
    path.write_bytes(path.read_bytes()[:-1] + b"x")
    with pytest.raises(VoiceError, match="damaged"):
        SpeechModel.load(tmp_path)
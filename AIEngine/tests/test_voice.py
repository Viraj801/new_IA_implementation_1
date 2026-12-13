import numpy as np
import pytest
from fastapi.testclient import TestClient

from AIEngine.config import NO_ANSWER
from AIEngine.errors import VoiceError
from AIEngine.service import create_app
from AIEngine.voice import VoiceStore, audio, suggest
from AIEngine.voice.align import combine, sounds
from AIEngine.voice.speech_text import HINDI, NAMES, ONES, number_words, spoken
from AIEngine.voice.store import CONSENT, transcript

RATE = audio.RATE


def tone(word: str) -> np.ndarray:
    """A stand-in for a spoken word: longer words last longer and each has its own pitch."""
    time = np.arange(int(RATE * (0.12 + 0.05 * len(word)))) / RATE
    pitch = 200 + sum(map(ord, word)) % 600
    return 0.3 * np.sin(2 * np.pi * pitch * time) * np.minimum(1, 40 * (time + 0.002))


def read_aloud(text: str, pause: float = 0.35, edge: float = 0.5) -> bytes:
    noise = np.random.default_rng(0)
    parts = [np.zeros(int(edge * RATE))]
    for word in spoken(text).words:
        parts += [tone(word.key), np.zeros(int(pause * RATE))]
    sound = np.concatenate(parts + [np.zeros(int(edge * RATE))])
    return audio.wav_bytes(sound + noise.normal(0, 0.0005, len(sound)))


@pytest.fixture
def voices(tmp_path, monkeypatch):
    monkeypatch.setattr("AIEngine.config.Limits.min_free_bytes", 0)
    store = VoiceStore(tmp_path)
    store.create(1, "Asha")
    store.use(1, "user:1")
    return store


# ---- Text to spoken words ----

@pytest.mark.parametrize("text, said", [
    ("12 days", "twelve days"), ("1,250", "one thousand two hundred fifty"),
    ("12,00,000", "twelve lakh"), ("1,200,000", "one million two hundred thousand"),
    ("₹500", "five hundred rupees"), ("Rs. 5 lakh", "five lakh rupees"),
    ("₹1,50,000.50", "one lakh fifty thousand point five zero rupees"),
    ("8.5%", "eight point five percent"), ("9:30 AM", "nine thirty AM"),
    ("9:05", "nine zero five"), ("9:00", "nine"), ("226001", "two two six zero zero one"),
    ("007", "zero zero seven"), ("12/05/2026", "twelve, five, two thousand twenty six"),
    ("10-15 days", "ten to fifteen days"), ("98765-43210", None), ("-5", "minus five"),
    ("21st", "twenty first"), ("30th", "thirtieth"), ("well-known", "well known"),
    ("a.b@c.com", "a dot b at c dot com"), ("Don’t stop.", "Don't stop"),
    ("१२ दिन", "बारह दिन"), ("₹500 दिन", "पाँच सौ रुपये दिन"), ("8.5% ब्याज", "आठ दशमलव पाँच प्रतिशत ब्याज"),
    ("छुट्टी 12 दिन।", "छुट्टी बारह दिन"), ("1, 2 and 3", "one, two and three"),
    ("B12", "B twelve"), ("(optional) yes", "optional, yes"),
])
def test_numbers_and_symbols_become_words(text, said):
    speech = spoken(text)
    assert not speech.unknown
    if said is None:
        said = "nine eight seven six five, four three two one zero"
    assert speech.text() == said


def test_symbols_that_cannot_be_said_are_reported():
    assert spoken("x < 5 m²").unknown == ["<", "²"]
    assert len(HINDI) == len(set(HINDI)) == 100 and len(ONES) == 20


def test_every_number_is_said_in_one_way():
    """Two different numbers must never sound the same."""
    for hindi in (False, True):
        said = {tuple(number_words(n, hindi)) for n in range(20_000)}
        assert len(said) == 20_000
    assert number_words(12_34_56_789, True)[:2] == ["बारह", NAMES["crore"]]


def test_matching_keeps_different_words_apart():
    def keys(text):
        return [word.key for word in spoken(text).words]
    assert keys("IT team") != keys("it team")
    assert keys("ALL STAFF") == keys("all staff")
    assert keys("live") != keys("leave")
    assert keys("हज़ार पाँच") == keys("हजार पांच")


def test_transcript_must_be_what_was_said():
    for text in ("12 days", "५ दिन", "50% off", "a < b", "...", "word " * 301):
        with pytest.raises(VoiceError):
            transcript(text)
    assert transcript("Twelve days, sir.").words[1].show == "days"


# ---- Sound ----

def test_words_are_found_between_pauses():
    text = "staff get twelve paid holidays"
    sound = audio.prepare(audio.read_wav(read_aloud(text)))
    cuts, _ = audio.find_words(sound, text.split())
    place = 0.5
    for word, cut in zip(text.split(), cuts):
        length = len(tone(word)) / RATE
        assert cut.sure_start and cut.sure_end
        assert abs(cut.start / RATE - place) < 0.06
        assert abs(cut.end / RATE - place - length) < 0.06
        place += length + 0.35


def test_flowing_speech_is_only_estimated():
    text = "staff get twelve paid holidays"
    sound = audio.prepare(audio.read_wav(read_aloud(text, pause=0.02)))
    cuts, _ = audio.find_words(sound, text.split())
    assert cuts[0].sure_start and cuts[-1].sure_end
    assert not any(cut.sure_end for cut in cuts[:-1])
    # Tones have no speech sounds to recognise, so only the order can be checked here.
    assert all(a.start < a.end <= b.start + 1 for a, b in zip(cuts, cuts[1:]))


def test_bad_recordings_are_refused():
    quiet = np.zeros(RATE)
    noise = np.random.default_rng(0).normal(0, 0.1, RATE)
    loud = np.clip(8 * np.concatenate([quiet, tone("holiday"), quiet]), -1, 1)
    for sound in (quiet[:100], quiet, noise, loud):
        with pytest.raises(VoiceError):
            audio.prepare(sound.astype(np.float32))
    for data in (b"", b"RIFFxxxxWAVE", read_aloud("hello")[:60]):
        with pytest.raises(VoiceError):
            audio.prepare(audio.read_wav(data))
    with pytest.raises(VoiceError, match="do not fit"):
        audio.find_words(audio.prepare(audio.read_wav(read_aloud("yes"))), ["word"] * 40)


def test_sounds_follow_the_spelling_in_both_scripts():
    assert sounds("shift") == "SEFT" and sounds("make") == "NAT" and sounds("HR") == "ESAL"
    assert sounds("छुट्टी") == sounds("chhutti") and sounds("दिन") == sounds("din")
    for word in ("क", "y", "don't", "ß", "தமிழ்"):
        assert sounds(word)


def test_earlier_recordings_are_joined_by_weight():
    joined = combine([{"A": [10, [1.0], [1.0]]}, {"A": [30, [3.0], [9.0]], "S": [5, [2.0], [4.0]]}, {}])
    assert joined == {"A": [40, [2.5], [7.0]], "S": [5, [2.0], [4.0]]}


# ---- Speaking ----

def test_message_joins_the_right_words(voices):
    voices.add(1, "staff get twelve holidays", read_aloud("staff get twelve holidays"))
    voices.add(1, "paid", read_aloud("paid"))
    message = voices.speak(7, "Staff get 12 paid holidays.")
    sound = audio.read_wav(voices.message_path(7, message["messageId"]).read_bytes())
    # Each word must be heard in order: compare the pitch of every piece of sound.
    heard = []
    for start, end in audio._runs(audio._speech(audio._levels(sound))):
        piece = sound[start * audio.HOP:end * audio.HOP]
        spectrum = np.abs(np.fft.rfft(piece * np.hanning(len(piece)), RATE))
        heard.append(int(spectrum.argmax()))
    expected = [200 + sum(map(ord, w)) % 600 for w in "staff get twelve paid holidays".split()]
    assert len(heard) == 5 and all(abs(a - b) <= 8 for a, b in zip(heard, expected))


def test_nothing_is_left_out(voices):
    voices.add(1, "staff get holidays", read_aloud("staff get holidays"))
    result = voices.speak(1, "Staff never get 12 holidays")
    assert result["missing"] == ["never", "twelve"] and "messageId" not in result
    assert "symbols" in voices.speak(1, "staff < holidays")["problem"]


def test_longest_recorded_phrase_is_used(voices):
    for text in ("staff", "get", "holidays", "staff get holidays"):
        voices.add(1, text, read_aloud(text))
    [piece], missing = voices.plan(1, spoken("Staff get holidays").words)
    assert piece.count == 3 and not missing


def test_estimated_cuts_wait_until_confirmed(voices):
    text = "staff get twelve paid holidays"
    added = voices.add(1, text, read_aloud(text, pause=0.02))
    assert not added["checked"]
    assert voices.plan(1, spoken(text).words)[0]  # the whole recording needs no cut
    assert voices.plan(1, spoken("paid").words)[1] == ["paid"]
    voices.confirm(1, added["recordingId"])
    assert voices.plan(1, spoken("paid").words)[0]


def test_deleting_a_voice_removes_everything(voices, tmp_path):
    key = voices.add(1, "yes", read_aloud("yes"))["recordingId"]
    message = voices.speak(5, "yes")["messageId"]
    assert voices.message_path(6, message) is None  # another listener
    assert VoiceStore(tmp_path).speak(5, "yes")["messageId"]  # kept after a restart
    with pytest.raises(VoiceError):
        voices.recording_path(2, key)
    voices.delete(1, "user:1")
    assert voices.active() is None and voices.voices() == []
    assert voices.message_path(5, message) is None
    assert [p for p in (tmp_path / "Audio").rglob("*") if p.is_file()] == []
    assert "yes" not in (tmp_path / "Audit" / "voice.jsonl").read_text("utf-8")


def test_suggestions_teach_what_is_missing(voices):
    passages = [{"text": "Staff get 12 holidays. Staff work daily."}, {"text": "Is x < y?"}]
    first = suggest(voices, 1, passages)
    assert (first["total"], first["ready"]) == (2, 0)
    assert "Staff get twelve holidays" in first["prompts"] and NO_ANSWER in first["starters"]
    for text in first["prompts"]:
        transcript(text)  # a suggestion can be used as it is
        voices.add(1, text, read_aloud(text))
    second = suggest(voices, 1, passages)
    assert second["ready"] == 2 and second["prompts"] == []
    for text in first["starters"]:
        transcript(text)


# ---- Service ----

def test_voice_through_the_service(tmp_path, monkeypatch):
    from AIEngine.inference.answer import Answer
    monkeypatch.setattr("AIEngine.config.Limits.min_free_bytes", 0)

    class Bot:
        def ask(self, space, question, as_typed=False):
            return Answer(True, "Yes", conflict=question == "conflict")
    monkeypatch.setattr("AIEngine.api.answer.Bot.answerer", lambda self: Bot())
    client = TestClient(create_app(tmp_path, "k" * 32),
                        headers={"X-Engine-Key": "k" * 32, "X-Actor": "user:1"})

    def ask(question="x"):
        return client.post("/ask", json={"space": "company", "question": question, "userId": 4,
                                         "format": "voice"}).json()
    assert "No voice" in ask()["voice"]["problem"]
    upload = {"data": {"text": "yes"}, "files": {"file": ("a.wav", read_aloud("yes"))}}
    assert client.post("/voice/1/recordings", **upload).status_code == 400  # no consent yet
    assert client.post("/voice/1", json={"name": "Asha", "consent": "no"}).status_code == 400
    assert client.post("/voice/1", json={"name": "Asha", "consent": CONSENT}).status_code == 200
    key = client.post("/voice/1/recordings", **upload).json()["recordingId"]
    assert client.get(f"/voice/1/recordings/{key}").content[:4] == b"RIFF"
    assert client.get(f"/voice/2/recordings/{key}").status_code == 400
    assert client.get("/voice/1/prompts", params={"space": "company"}).json()["total"] == 0
    assert client.post("/knowledge/voices/1/use").status_code == 200
    assert client.get("/knowledge/voices").json()[0]["inUse"]
    message = ask()["voice"]["messageId"]
    url = f"/voice/messages/{message}"
    assert client.get(url, params={"userId": 4}).content[:4] == b"RIFF"
    assert client.get(url, params={"userId": 5}).status_code == 404
    assert "disagree" in ask("conflict")["voice"]["problem"]
    asked = ask()
    key, chat = asked["voice"]["messageId"], {"space": "company", "userId": 4}
    [turn] = client.get("/history", params={**chat, "chat": asked["chat"]}).json()
    assert turn["voice"]["messageId"] == key
    assert client.delete(f"/chats/{asked['chat']}", params=chat).status_code == 200
    assert client.get(f"/voice/messages/{key}", params={"userId": 4}).status_code == 404
    assert client.get(url, params={"userId": 4}).status_code == 200  # of another chat
    assert client.post("/knowledge/voices/off").status_code == 200
    assert client.delete("/knowledge/voices/1").status_code == 200
    assert client.get("/voice/1").json() == {"exists": False, "consent": CONSENT}

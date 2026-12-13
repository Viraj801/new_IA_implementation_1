import shutil

import pytest

from AIEngine.bundles import BundleError, DocumentInput, KnowledgeStore
from AIEngine.config import Limits
from AIEngine.retrieval import SearchEngine
from AIEngine.retrieval.words import words

TEXTS = ["Employees get 12 days of paid leave each year.",
         "The office opens at 9 in the morning.",
         "कर्मचारियों को साल में 12 छुट्टियाँ मिलती हैं।",
         "वेतन हर महीने की 5 तारीख को मिलता है।",
         "Travel bills above 12,000 rupees need approval from the manager."]


class Knowledge:
    def __init__(self, root):
        self.files = root / "files"
        self.files.mkdir()
        self.store = KnowledgeStore(root / "data", Limits(min_free_bytes=0))
        self.engine = SearchEngine(self.store)

    def teach(self, name, passages, space="company", bundle_id=None):
        path = self.files / f"{name}.txt"
        path.write_text("\n".join(passages), "utf-8")
        extracted = {"passages": [{"text": text} for text in passages]}
        bundle = self.store.create(space, name, [DocumentInput(path, extracted)],
                                   bundle_id).bundle_id
        self.store.set_active(bundle, True)
        return bundle

    def top(self, question, space="company"):
        results = self.engine.search(space, question)
        return results[0].passage["text"] if results else None


@pytest.fixture
def knowledge(tmp_path):
    return Knowledge(tmp_path)


@pytest.mark.parametrize("first, second", [
    ("छुट्टी", "chutti"), ("छुट्टियाँ", "chhutti"), ("कर्मचारी", "karamchari"),
    ("वेतन", "vetan"), ("महीना", "maheena"), ("पॉलिसी", "policy"), ("फ़ोन", "fon"),
    ("डॉक्टर", "doctor")])
def test_hindi_and_hinglish_share_a_sound(first, second):
    assert words(first)[0].sound == words(second)[0].sound


def test_word_forms():
    assert [w.exact for w in words("Policies, १२ and 12,000")] == ["policy", "12", "and", "12000"]
    assert words("leave")[0].sound != words("salary")[0].sound
    assert words("क़लम")[0] == words("कलम")[0]


@pytest.mark.parametrize("question, expected", [
    ("How many days of leave do employees get?", 0), ("When does the office open?", 1),
    ("chutti kitni milti hai", 2), ("छुट्टी कितनी मिलती है?", 2),
    ("vetan kab milta hai", 3), ("12000 bill approval", 4)])
def test_finds_the_right_passage(knowledge, question, expected):
    knowledge.teach("all", TEXTS)
    assert knowledge.top(question) == TEXTS[expected]


def test_coverage_shows_what_is_missing(knowledge):
    knowledge.teach("all", TEXTS)
    full = knowledge.engine.search("company", "paid leave days")[0]
    part = knowledge.engine.search("company", "office parking")[0]
    assert full.coverage == pytest.approx(1) and full.missing == []
    assert part.coverage < 0.5 and part.missing == ["parking"]
    assert knowledge.engine.search("company", "what is the?") == []
    assert knowledge.engine.search("company", "volcano") == []


def test_changes_are_searched_immediately(knowledge):
    bundle = knowledge.teach("a", [TEXTS[0]])
    other = knowledge.teach("b", [TEXTS[1]])
    assert knowledge.top("leave") == TEXTS[0]
    knowledge.teach("a", ["Employees get 15 days of leave."], bundle_id=bundle)
    assert knowledge.top("leave") == "Employees get 15 days of leave."
    knowledge.store.set_active(bundle, False)
    assert knowledge.top("leave") is None
    knowledge.store.set_active(bundle, True)
    knowledge.store.delete(bundle)
    assert knowledge.top("leave") is None and knowledge.top("office") == TEXTS[1]
    assert "leave" not in knowledge.engine._path("company").read_text("utf-8")
    assert knowledge.store.inspect(other)


def test_spaces_never_mix(knowledge):
    knowledge.teach("a", [TEXTS[0]])
    knowledge.teach("b", [TEXTS[1]], space="personal")
    assert knowledge.top("office") is None
    assert knowledge.top("office", "personal") == TEXTS[1]
    with pytest.raises(BundleError):
        knowledge.engine.search("../company", "office")


def test_damaged_or_missing_index_is_rebuilt(knowledge):
    knowledge.teach("all", TEXTS)
    knowledge.top("leave")
    path = knowledge.engine._path("company")
    for damage in (path.unlink, lambda: path.write_text("{broken")):
        damage()
        knowledge.engine = SearchEngine(knowledge.store)
        assert knowledge.top("leave") == TEXTS[0]


def test_index_folder_deleted_while_running(knowledge):
    knowledge.teach("a", [TEXTS[0]])
    assert knowledge.top("leave") == TEXTS[0]
    shutil.rmtree(knowledge.store.root / "SearchIndex")
    knowledge.teach("b", [TEXTS[1]])
    assert knowledge.top("office") == TEXTS[1]
    assert knowledge.engine._path("company").exists()


def test_synonyms(knowledge):
    knowledge.teach("all", TEXTS[:3])
    assert knowledge.top("vacation") is None
    knowledge.engine.set_synonyms("company", [["vacation", "paid leave"]])
    assert knowledge.top("vacation") == TEXTS[0]
    with pytest.raises(BundleError):
        knowledge.engine.set_synonyms("company", [["alone"]])

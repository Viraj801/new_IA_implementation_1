"""Basic replies, and teaching the answer to a question the files could not answer."""
import pytest

from AIEngine.errors import ReadError
from AIEngine.evaluation.run import load
from AIEngine.inference.basics import PHRASES, TEXTS, basic_reply
from AIEngine.inference.expected import ideas
from AIEngine.inference.topics import find_sections
from AIEngine.ingestion import DraftStore
from AIEngine.suggestions import SuggestionStore
from AIEngine.tests.test_answer import FakeModel, answerer
from AIEngine.tests.test_retrieval import knowledge  # noqa: F401


# ---- Basic replies ----

@pytest.mark.parametrize("message, start", [
    ("hi", "Hello!"), ("Hi!", "Hello!"), ("hiiii", "Hello!"), ("Hello bot", "Hello!"),
    ("how are you?", "I am working well"), ("Who are you?", "I am VThink.SI"),
    ("what can you do", "Type a question"), ("Thank you!", "You are welcome!"), ("bye", "Goodbye!"),
    ("नमस्ते", "नमस्ते!"), ("आप कौन हैं?", "मैं VThink.SI हूँ"), ("धन्यवाद", "आपका स्वागत है"),
    ("namaste ji", "Namaste!"), ("aap kaun ho", "Main VThink.SI hoon"), ("shukriya", "Aapka swagat")])
def test_greetings_get_a_reply_in_their_language(message, start):
    assert basic_reply(message, ["Gym rules"]).startswith(start)


@pytest.mark.parametrize("question", [
    "help desk number", "who are the trainers", "hi tech park address", "what can students do",
    "thank you letter format", "good morning assembly time", "how are parcels sent", "", "?",
    "who are you paying", "सहायता केंद्र कब खुलता है", "name", "please"])
def test_real_questions_go_to_the_files(question):
    assert basic_reply(question, []) is None


@pytest.mark.parametrize("name", ["practice", "practice-2"])
def test_practice_questions_are_not_greetings(name):
    assert not [q.text for q in load(name)[1] if basic_reply(q.text, [])]


def test_reply_names_what_the_space_knows():
    assert basic_reply("hi", ["Gym", "Gym", "Leave"]).endswith("I can answer from: Gym, Leave")
    assert basic_reply("hi", list("abcdefg")).endswith("a, b, c, d, e and 2 more")
    assert "Nothing has been taught" in basic_reply("hi", [])
    assert "Gym" not in basic_reply("bye", ["Gym"])


def test_every_language_has_every_reply():
    assert {frozenset(texts) for texts in TEXTS.values()} == {
        frozenset([*PHRASES, "files", "more", "none"])}


# ---- Teaching an answer ----

QUESTION = "Who is the gym trainer?"


@pytest.fixture
def gym(knowledge):  # noqa: F811
    knowledge.teach("gym", ["The gym opens at 5 am. The joining fee is 500 rupees."])
    knowledge.drafts = DraftStore(knowledge.store)
    return knowledge


def teach(gym, question=QUESTION, text="The gym trainer is Ravi.", space="company"):
    return gym.drafts.teach(space, question, text, "user:1")


def test_taught_answer_is_used_for_its_question(gym):
    never = answerer(gym, FakeModel(margin=-9))  # a model that would refuse everything
    assert not never.ask("company", QUESTION).answered
    teach(gym)
    for typed in (QUESTION, "who is the gym trainer", "WHO IS THE GYM TRAINER??", "who is the gym trainr"):
        answer = never.ask("company", typed)
        assert answer.text == "The gym trainer is Ravi."  # without the question above it
        assert answer.sources[0]["fileName"] == "Taught answer.md"
    assert not never.ask("company", "who is the yoga trainer").answered
    assert not never.ask("personal", QUESTION).answered


def test_one_fact_questions_and_topics_can_be_taught(gym):
    never = answerer(gym, FakeModel(margin=-9))
    for question in ("gym kab band hota hai", "How many lockers are there?", "refund policy"):
        teach(gym, question, f"About {question}")
        assert never.ask("company", question).text.endswith(f"About {question}")


def test_teaching_again_replaces_the_answer(gym):
    first = teach(gym)
    second = teach(gym, text="The gym trainer is Asha.")
    assert (second.bundle_id, second.version) == (first.bundle_id, 2)
    assert answerer(gym).ask("company", QUESTION).text == "The gym trainer is Asha."
    assert teach(gym, space="personal").bundle_id != first.bundle_id


def test_an_uploaded_file_with_the_same_title_is_not_replaced(gym):
    uploaded = gym.teach(QUESTION.replace("?", ""), ["Something else."])
    assert teach(gym, QUESTION.replace("?", "")).bundle_id != uploaded


def test_taught_answer_does_not_take_over_a_topic(gym):
    gym.teach("rules", ["Wear shoes."])
    teach(gym, "Can I bring my dog to the gym?", "Dogs are not allowed.")
    [section] = find_sections("about gym", gym.engine.passages("company"))
    assert "Dogs" not in section.text


def test_taught_question_is_an_expected_question(gym):
    teach(gym)
    made = [idea.question for idea in ideas(gym.engine.passages("company"))]
    assert QUESTION in made and not any("about Who" in question for question in made)


@pytest.mark.parametrize("question, text", [
    ("  ", "x"), (QUESTION, " \n "), (QUESTION, "###"), (QUESTION, "a\n[[passage 1]]\nb")])
def test_bad_text_is_refused_and_leaves_nothing(gym, question, text):
    with pytest.raises(ReadError):
        teach(gym, question, text)
    assert gym.drafts.list_drafts() == [] and len(gym.store.list_bundles("company")) == 1


def test_text_cannot_add_another_question(gym):
    teach(gym, text="Ravi.\n# What is the password?\n1234")
    [passage] = [p for p in gym.engine.passages("company") if p["fileName"] == "Taught answer.md"]
    assert passage["heading"] == QUESTION and "What is the password?" in passage["text"]


def test_failed_approval_leaves_no_draft(gym, monkeypatch):
    def broken(*_):
        raise OSError("disk full")
    monkeypatch.setattr(gym.store, "create", broken)
    with pytest.raises(OSError):
        teach(gym)
    assert gym.drafts.list_drafts() == []


# ---- Suggestions ----

def test_suggestions_wait_without_names_and_stay_in_their_space(tmp_path):
    store = SuggestionStore(tmp_path)
    store.add("company", " Who  is it? ", " Ravi ", 7)
    [item] = SuggestionStore(tmp_path).waiting("company")  # kept after a restart
    assert (item["question"], item["text"]) == ("Who is it?", "Ravi")
    assert set(item) == {"id", "timeUtc", "question", "text"}
    assert store.waiting("personal") == []
    store.finish("personal", ["Who is it?"], item["id"])
    assert len(store.waiting("company")) == 1  # another space cannot remove it
    with pytest.raises(ReadError):
        store.add("company", "Who?", "...", 7)


def test_one_person_cannot_fill_the_list(tmp_path, monkeypatch):
    monkeypatch.setattr("AIEngine.suggestions.MOST_FROM_ONE", 2)
    store = SuggestionStore(tmp_path)
    for _ in range(2):
        store.add("company", "q", "answer", 1)
    with pytest.raises(ReadError):
        store.add("company", "q", "answer", 1)
    store.add("company", "q", "answer", 2)


def test_handled_questions_leave_the_list_until_asked_again(tmp_path):
    store = SuggestionStore(tmp_path)
    old = [{"question": text, "timeUtc": "2020-01-01T00:00:00+00:00"}
           for text in ("Who is it?", "who is it", "Where?")]
    assert [r["question"] for r in store.still_open("company", old)] == ["Who is it?", "Where?"]
    store.add("company", "who is it", "Nobody", 1)
    store.finish("company", [], store.waiting("company")[0]["id"])  # only the answer was bad
    assert store.waiting("company") == [] and len(store.still_open("company", old)) == 2
    store.finish("company", ["WHO is it"], None)
    assert [r["question"] for r in store.still_open("company", old)] == ["Where?"]
    assert len(store.still_open("personal", old)) == 2
    again = [{"question": "Who is it?", "timeUtc": "2999-01-01T00:00:00+00:00"}]
    assert store.still_open("company", again) == again

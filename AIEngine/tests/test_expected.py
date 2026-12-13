"""Expected questions: well-formed, answered from the right place, and never out of date."""
import time

import pytest

from AIEngine.errors import ReadError
from AIEngine.inference import expected
from AIEngine.inference.expected import ExpectedQuestions, from_sentence, ideas, prepare, readable
from AIEngine.tests.test_answer import FakeModel, answerer
from AIEngine.tests.test_retrieval import knowledge  # noqa: F401


@pytest.mark.parametrize("sentence, question", [
    ("The gym opens at 5 am.", "When does the gym open?"),
    ("Classes start on Monday.", "When do classes start?"),
    ("A monthly membership costs 1,200 rupees.", "How much does a monthly membership cost?"),
    ("Employees get 12 days of leave.", "How many days do employees get?"),
    ("Dinner must be ordered before 5 pm.", "When must dinner be ordered?"),
    ("The swimming pool is closed on Wednesday.", "When is the swimming pool closed?"),
    ("Smoking is allowed only on the roof.", "Is smoking allowed?"),
    ("The joining fee is 500 rupees.", "What is the joining fee?"),
    ("The mill was built in 1956.", "When was the mill built?"),
    ("स्वास्थ्य केंद्र सुबह 8 बजे खुलता है और शाम 4 बजे बंद होता है।",
     "स्वास्थ्य केंद्र कितने बजे खुलता है?"),
    ("बच्चों का टीकाकरण हर बुधवार को होता है।", "बच्चों का टीकाकरण किस दिन होता है?"),
    ("परिषद की स्थापना सन् 1954 में हुई थी।", "परिषद की स्थापना किस वर्ष में हुई थी?"),
    ("Office subah 9 baje khulta hai.", "Office kitne baje khulta hai?")])
def test_question_from_a_sentence(sentence, question):
    assert from_sentence(sentence) == question


@pytest.mark.parametrize("sentence", [
    "It opens at 5 am.", "They get 12 days.", "उन्हें 1975 में सम्मान मिला था।", "Is it open at 5?",
    "Wash your hands.", "", "16 दिन तक |",
    "Rooms are ready from 1 pm and must be left by 11 am tomorrow or the day after or later still."])
def test_no_question_without_a_clear_subject(sentence):
    question = from_sentence(sentence)
    assert question in (None, "When are rooms ready?")


def test_damaged_text_is_not_readable():
    assert readable("When does the gym open?") and readable("बिल कितने दिन में आता है?")
    for text in ("What is the eo समय?", "What is the o भाषा?", "कितने दिन |?", "What is zqx vrrk plim?"):
        assert not readable(text)


def passage(text, document="d", **more):
    return {"text": text, "bundleId": "b", "documentId": document, "title": document,
            "fileName": f"{document}.md", **more}


def test_tables_and_single_lines():
    made = [idea.question for idea in ideas([
        passage("Name: Asha; Phone: 98; City: Indore"), passage("Phone: 108"), passage("जन्म: 1910")])]
    assert "What is the phone of Asha?" in made and "What is the phone?" in made
    assert not any("जन्म" in question for question in made)


def test_files_take_turns():
    big = [passage(f"Room {n} costs {n} rupees.", "big") for n in range(50)]
    made = [idea.passage["documentId"] for idea in ideas(big + [passage("Lunch costs 50 rupees.",
                                                                        "small")])]
    assert "small" in made[:4]


def test_headings_of_two_files_name_the_file():
    made = [idea.question for idea in ideas([passage("a b", "first", heading="SKILLS"),
                                             passage("c d", "second", heading="Skills")])]
    assert "Tell me about skills, first" in made and "Tell me about skills, second" in made


@pytest.fixture
def rules(knowledge):  # noqa: F811
    knowledge.teach("rules", ["The gym opens at 5 am. The joining fee is 500 rupees."])
    return knowledge


def waiting(questions, space="company"):
    for _ in range(200):
        ready, items = questions.look(space)
        if ready:
            return items
        time.sleep(0.02)
    raise AssertionError("not ready after 4 seconds")


def test_only_questions_answered_from_the_right_place_are_kept(rules):
    passages = rules.engine.passages("company")
    right = {item.question: item.answer.text
             for item in prepare(answerer(rules, FakeModel(place=0)), "company", passages)}
    assert right["When does the gym open?"] == "The gym opens at 5 am."
    assert "What is the joining fee?" not in right  # this stand-in model always takes sentence one
    refusing = answerer(rules, FakeModel(margin=-5))
    assert "When does the gym open?" not in {
        item.question for item in prepare(refusing, "company", passages)}


def test_answer_from_another_file_is_not_kept(rules):
    rules.teach("copy", ["The gym opens at 5 am."])
    bot, passages = answerer(rules), rules.engine.passages("company")
    for idea in ideas(passages):
        answer = bot.ask("company", idea.question, as_typed=True)
        same = answer.sources[0]["documentId"] == idea.passage["documentId"] \
            and answer.sources[0]["bundleId"] == idea.passage["bundleId"]
        assert same or not expected._is_right(answer, idea)
    places = {(item.question, item.answer.sources[0]["documentId"])
              for item in prepare(bot, "company", passages)}
    made_from = {(idea.question, idea.passage["documentId"]) for idea in ideas(passages)}
    assert places and places <= made_from


def test_limits(rules, monkeypatch):
    monkeypatch.setattr(expected, "MOST_TRIED", 1)
    assert len(list(prepare(answerer(rules), "company", rules.engine.passages("company")))) <= 1


def test_prepared_again_after_a_change_and_gone_after_delete(rules, tmp_path):
    bots = [answerer(rules)]
    questions = ExpectedQuestions(tmp_path, lambda: bots[0])
    assert "When does the gym open?" in {item.question for item in waiting(questions)}
    bundle = rules.teach("pool", ["Swimming is allowed on Sunday."])
    assert "When is swimming allowed?" in {item.question for item in waiting(questions)}
    rules.store.delete(bundle)
    assert "When is swimming allowed?" not in {item.question for item in waiting(questions)}
    bots[0] = answerer(rules, FakeModel(margin=-5))
    bots[0].checkpoint.version = "newer"  # another model prepares its own answers
    assert "When does the gym open?" not in {item.question for item in waiting(questions)}
    assert waiting(questions, "personal") == []


def test_hide_show_add_and_remove(rules, tmp_path):
    def new():
        return ExpectedQuestions(tmp_path, lambda: bot)
    bot = answerer(rules)
    questions = new()
    waiting(questions)
    gym = "When does the gym open?"
    questions.change("company", gym, "hide")
    waiting(again := new())  # kept after a restart
    assert gym not in again.shown("company")[1]
    assert gym not in again.related("company", "gym open")
    again.change("company", gym, "show")
    assert gym in again.shown("company")[1]
    again.change("company", "gym  fee", "add")
    again.change("company", "volcano", "add")
    shown = again.shown("company")[1]
    assert shown[0] == "gym fee" and "volcano" not in shown  # people get no dead ends
    assert [item.answer.answered for item in again.look("company")[1][:2]] == [True, False]
    assert "volcano" not in {item.question for item in waiting(again, "personal")}
    again.change("company", "gym fee", "remove")
    assert "gym fee" not in again.shown("company")[1]
    with pytest.raises(ReadError):
        again.change("company", " ?? ", "add")


def test_related_questions_share_words(rules, tmp_path):
    questions = ExpectedQuestions(tmp_path, lambda: bot)
    bot = answerer(rules)
    assert questions.related("company", "gym") == []  # never waits
    waiting(questions)
    assert "When does the gym open?" in questions.related("company", "is the gym free")
    assert questions.related("company", "volcano") == []
    assert questions.related("personal", "gym") == []


def test_a_problem_does_not_hang_the_page(rules, tmp_path, monkeypatch, capsys):
    def broken(*_):
        raise RuntimeError("broken")
    monkeypatch.setattr(expected, "prepare", broken)
    bot = answerer(rules)
    assert waiting(ExpectedQuestions(tmp_path, lambda: bot)) == []
    assert "broken" in capsys.readouterr().err

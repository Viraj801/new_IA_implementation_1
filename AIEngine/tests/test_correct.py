"""Spelling and simple grammar of a question, and above all what must not change."""
import pytest

from AIEngine.evaluation.run import load, teach
from AIEngine.inference.correct import Corrector, distance
from AIEngine.tests.test_answer import FakeModel, answerer
from AIEngine.tests.test_retrieval import knowledge  # noqa: F401

PASSAGES = [
    {"text": "Viraj worked at Sunrise as an engineer. Knows SQL. Address: Indore. The office opens "
             "at 9 am. The library closes at 5. Experience of 2 years. Employees get 12 days of "
             "holidays. The membership fee is refunded.",
     "heading": "TECHNICAL SKILLS", "fileName": "Viraj_Resume.pdf", "title": "Viraj resume"},
    {"text": "A locker is free. HOW TO PAY with HRMQ", "fileName": "b.md", "title": "b"},
    {"text": "कार्यालय सुबह 9 बजे खुलता है। पंजीकरण शुल्क 250 रुपये है। office subah khulta hai",
     "heading": "छुट्टियाँ", "fileName": "a.md", "title": "a"}]
corrector = Corrector(PASSAGES)


@pytest.mark.parametrize("typed, corrected", [
    ("wat is tecnical skils", "What are technical skills?"),
    ("whats teh experiance of viraj", "What is the experience of Viraj?"),
    ("who is virja", "Who is Viraj?"), ("who is viraaj", "Who is Viraj?"),
    ("emploees holidays", "Employees holidays"),
    ("how much days of holidays", "How many days of holidays?"),
    ("how many does membership cost", "How much does membership cost?"),
    ("when office opens", "When does office open?"),
    ("does the office opens at 9", "Does the office open at 9?"),
    ("is a employee allowed", "Is an employee allowed?"),
    ("i want a hour", "I want an hour"), ("an university", "A university"),
    ("how to pay for a lockr with hrmq", "How to pay for a locker with HRMQ?"),
    ("what is is the address", "What is the address?"),
    ("ofice kab khulta hai", "Office kab khulta hai?"),
    ("पंजिकरण शुल्क कितना है", "पंजीकरण शुल्क कितना है?")])
def test_mistakes_are_corrected(typed, corrected):
    assert corrector.correct(typed) == corrected


@pytest.mark.parametrize("question", [
    "what is the address", "What is the address?", "technical skills", "who is viraj",
    "who is virat", "who is rahul sharma",          # another person, not a wrong spelling
    "office kab khulti hai", "कार्यालय कब खुलती है",     # another correct form of the word
    "do do din ki holidays", "kya kya milta hai", "कौन कौन आता है",             # saying a word twice is correct Hindi
    "salary of drivers", "leave 2091", "sql", "x9b7", "", "???"])
def test_correct_or_unknown_words_stay(question):
    assert corrector.correct(question) is None


def test_two_equally_close_words_are_not_guessed():
    assert Corrector([{"text": "trainer brainer", "fileName": "a.md", "title": "a"},
                      ]).correct("trainr") == "Trainer"
    assert Corrector([{"text": "staple stable", "fileName": "a.md", "title": "a"},
                      ]).correct("stakle") is None


def test_words_with_the_same_meaning_are_known():
    assert Corrector([], [["remuneration", "pay"]]).correct("remuneratoin") == "Remuneration"


def test_distance():
    assert [distance(a, "skills", 2) for a in ("skills", "skils", "sklils", "skulls")] \
        == [0, 1, 1, 1]
    assert distance("sky", "skills", 2) > 2


@pytest.mark.parametrize("name", ["practice", "practice-2"])
def test_practice_questions_do_not_change(name, tmp_path):
    documents, questions = load(name)
    real = Corrector(teach(documents, tmp_path).passages("exam"))
    assert [q.text for q in questions if real.correct(q.text)] == []


def test_answer_shows_the_correction_and_can_skip_it(knowledge):  # noqa: F811
    knowledge.teach("rules", ["Employees get 12 days of holidays."])
    bot = answerer(knowledge, FakeModel())
    answer = bot.ask("company", "holidasy")
    assert answer.answered and answer.understood == "Holidays"
    typed = bot.ask("company", "holidasy", as_typed=True)
    assert not typed.answered and typed.understood is None
    assert bot.ask("company", "holidays").understood is None


def test_correction_follows_the_files(knowledge):  # noqa: F811
    knowledge.teach("rules", ["Employees get 12 days of holidays."])
    bot = answerer(knowledge, FakeModel())
    assert bot.ask("company", "emploees").understood == "Employees"
    assert bot.ask("company", "parkng").understood is None
    knowledge.teach("cars", ["The parking is free."])
    assert bot.ask("company", "parkng").understood == "Parking"
    assert bot.ask("personal", "parkng").understood is None  # words of another space stay private
    knowledge.engine.set_synonyms("company", [["parking", "garage"]])
    assert bot.ask("company", "garge").understood == "Garage"

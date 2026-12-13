"""A topic gets the whole section; a question for one fact does not."""
import pytest

from AIEngine.bundles import DocumentInput
from AIEngine.inference.answer import NO_ANSWER
from AIEngine.inference.topics import MOST_WORDS, find_sections
from AIEngine.ingestion import read_document
from AIEngine.ingestion.pdf_text import split_headings
from AIEngine.tests.test_answer import FakeModel, answerer
from AIEngine.tests.test_ingestion import text_pdf
from AIEngine.tests.test_retrieval import knowledge  # noqa: F401

LINES = ["ASHA VERMA", "Electrician, Indore", "PROFESSIONAL SUMMARY",
         "Electrician with 6 years of work in factories.", "TECHNICAL SKILLS",
         "Wiring, motors, panels", "Solar pumps", "PROFESSIONAL EXPERIENCE",
         "Worked at Sunrise Mills from 2019."]
PAGE_TWO = ["Trained three new workers.", "EDUCATION", "ITI Indore 2018"]


@pytest.fixture
def resume(knowledge, tmp_path):  # noqa: F811
    path = text_pdf(tmp_path / "Asha_Verma_Resume.pdf", LINES, PAGE_TWO)
    bundle = knowledge.store.create("company", "Staff", [DocumentInput(path, read_document(path))])
    knowledge.store.set_active(bundle.bundle_id, True)
    return knowledge


def ask(knowledge, question, **model):  # noqa: F811
    return answerer(knowledge, FakeModel(**model)).ask("company", question)


@pytest.mark.parametrize("question", [
    "technical skills", "asha technical skills", "what are the skills of asha",
    "asha professional technical skills", "asha ki skills batao", "Asha skills in detail"])
def test_topic_gets_its_whole_section(resume, question):
    answer = ask(resume, question)
    assert answer.text == "TECHNICAL SKILLS\nWiring, motors, panels\nSolar pumps"
    assert answer.sources[0]["heading"] == "TECHNICAL SKILLS" and answer.sources[0]["page"] == 1


def test_different_topics_get_different_answers(resume):
    texts = {ask(resume, topic).text for topic in ("about asha", "skills", "education",
                                                   "professional experience")}
    assert len(texts) == 4


@pytest.mark.parametrize("question", ["about asha", "who is asha", "asha verma in details"])
def test_file_name_gets_the_beginning(resume, question):
    text = ask(resume, question).text
    assert text.startswith("ASHA VERMA\nElectrician, Indore\nPROFESSIONAL SUMMARY\n")
    assert "Wiring" not in text


def test_section_continues_on_the_next_page(resume):
    text = ask(resume, "professional experience").text
    assert "Sunrise Mills" in text and "Trained three new workers." in text
    assert "ITI" not in text


def test_model_chooses_between_equal_sections(resume):
    class Choosy(FakeModel):
        def choose(self, hidden, tokens):
            scores = super().choose(hidden, tokens)
            scores[-1] += 3  # the last section shown to the model
            scores[-1, -1] = 0.0
            return scores
    first = ask(resume, "professional").text
    second = answerer(resume, Choosy()).ask("company", "professional").text
    assert first.startswith("PROFESSIONAL SUMMARY") and second.startswith("PROFESSIONAL EXPERIENCE")


@pytest.mark.parametrize("question", [
    "when did asha get her education", "how many skills", "asha ki education kab hui",
    "is professional experience needed", "what professional experience is needed",
    "asha education certificate", "what education is needed for a doctor", "asha salary", "hi", ""])
def test_questions_and_unknown_topics_get_no_section(resume, question):
    assert find_sections(question, resume.engine.passages("company")) == []


def test_unknown_topic_is_refused(resume):
    assert ask(resume, "asha salary", margin=-9).text == NO_ANSWER


def test_topics_stay_inside_their_space(resume):
    assert ask(resume, "skills").answered
    assert not answerer(resume).ask("personal", "skills").answered


def test_the_file_name_counts_for_every_section(resume):
    [first, *_] = resume.engine.search("company", "asha motors")
    assert first.coverage == 1 and first.passage["heading"] == "TECHNICAL SKILLS"


def test_long_section_is_cut():
    passages = [{"text": "word " * 100, "heading": "Rules", "fileName": "a.md", "title": "a",
                 "bundleId": "b", "documentId": "d"}] * 5
    [section] = find_sections("rules", passages)
    assert section.text.endswith("…") and len(section.text.split()) <= MOST_WORDS + 2


def test_closest_heading_wins():
    passages = [{"text": heading, "heading": heading, "fileName": "a.md", "title": "a",
                 "bundleId": "b", "documentId": "d"} for heading in ("Skills of trainers", "Skills")]
    assert [section.heading for section in find_sections("skills", passages)] == ["Skills"]


def test_headings_are_not_invented():
    for line in ("HTML, CSS, SQL", "SQL CSS", "CALL 98765 NOW", "Normal short line", "WARNING."):
        assert split_headings([line, "text"], set()) == [(None, [line, "text"])]
    shouting = ["DO NOT ENTER", "DANGER INSIDE", "KEEP OUTSIDE"]
    assert split_headings(shouting, set()) == [(None, shouting)]
    assert split_headings(["Leave policy", "text"], {"Leavepolicy"})[1] == ("Leave policy", ["text"])


def test_larger_letters_make_a_heading(tmp_path):
    path = text_pdf(tmp_path / "a.pdf", [") Tj /F1 18 Tf (Leave policy) Tj T* /F1 12 Tf (",
                                         "Employees get twelve days of paid leave each year."])
    assert read_document(path)["passages"][0]["heading"] == "Leave policy"

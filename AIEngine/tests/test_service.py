import time

import pytest
from fastapi.testclient import TestClient

from AIEngine.ingestion import ReadError
from AIEngine.api.knowledge import safe_name
from AIEngine.service import create_app

KEY = "k" * 32


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("AIEngine.config.Limits.min_free_bytes", 0)
    return TestClient(create_app(tmp_path / "data", KEY),
                      headers={"X-Engine-Key": KEY, "X-Actor": "user:1"})


def upload(client, name="rules.md", text="# Leave\n\nTwelve dayz of leave.", space="company"):
    return client.post("/knowledge/drafts", data={"space": space, "title": "Rules"},
                       files=[("files", (name, text.encode(), "text/plain"))])


def test_key_is_required(client):
    for key in ("", "x" * 32):
        assert client.get("/health", headers={"X-Engine-Key": key}).status_code == 401
    assert client.get("/health").json() == {"ok": True, "modelReady": False}
    with pytest.raises(ValueError):
        create_app(None, "short")


def test_teach_check_approve_and_manage(client):
    draft = upload(client).json()["draftId"]
    assert client.get("/knowledge/drafts").json()[0]["files"] == ["rules.md"]
    [document] = client.get(f"/knowledge/drafts/{draft}").json()["documents"]
    assert document["passages"] == [{"place": "Leave", "text": "Twelve dayz of leave."}]
    path = f"/knowledge/drafts/{draft}/files/1"
    assert client.put(path, json={"texts": ["a", "b"]}).status_code == 400
    assert client.put(path, json={"texts": ["[[passage 1]]"]}).status_code == 400
    assert client.put(path, json={"texts": ["Twelve days of leave."]}).status_code == 200
    [document] = client.get(f"/knowledge/drafts/{draft}").json()["documents"]
    assert document["passages"][0]["text"] == "Twelve days of leave."
    bundle = client.post(f"/knowledge/drafts/{draft}/approve").json()["bundleId"]
    assert client.get("/knowledge/bundles").json()[0]["active"]
    assert client.post(f"/knowledge/bundles/{bundle}/deactivate").status_code == 200
    assert client.post(f"/knowledge/bundles/{bundle}/explode").status_code == 422
    exported = client.get(f"/knowledge/bundles/{bundle}/export").content
    assert client.delete(f"/knowledge/bundles/{bundle}").status_code == 200
    imported = client.post("/knowledge/bundles/import", files={"file": ("a.vkb", exported)})
    assert imported.json()["bundleId"] == bundle


def test_emptied_passage_can_be_restored(client):
    draft = upload(client).json()["draftId"]
    path = f"/knowledge/drafts/{draft}/files/1"
    client.put(path, json={"texts": [""]})
    assert "no text" in client.post(f"/knowledge/drafts/{draft}/approve").json()["error"]
    assert client.put(path, json={"texts": ["Back again."]}).status_code == 200


def test_problems_have_clear_messages(client):
    assert "not supported" in upload(client, "a.exe").json()["error"]
    assert "Invalid knowledge space" in upload(client, space="../x").json()["error"]
    assert client.get("/knowledge/drafts/draft_000000000000").status_code == 400
    answer = client.post("/ask", json={"space": "company", "question": "leave?", "userId": 1})
    assert answer.status_code == 503 and answer.json()["code"] == "model_not_ready"
    assert client.get("/expected", params={"space": "company"}).status_code == 503


def test_conversations_stay_with_their_user(client, monkeypatch):
    from AIEngine.inference.answer import Answer

    class Bot:
        def ask(self, space, question, as_typed=False):
            known = question == "known"
            return Answer(known, "Yes." if known else "No.", reason="" if known else "why")
    monkeypatch.setattr("AIEngine.api.answer.Bot.answerer", lambda self: Bot())
    for user, question in ((1, "known"), (1, "unknown"), (2, "other")):
        client.post("/ask", json={"space": "company", "question": question, "userId": user})

    def history(**params):
        return [r["question"] for r in client.get("/history", params=params).json()]
    assert sorted(history(space="company", userId=1)) == ["known", "unknown"]
    assert history(space="personal", userId=1) == []
    refused = client.get("/knowledge/spaces/company/unanswered").json()
    assert {r["question"] for r in refused} == {"unknown", "other"}
    assert set(refused[0]) == {"timeUtc", "question", "reason"}


def test_corrected_and_expected_questions(client, monkeypatch):
    from AIEngine.tests.test_answer import FakeModel
    from AIEngine.inference.answer import Answerer
    from AIEngine.neural_network.checkpoint import Checkpoint
    from AIEngine.tokenizer import Tokenizer
    made = {}

    def stand_in(self):
        return made.setdefault(1, Answerer(self.search, Checkpoint("test", FakeModel(), Tokenizer(),
                                                                   {}, {})))
    monkeypatch.setattr("AIEngine.api.answer.Bot.answerer", stand_in)
    draft = upload(client, "gym.md", "The gym opens at 5 am.", space="company")
    client.post(f"/knowledge/drafts/{draft.json()['draftId']}/approve")
    url, gym = "/knowledge/spaces/company/questions", "When does the gym open?"
    for _ in range(200):
        page = client.get(url).json()
        if page["ready"]:
            break
        time.sleep(0.02)
    item = next(item for item in page["items"] if item["question"] == gym)
    assert item["text"] == "The gym opens at 5 am." and item["sources"][0]["fileName"] == "gym.md"
    assert not item["hidden"] and not item["added"]
    assert gym in client.get("/expected", params={"space": "company"}).json()["questions"]
    assert client.get("/expected", params={"space": "personal"}).json()["questions"] == []

    def ask(question, **more):
        return client.post("/ask", json={"space": "company", "question": question, "userId": 1,
                                         **more}).json()
    assert ask("gym opnes")["understood"] == "Gym opens"
    assert "understood" not in ask("gym opnes", asTyped=True)
    refused = ask("gym 1999")
    assert not refused["answered"] and gym in refused["suggestions"]
    history = client.get("/history", params={"space": "company", "userId": 1}).json()
    assert [item.get("understood") for item in history].count("Gym opens") == 1
    assert client.post(url, json={"question": gym, "action": "hide"}).status_code == 200
    assert gym not in client.get("/expected", params={"space": "company"}).json()["questions"]
    assert client.post(url, json={"question": gym, "action": "erase"}).status_code == 422


def test_greeting_and_teaching_from_a_question(client, monkeypatch):
    from AIEngine.inference.answer import Answerer
    from AIEngine.neural_network.checkpoint import Checkpoint
    from AIEngine.tests.test_answer import FakeModel
    from AIEngine.tokenizer import Tokenizer

    def ask(question):
        return client.post("/ask", json={"space": "company", "question": question, "userId": 1}).json()
    hello = ask("Hi")  # works before any model is ready
    assert hello["answered"] and "How can I help you?" in hello["text"] and hello["sources"] == []
    made = {}
    monkeypatch.setattr("AIEngine.api.answer.Bot.answerer", lambda self: made.setdefault(1, Answerer(
        self.search, Checkpoint("test", FakeModel(margin=-9), Tokenizer(), {}, {}))))

    space, question = "/knowledge/spaces/company", "Who is the trainer?"
    assert not ask(question)["answered"]
    assert [r["question"] for r in client.get(f"{space}/unanswered").json()] == [question]
    sent = {"space": "company", "question": question, "text": "Ravi is the trainr.", "userId": 2}
    assert client.post("/suggestions", json=sent).status_code == 200
    assert client.post("/suggestions", json={**sent, "text": "x" * 2001}).status_code == 422
    assert not ask(question)["answered"]  # not used before it is approved
    assert client.get("/knowledge/bundles").json() == []
    [item] = client.get(f"{space}/suggestions").json()
    body = {"question": question, "text": "Ravi is the trainer.", "suggestion": item["id"]}
    assert client.post(f"{space}/teach", json=body).status_code == 200
    assert client.get(f"{space}/suggestions").json() == []
    assert client.get(f"{space}/unanswered").json() == []
    assert ask(question)["text"] == "Ravi is the trainer."
    assert client.get("/knowledge/history").json()["entries"][-1]["actor"] == "user:1"
    assert question not in ask("hello")["text"]  # a taught question is not a file name
    ask("Where is it?")
    assert client.post(f"{space}/dismiss", json={"question": "where is it"}).status_code == 200
    assert client.get(f"{space}/unanswered").json() == []


def test_safe_names():
    assert safe_name(r"..\..\evil.pdf") == "evil.pdf"
    assert safe_name("छुट्टी: नियम?.docx") == "छुट्टी_ नियम_.docx"
    assert safe_name("con.txt") == "_con.txt"
    for name in ("", "..", ".pdf", "a.exe"):
        with pytest.raises(ReadError):
            safe_name(name)

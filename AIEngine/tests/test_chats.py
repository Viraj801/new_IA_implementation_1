"""Separate chats of each person in each space."""
import json

import pytest

from AIEngine.conversations import EARLIER, GREETING, ConversationStore


@pytest.fixture
def store(tmp_path):
    return ConversationStore(tmp_path)


def ask(store, question, chat=None, user=1, space="company", answered=True, **more):
    return store.add(user, {"space": space, "question": question, "answered": answered, **more}, chat)


def questions(store, chat, user=1, space="company"):
    return [record["question"] for record in store.history(user, space, chat)]


def titles(store, user=1, space="company"):
    return [chat["title"] for chat in store.chats(user, space)]


def test_each_chat_holds_its_own_questions(store):
    leave = ask(store, "How many days of leave?")
    gym = ask(store, "When does the gym open?")
    assert ask(store, "And for new staff?", leave) == leave != gym
    assert questions(store, leave) == ["How many days of leave?", "And for new staff?"]
    assert questions(store, gym) == ["When does the gym open?"]
    assert titles(store) == ["How many days of leave?", "When does the gym open?"]  # used last first
    assert len(store.history(1, "company", leave, limit=1)) == 1


def test_chats_stay_with_their_person_and_space(store):
    chat = ask(store, "mine")
    ask(store, "theirs", chat, user=2)
    ask(store, "other space", chat, space="personal")
    store.rename(2, "company", chat, "Their name")
    assert questions(store, chat) == ["mine"] and titles(store) == ["mine"]
    store.delete(2, "company", chat)
    assert questions(store, chat) == ["mine"]
    store.delete(1, "company", chat)
    assert questions(store, chat) == [] and questions(store, chat, space="personal") == ["other space"]


def test_a_greeting_names_a_chat_only_when_alone(store):
    chat = ask(store, "hi", modelVersion=GREETING)
    assert titles(store) == ["hi"]
    ask(store, "x" * 200, chat)
    assert titles(store) == ["x" * 80]


def test_rename_and_delete(store):
    chat = ask(store, "secret question", answered=False)
    kept = ask(store, "other question", answered=False)
    store.rename(1, "company", chat, "  Secret \n name ")
    assert "Secret name" in titles(store)
    [file] = store.folder.glob("*/user_1.jsonl")
    with open(file, "a", encoding="utf-8") as output:
        output.write('{"cut short\n')
    assert [record["question"] for record in store.delete(1, "company", chat)] == ["secret question"]
    everything = "".join(path.read_text("utf-8") for path in store.folder.rglob("*") if path.is_file())
    assert "ecret" not in everything and "cut short" in everything
    assert [record["question"] for record in store.unanswered("company")] == ["other question"]
    assert questions(store, kept) == ["other question"] and titles(store) == ["other question"]


def test_questions_from_before_there_were_chats(store):
    file = store.folder / "2026-11" / "user_1.jsonl"
    file.parent.mkdir(parents=True)
    file.write_text("".join(json.dumps({"timeUtc": f"2026-11-0{day}T10:00:00+00:00", "space": "company",
                                        "question": f"old {day}", "answered": True}) + "\n"
                            for day in (1, 2)), "utf-8")
    new = ask(store, "new")
    assert [chat["chat"] for chat in store.chats(1, "company")] == [new, EARLIER]
    assert titles(store) == ["new", "Earlier questions"]
    ask(store, "continued", EARLIER)
    assert questions(store, EARLIER) == ["old 1", "old 2", "continued"]
    store.delete(1, "company", EARLIER)
    assert titles(store) == ["new"]


def test_requests_refuse_other_names(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from AIEngine.service import create_app
    monkeypatch.setattr("AIEngine.config.Limits.min_free_bytes", 0)
    client = TestClient(create_app(tmp_path, "k" * 32), headers={"X-Engine-Key": "k" * 32})
    me = {"space": "company", "userId": 1}
    first = client.post("/ask", json={**me, "question": "hi"}).json()["chat"]
    assert client.post("/ask", json={**me, "question": "bye", "chat": first}).json()["chat"] == first
    [turn, _] = client.get("/history", params={**me, "chat": first}).json()
    assert turn["question"] == "hi"
    assert client.put(f"/chats/{first}", json={**me, "title": "Greetings"}).status_code == 200
    assert client.get("/chats", params=me).json()[0]["title"] == "Greetings"
    for title in ("", "  ", "x" * 81):
        assert client.put(f"/chats/{first}", json={**me, "title": title}).status_code == 422
    for wrong in ("chat_1", "chat_0123456789ab\n", "other"):
        assert client.post("/ask", json={**me, "question": "hi", "chat": wrong}).status_code == 422
    assert client.delete("/chats/other", params=me).status_code == 422
    assert client.delete(f"/chats/{first}", params=me).status_code == 200
    assert client.get("/chats", params=me).json() == []

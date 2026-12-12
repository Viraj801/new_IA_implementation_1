import os
import shutil

import pytest
from fastapi.testclient import TestClient

from AIEngine.backup import BackupStore, vault
from AIEngine.backup.store import switch, unpack
from AIEngine.bundles import BundleError, DocumentInput, KnowledgeStore, create_bundle
from AIEngine.ingestion import DraftStore
from AIEngine.ledger import Ledger, open_store
from AIEngine.retrieval import SearchEngine
from AIEngine.service import create_app


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr("AIEngine.config.Limits.min_free_bytes", 0)
    return open_store(tmp_path / "data")


def teach(store, tmp_path, text="Twelve days of leave.", bundle=None, name="rules"):
    source = tmp_path / f"{name}.txt"
    source.write_text(text)
    drafts = DraftStore(store)
    return drafts.approve(drafts.create("company", name, [source], bundle), "user:1").bundle_id


def chain(store):
    [path] = store.ledger.folder.rglob("*.jsonl")
    return path


def found(store):
    return [r.passage["text"] for r in SearchEngine(store).search("company", "leave days")]


def test_every_change_is_signed_and_linked(store, tmp_path):
    bundle = teach(store, tmp_path)
    teach(store, tmp_path, "Fifteen days of leave.", bundle)
    store.rollback(bundle)
    store.set_active(bundle, False)
    store.set_active(bundle, True)
    assert found(store) == ["Twelve days of leave."]
    store.delete(bundle)
    entries = store.ledger.entries()
    assert [e["counter"] for e in entries] == list(range(len(entries), 0, -1))
    assert entries[0]["action"] == "delete" and entries[0]["deleted"]
    again = open_store(store.root)
    assert again.ledger.problem() is None and len(again.ledger.entries()) == len(entries)


def test_a_replaced_bundle_is_never_used(store, tmp_path):
    """A false file with correct checksums of its own must still be refused."""
    bundle = teach(store, tmp_path)
    [path] = store.active_paths("company")
    fake = tmp_path / "fake.txt"
    fake.write_text("Ninety days of leave.")
    false = tmp_path / "false.qkb"
    create_bundle(false, bundle, "company", "rules", [DocumentInput(fake)], 1)
    shutil.copyfile(false, path)
    for opened in (store, open_store(store.root)):
        assert opened.active_paths("company") == [] and found(opened) == []
        assert "outside VThink.SI" in opened.list_bundles()[0]["problem"]
        with pytest.raises(BundleError, match="outside"):
            opened.set_active(bundle, True)
    store.delete(bundle)  # it can still be removed
    assert store.list_bundles() == []


def test_a_changed_catalog_is_noticed(store, tmp_path):
    bundle = teach(store, tmp_path)
    old = store.catalog_path.read_text("utf-8")
    store.set_active(bundle, False)
    store.catalog_path.write_text(old, "utf-8")  # switched on without permission
    assert store.active_paths("company") == []
    store.set_active(bundle, True)
    [kept] = store.active_paths("company")
    copy = tmp_path / "copy.qkb"
    shutil.copyfile(kept, copy)
    old = store.catalog_path.read_text("utf-8")
    store.delete(bundle)
    shutil.copyfile(copy, kept)
    store.catalog_path.write_text(old, "utf-8")  # deleted knowledge brought back
    assert store.active_paths("company") == []


def test_any_changed_part_of_the_history_is_noticed(store, tmp_path):
    teach(store, tmp_path)
    path = chain(store)
    good = path.read_bytes()
    for place in range(0, len(good), 7):
        path.write_bytes(good[:place] + bytes([good[place] ^ 1]) + good[place + 1:])
        assert Ledger(store.root).problem(), place
    lines = good.splitlines(keepends=True)
    assert len(lines) >= 2
    for bad in (lines[:-1], lines[1:], lines[::-1], lines + lines[-1:], []):
        path.write_bytes(b"".join(bad))
        assert Ledger(store.root).problem()
        assert open_store(store.root).active_paths("company") == []
    path.write_bytes(good)
    assert Ledger(store.root).problem() is None


def test_history_from_an_unknown_pc_is_refused(store, tmp_path, monkeypatch):
    teach(store, tmp_path)
    with monkeypatch.context() as patch:
        patch.setenv("QKEYAI_KEY_FOLDER", str(tmp_path / "stranger"))
        other = open_store(tmp_path / "other")
        teach(other, tmp_path, "Ninety days of leave.", name="false")
        shutil.copyfile(chain(other), chain(store).with_name(chain(other).name))
    assert "unknown PC" in Ledger(store.root).problem()


def test_a_stopped_write_is_repaired(store, tmp_path):
    bundle = teach(store, tmp_path)
    with open(chain(store), "ab") as output:
        output.write(b'{"entry":{"acti')
    assert store.ledger.problem() is None and store.active_paths("company")
    store.set_active(bundle, False)
    assert Ledger(store.root).problem() is None


def test_two_programs_share_one_history(store, tmp_path):
    other = open_store(store.root)
    bundle = teach(store, tmp_path)
    other.set_active(bundle, False)
    store.set_active(bundle, True)
    assert other.active_paths("company") == store.active_paths("company") != []
    assert Ledger(store.root).problem() is None


def test_existing_knowledge_is_taken_into_the_history(store, tmp_path):
    plain = KnowledgeStore(tmp_path / "old")
    bundle = teach(plain, tmp_path)
    teach(plain, tmp_path, "Fifteen days of leave.", bundle)
    signed = open_store(plain.root)
    assert found(signed) == ["Fifteen days of leave."]
    signed.rollback(bundle)
    assert found(signed) == ["Twelve days of leave."]


def test_accept_switches_everything_off_first(store, tmp_path):
    bundle = teach(store, tmp_path)
    chain(store).write_bytes(b"")
    with pytest.raises(BundleError, match="history"):
        store.set_active(bundle, True)
    store.accept_history()
    assert store.ledger.problem() is None and store.active_paths("company") == []
    store.set_active(bundle, True)
    assert found(store) == ["Twelve days of leave."]


def test_a_changed_search_index_is_rebuilt(store, tmp_path):
    teach(store, tmp_path)
    assert found(store) == ["Twelve days of leave."]
    [index] = (store.root / "SearchIndex").rglob("space_*.json")
    index.write_text(index.read_text("utf-8").replace("Twelve", "Ninety"), "utf-8")
    assert found(store) == ["Twelve days of leave."]


def test_restore_on_the_same_and_on_a_new_pc(store, tmp_path, monkeypatch):
    bundle = teach(store, tmp_path)
    backups = BackupStore(store)
    key = vault.key_from_text(backups.create_key())
    backups.set_settings(str(tmp_path / "disk"), 5, True)
    backup = tmp_path / "disk" / backups.run({})["name"]
    store.set_active(bundle, False)  # a change after the backup
    old_key = store.ledger.me

    unpack(backup, key, tmp_path / "data.restoring")
    switch(store.root, tmp_path / "data.restoring")  # the same PC, going back in time
    assert found(open_store(store.root)) == ["Twelve days of leave."]

    monkeypatch.setenv("QKEYAI_KEY_FOLDER", str(tmp_path / "new-pc"))
    unpack(backup, key, tmp_path / "new.restoring")
    switch(tmp_path / "new", tmp_path / "new.restoring")
    fresh = open_store(tmp_path / "new")
    assert fresh.ledger.me != old_key and found(fresh) == ["Twelve days of leave."]
    fresh.set_active(bundle, False)
    assert open_store(fresh.root).ledger.problem() is None


def test_the_secret_key_is_protected(store):
    with open(os.path.join(os.environ["QKEYAI_KEY_FOLDER"], "node_key.dat"), "rb") as source:
        assert store.ledger._key.private_bytes_raw() not in source.read()
    assert not list(store.root.rglob("*.dat"))


def test_history_through_the_service(tmp_path, monkeypatch):
    monkeypatch.setattr("AIEngine.config.Limits.min_free_bytes", 0)
    client = TestClient(create_app(tmp_path / "data", "k" * 32),
                        headers={"X-Engine-Key": "k" * 32, "X-Actor": "user:3"})
    draft = client.post("/knowledge/drafts", data={"space": "company", "title": "Rules"}, files=[
        ("files", ("a.md", b"Twelve days of leave.", "text/plain"))]).json()["draftId"]
    client.post(f"/knowledge/drafts/{draft}/approve")
    history = client.get("/knowledge/history").json()
    assert history["problem"] is None and history["entries"][0]["actor"] == "user:3"
    assert client.get("/knowledge/bundles").json()[0]["problem"] is None

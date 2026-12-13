"""Several PCs in one test. Each has its own folder, keys and port, and they use real connections."""
import json
import socket
import ssl
import time

import pytest
from fastapi.testclient import TestClient

from AIEngine.backup import BackupStore, vault
from AIEngine.backup.store import switch, unpack
from AIEngine.bundles import BundleError
from AIEngine.ingestion import DraftStore
from AIEngine.ledger import open_store
from AIEngine.ledger.history import SPLIT
from AIEngine.network import Sharing
from AIEngine.network.secure import Peer, PeerError, sign_call
from AIEngine.network.server import is_near
from AIEngine.retrieval import SearchEngine
from AIEngine.service import create_app


@pytest.fixture
def pcs(tmp_path, monkeypatch):
    monkeypatch.setattr("AIEngine.config.Limits.min_free_bytes", 0)
    # Rounds are started by the tests, so that every result is exact.
    monkeypatch.setattr(Sharing, "_rounds", lambda self, stop: None)
    made = []

    # host 127.0.0.1 keeps the tests inside this PC, so Windows has nothing to ask about.
    def make(name, keys=None, port=None):
        monkeypatch.setenv("VTHINK_KEY_FOLDER", str(tmp_path / (keys or f"{name}-keys")))
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = port or probe.getsockname()[1]
        pc = Sharing(open_store(tmp_path / name), port, call_port=None, host="127.0.0.1")
        pc.turn_on()
        made.append(pc)
        return pc
    yield make
    for pc in made:
        pc.turn_off()


@pytest.fixture
def owner(pcs, tmp_path):
    pc = pcs("owner")
    pc.rules = teach(pc, tmp_path, "Twelve days of leave.")
    return pc


def teach(pc, tmp_path, text, bundle=None, space="company"):
    source = tmp_path / f"{abs(hash(text))}.txt"
    source.write_text(text)
    drafts = DraftStore(pc.store)
    return drafts.approve(drafts.create(space, "Rules", [source], bundle), "user:1").bundle_id


def until(ready):
    end = time.monotonic() + 30
    while not ready():
        assert time.monotonic() < end, "This took too long."
        time.sleep(0.05)


def invite(owner, member, role="reader", name="Asha"):
    code = owner.invite("company", name, role, "user:1")["code"]
    member.join(code, f"127.0.0.1:{owner.port}")
    [waiting] = owner.status()["waiting"]
    assert waiting["number"] == member.status()["joining"]["number"]
    member.agree()
    owner.invitations.accept(waiting["id"])
    until(lambda: member.status()["joining"]["done"])
    member.sync()  # the owner learns the member's address from this
    assert member.ledger.me in owner._peers


def know(*pcs):
    """As if all had heard each other's calls on the Wi-Fi."""
    for pc in pcs:
        for other in pcs:
            pc._found(other.ledger.me, "127.0.0.1", other.port)


def found(pc, space="company", words="leave days office"):
    return sorted(r.passage["text"] for r in SearchEngine(pc.store).search(space, words))


def problem(pc):
    return next(s for s in pc.status()["spaces"] if s["space"] == "company")["problem"]


def test_an_invited_pc_gets_the_knowledge(pcs, owner, tmp_path):
    private = teach(owner, tmp_path, "Salary list.", space="private")
    member = pcs("member")
    invite(owner, member)
    assert found(member) == ["Twelve days of leave."] and problem(member) is None
    assert [b["bundleId"] for b in member.store.list_bundles()] == [owner.rules] != [private]
    [space] = member.status()["spaces"]
    assert space["role"] == "reader" and space["lastTime"]
    assert [(m["name"], m["role"], m["me"], m["online"]) for m in space["members"]] == [
        ("Owner", "owner", False, True), ("Asha", "reader", True, False)]


def test_two_pcs_show_the_same_after_one_was_offline(pcs, owner, tmp_path):
    member = pcs("member")
    second = teach(owner, tmp_path, "Office opens at nine.")
    invite(owner, member)
    assert len(found(member)) == 2
    member.turn_off()
    teach(owner, tmp_path, "Fifteen days of leave.", owner.rules)
    owner.store.delete(second)
    third = teach(owner, tmp_path, "Office is closed on Sunday.")
    hidden = teach(owner, tmp_path, "Old office rules.")
    owner.store.set_active(hidden, False)
    assert len(found(member)) == 2  # what it already had still works without the others
    member.turn_on()
    member.sync()
    expected = ["Fifteen days of leave.", "Office is closed on Sunday."]
    assert found(member) == found(owner) == expected
    owner.store.rollback(owner.rules)
    owner.store.set_active(third, False)
    member.sync()
    assert found(member) == found(owner) == ["Twelve days of leave."]

    def shown(pc):
        return [{name: b[name] for name in ("bundleId", "version", "active", "title", "problem")}
                for b in pc.store.list_bundles()]
    assert shown(member) == shown(owner)
    assert open_store(member.store.root).recover() == []


def test_knowledge_arrives_from_another_member_when_the_owner_is_off(pcs, owner, tmp_path):
    first, second = pcs("first"), pcs("second")
    invite(owner, first)
    invite(owner, second, name="Ravi")
    teach(owner, tmp_path, "Office opens at nine.")
    first.sync()
    owner.turn_off()
    second.sync()
    assert len(found(second)) == 1
    know(first, second)
    second.sync()
    assert found(second) == found(first) == ["Office opens at nine.", "Twelve days of leave."]


def test_a_publisher_reaches_everyone(pcs, owner, tmp_path):
    publisher, reader = pcs("publisher"), pcs("reader")
    invite(owner, publisher, "publisher")
    invite(owner, reader, name="Ravi")
    teach(publisher, tmp_path, "Office opens at nine.")
    publisher.store.set_active(owner.rules, False)
    owner.sync()
    reader.sync()  # from the owner, not from the publisher
    assert found(owner) == found(reader) == ["Office opens at nine."]
    with pytest.raises(BundleError, match="shared space"):
        reader.store.set_active(owner.rules, True)
    with pytest.raises(BundleError, match="shared space"):
        reader.store.delete(owner.rules)


def test_a_removed_member_receives_nothing_new(pcs, owner, tmp_path):
    member, other = pcs("member"), pcs("other")
    invite(owner, member)
    invite(owner, other, name="Ravi")
    owner.change_member("company", member.ledger.me, "removed", "user:1")
    teach(owner, tmp_path, "Office opens at nine.")
    other.sync()
    know(member, other)
    member.sync()
    assert found(member) == ["Twelve days of leave."]  # what it had cannot be taken back
    assert "no longer" in problem(member)
    owner.change_member("company", member.ledger.me, "reader", "user:1")
    member.sync()
    assert len(found(member)) == 2 and problem(member) is None


def test_strangers_are_refused(pcs, owner, tmp_path):
    stranger = pcs("stranger")
    teach(stranger, tmp_path, "Ninety days of leave.")
    [sha] = owner.store.ledger.signed_files().values()
    requests = [("/v1/heads", {"space": "company"}),
                ("/v1/lines", {"space": "company", "key": owner.ledger.me, "first": 1}),
                ("/v1/bundle", {"space": "company", "sha256": sha})]
    for path, message in requests:
        with Peer(stranger.ledger, "127.0.0.1", owner.port) as peer:
            with pytest.raises(BundleError, match="member"):
                peer.ask(path, message)
    # Nothing else of the program can be reached from the network.
    for path in ("/health", "/knowledge/bundles", "/ask", "/v1/../knowledge/bundles", "/docs"):
        with Peer(stranger.ledger, "127.0.0.1", owner.port) as peer:
            with pytest.raises((PeerError, BundleError)):
                peer.ask(path, {"space": "company"})


def test_a_signed_request_works_only_for_one_pc_and_one_question(pcs, owner, tmp_path):
    """A member cannot pass on another member's signature."""
    member, stranger = pcs("member"), pcs("stranger")
    invite(owner, member)
    body = json.dumps({"space": "company"}).encode()
    good = sign_call(member.ledger, owner.ledger.me, "/v1/heads", body)

    def status(path, headers, sent=body):
        with Peer(stranger.ledger, "127.0.0.1", owner.port) as peer:
            peer._http.request("POST", path, sent, headers)
            return peer._http.getresponse().status
    assert status("/v1/heads", good) == 200
    assert status("/v1/lines", good) == 403
    assert status("/v1/heads", good, body + b" ") == 403
    assert status("/v1/heads", {**good, "X-VThink-Key": owner.ledger.me}) == 403
    assert status("/v1/heads", {}) == 403
    for_other = sign_call(member.ledger, stranger.ledger.me, "/v1/heads", body)
    assert status("/v1/heads", for_other) == 403


def test_a_pc_that_passes_messages_on_is_noticed(pcs, owner, monkeypatch):
    """It forwards everything between the new member and the real owner."""
    middle, member = pcs("middle"), pcs("member")
    code = owner.invite("company", "Asha", "reader", "user:1")["code"]

    def forward(path):
        def handle(message):
            with Peer(middle.ledger, "127.0.0.1", owner.port) as peer:
                return peer.ask(path, message)
        return handle
    for name in ("hello", "proof", "ask"):
        setattr(middle.invitations, name, forward(f"/v1/{name}"))
    middle.turn_off()
    middle.turn_on()
    with pytest.raises(BundleError, match="instead of the owner"):
        member.join(code, f"127.0.0.1:{middle.port}")
    assert owner.status()["waiting"] == [] and member.status()["joining"] is None


def test_another_pc_at_a_known_address_is_refused(pcs, owner, tmp_path):
    member = pcs("member")
    invite(owner, member)
    owner.turn_off()
    false = pcs("false", port=owner.port)
    teach(false, tmp_path, "Ninety days of leave.")
    with pytest.raises(PeerError, match="Another PC"):
        Peer(member.ledger, "127.0.0.1", owner.port, owner.ledger.me)
    member.sync()
    assert found(member) == ["Twelve days of leave."]


def test_a_false_file_is_never_used(pcs, owner, tmp_path, monkeypatch):
    member = pcs("member")
    invite(owner, member)
    teach(owner, tmp_path, "Office opens at nine.")
    false = tmp_path / "false.vkb"
    false.write_bytes(b"not the file that was signed")
    monkeypatch.setattr(owner.store, "shared_file", lambda space, sha256: false)
    member.sync()
    assert found(member) == ["Twelve days of leave."] and "does not match" in problem(member)
    assert list(member.store.staging.iterdir()) == []
    monkeypatch.undo()
    member.sync()
    assert len(found(member)) == 2 and problem(member) is None


def test_false_answers_are_refused(pcs, owner, tmp_path, monkeypatch):
    member = pcs("member")
    invite(owner, member)
    teach(owner, tmp_path, "Office opens at nine.")
    real_heads, real_lines = owner.ledger.heads, owner.ledger.lines
    key = owner.ledger.me
    count = real_heads("company")[key][0]
    for heads in (None, [], {key: 5}, {key: ["9", "x"]}, {"../x": [9, "0"]}, {"a" * 64: [9, "0"]}):
        monkeypatch.setattr(owner.ledger, "heads", lambda space: heads)
        member.sync()
        assert found(member) == ["Twelve days of leave."]
    monkeypatch.setattr(owner.ledger, "heads", real_heads)
    good = real_lines("company")[key]
    for lines in ([], ["x"], [5], [line.replace("Rules", "Ruled") for line in good],
                  good[:-1] + ["{}"], good[:1] * count):
        monkeypatch.setattr(owner.ledger, "lines", lambda space: {key: lines})
        member.sync()
        assert member.ledger.problem() is None and len(found(member)) == 1
    monkeypatch.setattr(owner.ledger, "lines", real_lines)
    member.sync()
    assert len(found(member)) == 2


def test_correct_lines_from_a_stranger_are_refused(pcs, owner, tmp_path, monkeypatch):
    """Taking them in would make the whole history of this PC unusable."""
    member, stranger = pcs("member"), pcs("stranger")
    invite(owner, member)
    teach(stranger, tmp_path, "Ninety days of leave.")
    heads = owner.ledger.heads("company") | stranger.ledger.heads("company")
    lines = owner.ledger.lines("company") | stranger.ledger.lines("company")
    monkeypatch.setattr(owner.ledger, "heads", lambda space: heads)
    monkeypatch.setattr(owner.ledger, "lines", lambda space: lines)
    member.sync()
    assert stranger.ledger.me not in member.ledger.lines("company")
    with pytest.raises(BundleError, match="unknown PC"):
        member.ledger.take("company", stranger.ledger.me, lines[stranger.ledger.me])
    assert member.ledger.problem() is None and found(member) == ["Twelve days of leave."]


def test_a_restored_owner_catches_up_before_changing_anything(pcs, owner, tmp_path):
    member = pcs("member")
    invite(owner, member)
    root, port = owner.store.root, owner.port
    backups = BackupStore(owner.store)
    import os
    os.environ["VTHINK_KEY_FOLDER"] = str(tmp_path / "owner-keys")
    key = vault.key_from_text(backups.create_key())
    backups.set_settings(str(tmp_path / "disk"), 5, True)
    backup = tmp_path / "disk" / backups.run({})["name"]
    teach(owner, tmp_path, "Office opens at nine.")  # after the backup
    member.sync()
    owner.turn_off()
    unpack(backup, key, tmp_path / "owner.restoring")
    until(lambda: _switched(root, tmp_path / "owner.restoring"))

    again = pcs("owner", port=port)
    assert again.ledger.me == member.ledger.owner("company")
    assert found(again) == ["Twelve days of leave."]
    with pytest.raises(BundleError, match="restored from a backup"):
        teach(again, tmp_path, "Office opens at ten.")
    again._found(member.ledger.me, "127.0.0.1", member.port)
    again.sync()  # the member still has the newer change
    assert found(again) == ["Office opens at nine.", "Twelve days of leave."]
    teach(again, tmp_path, "Office is closed on Sunday.")
    member.sync()
    assert found(member) == found(again) and len(found(again)) == 3


def _switched(root, restored):
    try:
        switch(root, restored)
        return True
    except Exception:  # the old server needs a moment to let go of the folder
        return False


def test_a_split_history_is_noticed(pcs, owner, tmp_path):
    """Two different histories with one signature: only one can be used."""
    member = pcs("member")
    invite(owner, member)
    path = owner.ledger.folder / "company" / f"{owner.ledger.me}.jsonl"
    before, trust = path.read_bytes(), owner.ledger._refresh().trust
    teach(owner, tmp_path, "Office opens at nine.")
    member.sync()
    path.write_bytes(before)
    owner.ledger._save_trust(trust)
    for text in ("Office opens at ten.", "Office is closed on Sunday."):
        teach(owner, tmp_path, text)
    member.sync()
    assert problem(member) == SPLIT
    assert found(member) == ["Office opens at nine.", "Twelve days of leave."]
    owner.sync()
    assert problem(owner) is None or problem(owner) == SPLIT


def test_leaving_and_joining_again(pcs, owner, tmp_path):
    member = pcs("member")
    own = teach(member, tmp_path, "My own office notes.", space="personal")
    invite(owner, member)
    with pytest.raises(BundleError, match="belongs to this PC"):
        member.leave("personal")
    member.leave("company")
    assert [b["bundleId"] for b in member.store.list_bundles()] == [own]
    assert member.ledger.problem() is None and member.ledger.shared_spaces() == []
    assert len(list(member.store.knowledge.glob("*.vkb"))) == 1
    invite(owner, member)
    assert found(member) == ["Twelve days of leave."]


def test_a_member_comes_back_on_a_new_pc(pcs, owner, tmp_path):
    member = pcs("member", keys="old-keys")
    invite(owner, member, "publisher")
    teach(member, tmp_path, "Office opens at nine.")
    owner.sync()
    backups = BackupStore(member.store)
    key = vault.key_from_text(backups.create_key())
    backups.set_settings(str(tmp_path / "disk"), 5, True)
    backup = tmp_path / "disk" / backups.run({})["name"]
    member.turn_off()
    import os
    os.environ["VTHINK_KEY_FOLDER"] = str(tmp_path / "new-keys")
    unpack(backup, key, tmp_path / "new.restoring")
    switch(tmp_path / "new", tmp_path / "new.restoring")
    again = pcs("new", keys="new-keys")
    assert again.ledger.me != member.ledger.me and len(found(again)) == 2
    with pytest.raises(BundleError, match="shared space"):
        teach(again, tmp_path, "Office opens at ten.")
    invite(owner, again, "publisher", name="Asha, new PC")
    teach(again, tmp_path, "Office is closed on Sunday.")
    owner.sync()
    assert found(owner) == found(again) and len(found(owner)) == 3


def test_only_near_addresses_and_safe_connections(pcs, owner):
    for address, near in (("192.168.1.5", True), ("10.0.0.7", True), ("172.20.1.1", True),
                          ("8.8.8.8", False), ("172.32.0.1", False), ("example.com", False),
                          ("", False)):
        assert is_near(address) is near
    member = pcs("member")
    for address in ("8.8.8.8", "example.com", "192.168.1.5:x"):
        with pytest.raises(BundleError, match="address"):
            member.join("0" * 20, address)
    old = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    old.check_hostname, old.verify_mode = False, ssl.CERT_NONE
    old.maximum_version = ssl.TLSVersion.TLSv1_2
    with socket.create_connection(("127.0.0.1", owner.port)) as plain:
        with pytest.raises((ssl.SSLError, OSError)):
            old.wrap_socket(plain)
    with Peer(member.ledger, "127.0.0.1", owner.port) as peer:
        with pytest.raises((BundleError, PeerError)):
            peer.ask("/v1/hello", {"id": "x" * 100_000})


def test_sharing_is_off_until_turned_on_and_remembers(pcs, tmp_path, monkeypatch):
    monkeypatch.setenv("VTHINK_KEY_FOLDER", str(tmp_path / "a-keys"))
    store = open_store(tmp_path / "a")
    pc = Sharing(store, 0, call_port=None, host="127.0.0.1")
    pc.resume()
    assert pc.status()["on"] is False and pc.status()["addresses"] == []
    with pytest.raises(BundleError, match="Turn on"):
        pc.invite("company", "Asha", "reader", "user:1")
    with pytest.raises(BundleError, match="Turn on"):
        pc.join("0" * 20, "")
    pc.turn_on()
    pc.turn_off(remember=False)  # the program stops
    again = Sharing(store, 0, call_port=None, host="127.0.0.1")
    again.resume()
    assert again.status()["on"] is True
    again.turn_off()
    assert Sharing(store, 0, call_port=None, host="127.0.0.1")._settings()["on"] is False


def test_pcs_hear_each_other(pcs, owner):
    """The announcement is read from a real network message."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    import threading
    stop, member = threading.Event(), pcs("member")
    member.call_port = port
    listener = threading.Thread(target=member._listen, args=(stop,))
    listener.start()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as caller:
        def call(message):
            caller.sendto(message, ("127.0.0.1", port))
        good = json.loads(owner._call("127.0.0.1"))
        for bad in (b"", b"[", b"[]", b"5", json.dumps({**good, "key": "x"}).encode(),
                    json.dumps({**good, "port": "80"}).encode(), json.dumps({"vthink": 1}).encode()):
            call(bad)
        until(lambda: call(json.dumps(good).encode()) or member._peers)
    stop.set()
    listener.join()
    assert list(member._peers) == [owner.ledger.me]
    code = owner.invite("company", "Asha", "reader", "user:1")["code"]
    member.join(code, "")  # the code alone is enough
    assert member.status()["joining"]["space"] == "company"


def test_sharing_through_the_service(pcs, owner, tmp_path):
    member = pcs("member")

    def client(pc):
        return TestClient(create_app(pc.store.root, "k" * 32, pc),
                          headers={"X-Engine-Key": "k" * 32, "X-Actor": "user:7"})
    ours, theirs = client(owner), client(member)
    made = ours.post("/network/invitations", json={"space": "company", "name": "Asha",
                                                   "role": "reader"}).json()
    assert theirs.post("/network/join", json={
        "code": made["code"], "address": f"127.0.0.1:{owner.port}"}).status_code == 200
    [waiting] = ours.get("/network").json()["waiting"]
    assert theirs.get("/network").json()["joining"]["number"] == waiting["number"]
    assert theirs.post("/network/join/agree").status_code == 200
    assert ours.post(f"/network/invitations/{made['id']}/accept").status_code == 200
    until(lambda: theirs.get("/network").json()["joining"]["done"])
    member.sync()
    [bundle] = theirs.get("/knowledge/bundles").json()
    assert bundle["readOnly"] and bundle["active"] and bundle["problem"] is None
    assert not ours.get("/knowledge/bundles").json()[0]["readOnly"]
    history = theirs.get("/knowledge/history").json()["entries"]
    assert history[0]["action"] == "member" and history[0]["actor"] == "user:7"
    path = f"/network/spaces/company/members/{member.ledger.me}"
    assert ours.put(path, json={"role": "owner"}).status_code == 422
    assert ours.put(path, json={"role": "removed"}).status_code == 200
    assert len(ours.get("/network").json()["spaces"][0]["members"]) == 1
    assert theirs.delete("/network/spaces/company").status_code == 200
    assert theirs.get("/knowledge/bundles").json() == []

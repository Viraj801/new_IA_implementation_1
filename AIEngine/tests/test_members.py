"""Two or three PCs in one test: each has its own data folder and its own keys."""
import json
import shutil

import pytest

from AIEngine.backup import BackupStore, vault
from AIEngine.backup.store import switch, unpack
from AIEngine.bundles import BundleError
from AIEngine.ingestion import DraftStore
from AIEngine.ledger import Ledger, open_store
from AIEngine.network import Invitations, Joining
from AIEngine.network.invitations import _proofs


@pytest.fixture
def pc(tmp_path, monkeypatch):
    monkeypatch.setattr("AIEngine.config.Limits.min_free_bytes", 0)

    def make(name):
        monkeypatch.setenv("VTHINK_KEY_FOLDER", str(tmp_path / f"{name}-keys"))
        return open_store(tmp_path / name)
    return make


@pytest.fixture
def owner(pc, tmp_path):
    store = pc("owner")
    teach(store, tmp_path, "Twelve days of leave.")
    return store


def teach(store, tmp_path, text, bundle=None, space="company"):
    source = tmp_path / f"{abs(hash(text))}.txt"
    source.write_text(text)
    drafts = DraftStore(store)
    return drafts.approve(drafts.create(space, text[:20], [source], bundle), "user:1").bundle_id


def sent(message):
    """Messages must survive the trip as plain JSON."""
    return json.loads(json.dumps(message))


def meet(invitations, joining):
    proof = joining.offer(sent(invitations.hello(sent(joining.hello()))))
    invitations.proof(sent(proof))


def invite(owner, member, role="reader"):
    invitations = Invitations(owner)
    made = invitations.create("company", "Asha", role, "user:1")
    joining = Joining(member, made["code"].lower().replace("-", " "))
    meet(invitations, joining)
    [waiting] = invitations.waiting()
    assert waiting["number"] == joining.details["number"] and waiting["name"] == "Asha"
    assert not joining.welcome(sent(invitations.ask(sent(joining.ask()))))  # not accepted yet
    assert owner.ledger.members("company") == {} and member.ledger.lines("company") == {}
    invitations.accept(made["id"])
    assert joining.welcome(sent(invitations.ask(sent(joining.ask()))))
    return invitations, made


def carry(source, target, key):
    """Copy one chain between PCs, as the network will do later."""
    name = f"company/{key}.jsonl"
    shutil.copyfile(source.ledger.folder / name, target.ledger.folder / name)


def test_an_invited_person_becomes_a_member(pc, owner):
    member = pc("member")
    invite(owner, member)
    for store in (owner, member):
        assert store.ledger.owner("company") == owner.ledger.me
        assert store.ledger.members("company") == {
            member.ledger.me: {"name": "Asha", "role": "reader"}}
        assert store.ledger.problem() is None
    assert member.ledger.entries()[0]["action"] == "member"


def test_a_used_code_is_refused(pc, owner):
    invitations, made = invite(owner, pc("member"))
    second = Joining(pc("second"), made["code"])
    with pytest.raises(BundleError, match="already used"):
        invitations.hello(second.hello())
    # Also when both started before either of them finished.
    made = invitations.create("company", "Ravi", "reader", "user:1")
    first, late = Joining(pc("third"), made["code"]), Joining(pc("fourth"), made["code"])
    proofs = [joining.offer(invitations.hello(joining.hello())) for joining in (first, late)]
    invitations.proof(proofs[0])
    with pytest.raises(BundleError, match="already used"):
        invitations.proof(proofs[1])


def test_a_stranger_without_the_code_is_refused(pc, owner):
    invitations = Invitations(owner)
    made = invitations.create("company", "Asha", "reader", "user:1")
    stranger = Joining(pc("stranger"), "0" * 20)
    with pytest.raises(BundleError, match="not valid"):
        invitations.hello(stranger.hello())
    # Someone who heard the messages knows the invitation's name, but not its code.
    hello = {**stranger.hello(), "id": made["id"]}
    offer = invitations.hello(hello)
    with pytest.raises(BundleError, match="does not know"):
        stranger.offer({**offer, "id": stranger.hello()["id"]})
    for wrong in ({}, {"mac": offer["mac"], "signature": offer["signature"]}):
        with pytest.raises(BundleError, match="not valid"):
            invitations.proof({"id": made["id"], "key": stranger.ledger.me,
                               "nonce": stranger._nonce, **wrong})
        with pytest.raises(BundleError, match="not valid"):
            invitations.ask({"id": made["id"], **wrong})
    assert invitations.waiting() == [] and owner.ledger.members("company") == {}


def test_a_false_owner_is_refused(pc, owner, tmp_path):
    """Another PC answers first and claims to own the space."""
    made = Invitations(owner).create("company", "Asha", "reader", "user:1")
    false = pc("false")
    teach(false, tmp_path, "Ninety days of leave.")
    stranger = Invitations(false)
    stranger.create("company", "Asha", "reader", "user:1")
    [item] = stranger._open.values()
    joining = Joining(pc("member"), made["code"])
    stranger._open = {made["id"]: item}
    with pytest.raises(BundleError, match="does not know"):
        joining.offer(stranger.hello(joining.hello()))
    assert joining.ledger.lines("company") == {}


def test_someone_in_the_middle_shows_different_numbers(pc, owner, tmp_path):
    """The code was stolen, and a third PC talks to both sides."""
    invitations = Invitations(owner)
    made = invitations.create("company", "Asha", "reader", "user:1")
    middle = pc("middle")
    teach(middle, tmp_path, "Ninety days of leave.")
    false = Invitations(middle)
    false.create("company", "Asha", "reader", "user:1")
    [item] = false._open.values()
    item["code"] = made["code"].replace("-", "")
    false._open = {made["id"]: item}
    joining, thief = Joining(pc("member"), made["code"]), Joining(middle, made["code"])
    meet(false, joining)
    thief._require_free = lambda space, owner: None
    meet(invitations, thief)
    [waiting] = invitations.waiting()
    assert waiting["number"] != joining.details["number"]
    invitations.cancel(made["id"])
    with pytest.raises(BundleError):
        invitations.accept(made["id"])
    assert owner.ledger.members("company") == {}


def test_the_promised_key_cannot_be_changed(pc, owner):
    """Without this, someone in the middle could search for a key that gives the same number."""
    invitations = Invitations(owner)
    made = invitations.create("company", "Asha", "reader", "user:1")
    joining = Joining(pc("member"), made["code"])
    offer = invitations.hello(joining.hello())
    joining.offer(offer)
    joining._nonce = "a" * 64
    joining._talk["nonce"] = joining._nonce
    changed = {"id": made["id"], "key": joining.ledger.me, "nonce": joining._nonce,
               **_proofs(joining.ledger, joining._code, "proof", joining._talk)}
    with pytest.raises(BundleError, match="not valid"):
        invitations.proof(changed)


def test_lines_from_a_stranger_are_not_taken_in(pc, owner, tmp_path):
    stranger = pc("stranger")
    teach(stranger, tmp_path, "Ninety days of leave.")
    invitations = Invitations(owner)
    made = invitations.create("company", "Asha", "reader", "user:1")
    joining = Joining(pc("member"), made["code"])
    meet(invitations, joining)
    invitations.accept(made["id"])
    answer = invitations.ask(joining.ask())
    answer["history"] |= stranger.ledger.lines("company")  # correct, but nobody invited it
    with pytest.raises(BundleError, match="not correct"):
        joining.welcome(answer)


def test_an_invitation_ends_after_ten_minutes_or_too_many_tries(pc, owner):
    now = [0.0]
    invitations = Invitations(owner, clock=lambda: now[0])
    member = pc("member")
    made = invitations.create("company", "Asha", "reader", "user:1")
    now[0] = 599
    invitations.hello(Joining(member, made["code"]).hello())
    now[0] = 600
    with pytest.raises(BundleError, match="10 minutes"):
        invitations.hello(Joining(member, made["code"]).hello())
    made = invitations.create("company", "Asha", "reader", "user:1")
    for _ in range(10):
        invitations.hello(Joining(member, made["code"]).hello())
    for _ in range(2):
        with pytest.raises(BundleError):
            invitations.hello(Joining(member, made["code"]).hello())


def test_broken_messages_are_refused_politely(pc, owner):
    invitations = Invitations(owner)
    made = invitations.create("company", "Asha", "reader", "user:1")
    joining = Joining(pc("member"), made["code"])
    for bad in (None, [], "x", {}, {"id": 5}, {"id": []}, {"id": made["id"]},
                {"id": made["id"], "promise": 7}, {"id": made["id"], "key": "é", "nonce": None}):
        for step in (invitations.hello, invitations.proof, invitations.ask):
            with pytest.raises(BundleError):
                step(bad)
    offer = invitations.hello(joining.hello())
    for name in offer:
        for value in (None, 5, "0" * 64, "é", "\ud800"):
            with pytest.raises(BundleError):
                joining.offer({**offer, name: value})
    meet(invitations, joining)
    invitations.accept(made["id"])
    good = invitations.ask(joining.ask())
    [(key, lines)] = good["history"].items()
    for history in (None, {}, {key: []}, {key: None}, {key: lines[:-1]}, {key: lines[1:]},
                    {"..": lines}, {key: ["[" * 100_000]}, {key: ["\ud800"]}, {key: lines, "0" * 64: lines}):
        with pytest.raises(BundleError):
            joining.welcome({"accepted": True, "history": history})
    assert joining.ledger.lines("company") == {} and joining.ledger.problem() is None
    assert joining.welcome(good)


def test_two_spaces_with_one_name_are_never_mixed(pc, owner, tmp_path):
    member = pc("member")
    teach(member, tmp_path, "My own notes.")
    invitations = Invitations(owner)
    made = invitations.create("company", "Asha", "reader", "user:1")
    joining = Joining(member, made["code"])
    with pytest.raises(BundleError, match="already have"):
        joining.offer(invitations.hello(joining.hello()))


def test_a_reader_cannot_change_the_space(pc, owner, tmp_path):
    member = pc("member")
    invite(owner, member)
    with pytest.raises(BundleError, match="shared space"):
        teach(member, tmp_path, "Ninety days of leave.")
    assert member.list_bundles() == [] and not list(member.knowledge.glob("*.vkb"))
    with pytest.raises(BundleError, match="owner"):
        Invitations(member).create("company", "Friend", "reader", "user:1")
    with pytest.raises(BundleError, match="owner"):
        member.ledger.set_member("company", "a" * 64, "Friend", "publisher", "user:1")
    teach(member, tmp_path, "My own notes.", space="personal")  # own spaces still work
    assert len(member.active_paths("personal")) == 1


def test_what_a_reader_signs_anyway_is_ignored(pc, owner):
    """A member changed their program so that it no longer checks permissions."""
    member = pc("member")
    invite(owner, member)
    [bundle] = owner.list_bundles()
    state = {"action": "create", "actor": "user:1", "bundleId": bundle["bundleId"],
             "space": "company", "title": "False", "version": 1, "sha256": "a" * 64,
             "active": True, "deleted": False}
    member.ledger.lines("company")
    member.ledger._append("company", state)
    member.ledger._refresh()
    member.ledger._append("company", {
        "action": "member", "actor": "user:1", "space": "company", "member": member.ledger.me,
        "name": "Asha", "role": "publisher", "seen": 0})
    carry(member, owner, member.ledger.me)
    assert owner.ledger.problem() is None and owner.list_bundles()[0]["problem"] is None
    assert owner.ledger.members("company")[member.ledger.me]["role"] == "reader"
    assert all(entry["title"] != "False" for entry in owner.ledger.entries() if "title" in entry)


def test_a_publisher_counts_until_the_owner_stops_it(pc, owner, tmp_path):
    member = pc("member")
    invite(owner, member, "publisher")
    key = member.ledger.me
    teach(member, tmp_path, "Office opens at nine.")
    carry(member, owner, key)
    titles = {entry.get("title") for entry in owner.ledger.entries()}
    assert "Office opens at nine" in titles
    owner.ledger.set_member("company", key, "Asha", "removed", "user:1")
    teach(member, tmp_path, "Office opens at ten.")  # has not heard of it yet
    carry(member, owner, key)
    titles = {entry.get("title") for entry in owner.ledger.entries()}
    assert "Office opens at nine" in titles and "Office opens at ten." not in titles
    carry(owner, member, owner.ledger.me)
    with pytest.raises(BundleError, match="shared space"):
        teach(member, tmp_path, "Office opens at six.")


def test_a_publisher_cannot_touch_another_space(pc, owner, tmp_path):
    private = teach(owner, tmp_path, "Salary list.", space="private")
    member = pc("member")
    invite(owner, member, "publisher")
    member.ledger._append("company", {
        "action": "delete", "actor": "user:1", "bundleId": private, "space": "company",
        "title": "x", "version": 1, "sha256": "a" * 64, "active": False, "deleted": True})
    carry(member, owner, member.ledger.me)
    assert owner.ledger.problem() is None and len(owner.active_paths("private")) == 1


def test_members_and_owner_survive_a_restore(pc, owner, tmp_path, monkeypatch):
    member = pc("member")
    invite(owner, member)
    backups = BackupStore(member)
    key = vault.key_from_text(backups.create_key())
    backups.set_settings(str(tmp_path / "disk"), 5, True)
    backup = tmp_path / "disk" / backups.run({})["name"]
    monkeypatch.setenv("VTHINK_KEY_FOLDER", str(tmp_path / "new-keys"))
    unpack(backup, key, tmp_path / "new.restoring")
    switch(tmp_path / "new", tmp_path / "new.restoring")
    again = Ledger(tmp_path / "new")
    assert again.problem() is None and again.owner("company") == owner.ledger.me
    assert member.ledger.me in again.members("company")
    assert not (again.folder / "trust.json").exists()
    with pytest.raises(BundleError, match="shared space"):  # a new PC needs a new invitation
        again.require_publisher("company")


def test_a_damaged_history_is_never_backed_up(owner, tmp_path):
    """Otherwise a restore would trust it, and daily backups would push out the good ones."""
    backups = BackupStore(owner)
    backups.create_key()
    backups.set_settings(str(tmp_path / "disk"), 1, True)
    (tmp_path / "disk" / backups.run({})["name"]).rename(
        tmp_path / "disk" / "vthink-20260101-000000.backup")  # made some time ago
    good = "vthink-20260101-000000.backup"
    [path] = owner.ledger.folder.rglob("*.jsonl")
    path.write_bytes(path.read_bytes().replace(b"Twelve", b"Ninety"))
    with pytest.raises(Exception, match="history"):
        backups.run({})
    assert [file.name for file in (tmp_path / "disk").iterdir()] == [good]

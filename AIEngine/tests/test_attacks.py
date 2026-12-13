"""Attacks from the security review (part 9.5). Documentation/SECURITY_REVIEW.md lists them.

The attackers here use changed programs: they sign what our program would never sign.
"""
import json
import socket
import ssl
import threading
import time

import pytest

from AIEngine.bundles import BundleError, DocumentInput
from AIEngine.ledger import open_store
from AIEngine.ledger.history import LARGEST, LINE, SPLIT, START, _link, _text
from AIEngine.network import secure, server, sharing
from AIEngine.network.secure import Peer, server_context
from AIEngine.tests.test_sharing import (found, invite, know, owner, pcs, problem,  # noqa: F401
                                         teach, until)

CHANGE = {"action": "create", "bundleId": "bundle_x", "title": "x", "version": 1, "sha256": None,
          "active": False, "deleted": True}


def forge(ledger, *changes, space="company"):
    """Sign any lines with this PC's key, without the checks of our program."""
    old, new = ledger._refresh().chains.get((space, ledger.me), []), []
    for change in changes:
        before = (old + new)[-1:]
        number = len(old) + len(new) + 1
        entry = {"actor": "user:1", "space": space, "number": number, "counter": number,
                 "timeUtc": "2026-12-13T00:00:00+00:00",
                 "previous": _link(before[0]) if before else START, **change}
        new.append(_text({"entry": entry, "signature": ledger._key.sign(LINE + _text(entry)).hex()}))
    ledger._extend(space, ledger.me, old, new)


def import_file(pc, tmp_path, title="Rules", space="private", passages=None):
    """Make a bundle elsewhere and import it."""
    from AIEngine.bundles.format import create_bundle
    source, target = tmp_path / "source.txt", tmp_path / "made.vkb"
    source.write_text("Text.")
    target.unlink(missing_ok=True)
    create_bundle(target, "bundle_made", space, title, [DocumentInput(
        source, {"passages": passages or [{"text": "Text."}]})])
    return pc.store.import_bundle(target)


def test_a_very_long_title_does_not_break_the_history(pcs, owner, tmp_path):  # noqa: F811
    for title, said in (("x" * 1001, "at most 1000"), ("\ud800", None)):
        with pytest.raises(BundleError, match=said):
            try:
                import_file(owner, tmp_path, title)
            except UnicodeError as error:  # our own program cannot even write this one
                raise BundleError from error
        assert owner.ledger.problem() is None
    with pytest.raises(BundleError, match="signed"):
        owner.ledger._append("company", {**CHANGE, "actor": "user:1", "space": "company",
                                         "title": "x" * 1001})
    assert owner.ledger.problem() is None and found(owner) == ["Twelve days of leave."]


def test_a_huge_counter_does_not_stop_others(pcs, owner, tmp_path):  # noqa: F811
    """After the largest number nobody else could sign a newer change."""
    attacker, member = pcs("attacker"), pcs("member")
    invite(owner, attacker, "publisher")
    invite(owner, member, name="Ravi")
    forge(attacker.ledger, {**CHANGE, "counter": LARGEST - 1})
    owner.sync()
    teach(owner, tmp_path, "Office opens at nine.")
    owner.change_member("company", attacker.ledger.me, "removed", "user:1")
    member.sync()
    assert owner.ledger.problem() is None and len(found(member)) == 2
    assert member.ledger.role("company", attacker.ledger.me) is None


def test_a_harmful_owner_cannot_break_a_members_own_knowledge(pcs, owner, tmp_path):  # noqa: F811
    member = pcs("member")
    teach(member, tmp_path, "My own office notes.", space="personal")
    invite(owner, member, "publisher")
    forge(owner.ledger, {**CHANGE, "counter": LARGEST - 1})
    member.sync()
    try:
        teach(member, tmp_path, "Office opens at nine.")
    except BundleError:
        pass
    assert member.ledger.problem() is None
    assert found(member, "personal") == ["My own office notes."]


def test_a_space_with_a_huge_counter_cannot_be_joined(pcs, owner):  # noqa: F811
    member = pcs("member")
    forge(owner.ledger, {"action": "member", "member": member.ledger.me, "name": "Asha",
                         "role": "publisher", "seen": 0}, {**CHANGE, "counter": LARGEST - 1})
    with pytest.raises(BundleError, match="not correct"):
        member.ledger.join("company", owner.ledger.me, owner.ledger.lines("company"))
    assert member.ledger.problem() is None and member.ledger.shared_spaces() == []


def test_a_reader_cannot_fill_the_disk_with_history(pcs, owner):  # noqa: F811
    reader = pcs("reader")
    invite(owner, reader)
    forge(reader.ledger, *[CHANGE] * 700)
    owner.sync()
    assert len(owner.ledger.lines("company").get(reader.ledger.me, [])) == 0
    assert problem(owner) is None


def test_a_publisher_cannot_send_history_without_end(pcs, owner, monkeypatch):  # noqa: F811
    monkeypatch.setattr("AIEngine.ledger.history.MOST_LINES", 600, raising=False)
    monkeypatch.setattr(sharing, "LINES_IN_A_ROUND", 500, raising=False)
    attacker = pcs("attacker")
    invite(owner, attacker, "publisher")
    forge(attacker.ledger, *[CHANGE] * 1300)
    owner.sync()
    assert len(owner.ledger.lines("company")[attacker.ledger.me]) == 500  # then others have a turn
    owner.sync()
    owner.sync()
    assert len(owner.ledger.lines("company")[attacker.ledger.me]) == 600


def test_false_announcements_change_nothing(pcs, owner):  # noqa: F811
    """Anyone on the Wi-Fi can shout. Only the owner of a key can say where it is."""
    member = pcs("member")
    invite(owner, member)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        owner.call_port = probe.getsockname()[1]
    stop = threading.Event()
    listener = threading.Thread(target=owner._listen, args=(stop,))
    listener.start()
    good = json.loads(member._call("127.0.0.1")) if hasattr(member, "_call") else {
        "vthink": 1, "key": member.ledger.me, "port": member.port}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as shout:
        end = time.monotonic() + 2
        while time.monotonic() < end:
            for false in ({**good, "port": 9999}, {"vthink": 1, "key": member.ledger.me, "port": 9999},
                          {**good, "host": "127.0.0.9"}, {**good, "time": good.get("time", 0) + 5},
                          {**good, "key": "a" * 64}):
                shout.sendto(json.dumps(false).encode(), ("127.0.0.1", owner.call_port))
            time.sleep(0.05)
    stop.set()
    listener.join()
    assert owner._peers[member.ledger.me]["port"] == member.port
    assert "a" * 64 not in owner._peers


def test_an_old_announcement_is_not_used_again(pcs, owner):  # noqa: F811
    member = pcs("member")
    old = member._call("127.0.0.1")
    time.sleep(0.01)
    member.port, port = member.port + 1, member.port
    new = member._call("127.0.0.1")
    owner._heard(old, "127.0.0.2")  # a stranger repeats it from another address
    assert member.ledger.me not in owner._peers
    member.port = port
    owner._heard(new, "127.0.0.1")
    owner._heard(old, "127.0.0.1")
    assert owner._peers[member.ledger.me]["port"] == port + 1


def test_many_strangers_do_not_hide_new_people(pcs, owner, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sharing, "MOST_PEERS", 5)
    for number in range(5):
        owner._found(f"{number:064x}", "127.0.0.1", 9000, seen=time.monotonic() - 1000)
    member = pcs("member")
    owner._found(member.ledger.me, "127.0.0.1", member.port)
    assert member.ledger.me in owner._peers


def test_a_slow_member_does_not_stop_sharing(pcs, owner, tmp_path, monkeypatch):  # noqa: F811
    """It sends one letter at a time, so no single wait is ever too long."""
    monkeypatch.setattr(secure, "ANSWER_SECONDS", 1.5, raising=False)
    slow, good = pcs("slow"), pcs("good")
    invite(owner, slow)
    invite(owner, good, "publisher", name="Ravi")
    teach(good, tmp_path, "Office opens at nine.")
    for part in (b"HTTP/1.1 200 OK\r\nX: ", b"HTTP/1.1 200 OK\r\nContent-Length: 9999\r\n\r\n", None):
        stop = threading.Event()
        listener = socket.create_server(("127.0.0.1", 0))
        context = server_context(slow.ledger)

        def serve():
            listener.settimeout(0.2)
            while not stop.is_set():
                try:
                    plain, _ = listener.accept()
                    threading.Thread(target=talk, args=(plain,), daemon=True).start()
                except OSError:
                    continue

        def talk(plain):
            try:
                if part is None:  # never even finishes the greeting
                    plain.sendall(b"\x16\x03\x03\x40\x00")
                    line = plain
                else:
                    line = context.wrap_socket(plain, server_side=True)
                    line.recv(10_000)
                    line.sendall(part)
                while not stop.is_set():
                    line.sendall(b"x")
                    time.sleep(0.2)
            except OSError:
                pass
        threading.Thread(target=serve, daemon=True).start()
        owner._peers = {slow.ledger.me: {"host": "127.0.0.1", "port": listener.getsockname()[1],
                                         "seen": time.monotonic()},
                        good.ledger.me: owner._peers[good.ledger.me]}
        round_ = threading.Thread(target=owner.sync, daemon=True)
        round_.start()
        round_.join(12)
        still_waiting = round_.is_alive()
        stop.set()
        listener.close()
        assert not still_waiting
    assert "Office opens at nine." in found(owner)


def test_files_must_arrive_with_some_speed(pcs, owner, tmp_path, monkeypatch):  # noqa: F811
    member = pcs("member")
    with Peer(member.ledger, "127.0.0.1", owner.port) as peer:
        monkeypatch.setattr(secure, "ANSWER_SECONDS", 0)
        monkeypatch.setattr(secure, "SLOWEST", 10 ** 12)
        monkeypatch.setattr(peer, "_send", lambda *a: Trickle())
        with pytest.raises(secure.PeerError, match="slow"):
            peer.fetch("/v1/bundle", {}, tmp_path / "x", 10 ** 9)


class Trickle:
    parts = 200

    def read1(self, _):
        self.parts -= 1
        if not self.parts:
            return b""
        time.sleep(0.02)
        return b"x"


def test_silent_strangers_do_not_block_the_members(pcs, owner, monkeypatch):  # noqa: F811
    member = pcs("member")
    invite(owner, member)
    anyone = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    anyone.check_hostname, anyone.verify_mode = False, ssl.CERT_NONE
    held = []
    try:
        for _ in range(45):
            plain = socket.create_connection(("127.0.0.1", owner.port), 5,
                                             source_address=("127.0.0.2", 0))
            held.append(plain)
            try:
                held[-1] = anyone.wrap_socket(plain)
                held[-1].sendall(b"POST /v1/heads HTTP/1.1\r\n")  # and then nothing more
            except OSError:
                pass
        time.sleep(0.5)
        member.sync()
        assert problem(member) is None
        with Peer(member.ledger, "127.0.0.1", owner.port, owner.ledger.me) as peer:
            assert peer.ask("/v1/heads", {"space": "company"})["heads"]
    finally:
        for connection in held:
            connection.close()


@pytest.mark.parametrize("sent", [
    b"", b"POST /v1/heads HTTP/1.1\r\n", b"POST /v1/heads HTTP/1.1\r\nHost: x\r\nContent-Length: 50\r\n\r\n{",
    b"POST /v1/heads HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\n\r\n{}P"])
def test_unfinished_requests_are_closed(pcs, monkeypatch, sent, tmp_path):  # noqa: F811
    monkeypatch.setattr(server, "SILENT_SECONDS", 1, raising=False)
    pc = pcs("pc")
    anyone = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    anyone.check_hostname, anyone.verify_mode = False, ssl.CERT_NONE
    with anyone.wrap_socket(socket.create_connection(("127.0.0.1", pc.port))) as line:
        line.sendall(sent)
        line.settimeout(8)
        try:
            while line.recv(1000):
                pass
        except TimeoutError:
            pytest.fail("It was still open.")
        except OSError:
            pass


def test_wrong_details_in_a_shared_file_are_refused(pcs, owner, tmp_path):  # noqa: F811
    """Otherwise every search that finds this passage would fail."""
    for wrong in ({"heading": {"a": 1}}, {"page": "2"}, {"row": [1]}, {"sheet": 5}, {"page": True},
                  {"text": "\ud800"}):
        with pytest.raises(BundleError):
            try:
                import_file(owner, tmp_path, passages=[{"text": "Leave.", **wrong}])
            except UnicodeError as error:
                raise BundleError from error
    import_file(owner, tmp_path, passages=[{"text": "Leave.", "page": 1, "heading": "A"},
                                           {"text": "Leave.", "sheet": "S", "row": 2}])


def test_files_of_another_space_are_not_given_out(pcs, owner, tmp_path):  # noqa: F811
    """A publisher claims that a private file belongs to the shared space."""
    private = teach(owner, tmp_path, "Salary list.", space="private")
    [secret] = [entry for entry in owner.ledger.current("private")]
    attacker = pcs("attacker")
    invite(owner, attacker, "publisher")
    forge(attacker.ledger, {**CHANGE, "bundleId": private, "sha256": secret["sha256"],
                            "active": True, "deleted": False})
    owner.sync()
    assert owner.store.shared_file("company", secret["sha256"]) is None
    assert owner.store.shared_file("private", secret["sha256"]) is not None


def test_a_lying_member_cannot_accuse_another(pcs, owner, tmp_path, monkeypatch):  # noqa: F811
    member, liar = pcs("member"), pcs("liar")
    invite(owner, member)
    invite(owner, liar, name="Ravi")
    real_heads, real_lines = liar.ledger.heads, liar.ledger.lines
    member.sync()  # hears that the liar is a member too
    know(member, liar)
    owner.turn_off()
    count = len(real_lines("company")[owner.ledger.me])
    line = json.loads(real_lines("company")[owner.ledger.me][-1])
    line["entry"]["previous"] = "b" * 64  # not signed like this by the owner
    for more in (0, 1):
        line["entry"]["number"] = count + more
        false = _text(line).decode()
        monkeypatch.setattr(liar.ledger, "heads", lambda space: {
            **real_heads(space), owner.ledger.me: [count + more, "c" * 64]})
        monkeypatch.setattr(liar.ledger, "lines", lambda space: {
            **real_lines(space), owner.ledger.me: [false] * (count + more)})
        member.sync()
        assert problem(member) != SPLIT


def test_a_restored_pc_is_not_misled_by_an_older_member(pcs, owner, tmp_path):  # noqa: F811
    member = pcs("member")
    invite(owner, member)
    teach(owner, tmp_path, "Office opens at nine.")  # the member has not heard of it
    trust = owner.ledger._refresh().trust
    owner.ledger._save_trust({**trust, "behind": ["company"]})
    owner.sync()
    with pytest.raises(BundleError, match="may be behind"):
        teach(owner, tmp_path, "Office opens at ten.")
    member.sync()
    owner.sync()
    teach(owner, tmp_path, "Office opens at ten.")


def test_one_broken_member_does_not_stop_the_others(pcs, owner, tmp_path, monkeypatch):  # noqa: F811
    bad, good = pcs("bad"), pcs("good")
    invite(owner, bad, "publisher")
    invite(owner, good, "publisher", name="Ravi")
    teach(good, tmp_path, "Office opens at nine.")
    real = Peer.ask

    def ask(peer, *given, **more):
        if peer.key == bad.ledger.me:
            raise ZeroDivisionError("a mistake that nobody expected")
        return real(peer, *given, **more)
    monkeypatch.setattr(Peer, "ask", ask)
    owner.sync()
    assert "Office opens at nine." in found(owner) and problem(owner)


def test_names_that_windows_keeps_for_itself(pcs):  # noqa: F811
    from AIEngine.bundles.format import SPACE_ID
    assert not any(SPACE_ID.fullmatch(name) for name in ("nul", "con", "aux", "com1", "lpt9"))
    assert all(SPACE_ID.fullmatch(name) for name in ("company", "console", "null", "com", "a1"))


def test_sharing_stays_off_on_a_public_network(tmp_path, monkeypatch):
    monkeypatch.setenv("VTHINK_KEY_FOLDER", str(tmp_path / "keys"))
    monkeypatch.setattr(sharing, "on_public_network", lambda: True)
    monkeypatch.setattr(socket, "create_server", lambda *_: pytest.fail("A port was opened."))
    pc = sharing.Sharing(open_store(tmp_path / "pc"))
    with pytest.raises(BundleError, match="Public"):
        pc.turn_on()
    pc._save_settings(True)
    pc.resume()  # the laptop was started in a cafe
    assert pc.status()["on"] is False and "Public" in pc.status()["problem"]


@pytest.mark.parametrize("said, public", [("0\n", True), ("0\n1\n", False), ("1", False), ("", False)])
def test_what_windows_says_about_the_network(monkeypatch, said, public):
    from types import SimpleNamespace

    from AIEngine import windows
    monkeypatch.setattr(windows.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=said))
    assert windows.on_public_network() is public


def test_wrong_ports_are_explained(pcs):  # noqa: F811
    pc = pcs("pc")
    for address in ("192.168.1.5:99999", "192.168.1.5:²", "192.168.1.5:0"):
        with pytest.raises(BundleError, match="Type the address as"):
            pc.join("0" * 20, address)

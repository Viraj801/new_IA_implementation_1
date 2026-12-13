import hashlib
import io
import json
import zipfile

import numpy as np
import pytest
import torch

from AIEngine.bundles import BundleError
from AIEngine.errors import ModelError
from AIEngine.neural_network import Config, Transformer, package
from AIEngine.neural_network.checkpoint import ModelStore
from AIEngine.network.secure import Peer
from AIEngine.tests.test_sharing import invite, know, owner, pcs, problem, teach, until  # noqa: F401
from AIEngine.tokenizer import Tokenizer

SMALL = Config(vocabulary=270, width=16, layers=1, heads=2, context=64)
MERGES = [(105, 110), (264, 111)]


def model_in(root, version="vthink-0.1", seed=1, **info):
    store = ModelStore(root)
    store.save(version, Transformer(SMALL, seed), Tokenizer(MERGES),
               {"purpose": "answers", "trainedBy": "a private note", **info})
    store.save_decision(version, {"model": 1.0, "least": 0.5})
    return store


def rebuild(parts, **kind):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", **kind) as archive:
        for name, content in parts.items():
            archive.writestr(name, content)
    return data.getvalue()


def with_info(parts, **changes):
    """Change a part and also its fingerprint, as somebody with bad intentions would."""
    info = json.loads(parts["info.json"])
    info["sha256"] = {name: hashlib.sha256(parts[name]).hexdigest()
                      for name in ("weights.npz", "tokenizer.json")}
    info.update(changes)
    return {**parts, "info.json": json.dumps(info).encode()}


def test_a_packed_model_is_the_same_model(tmp_path):
    here, there = model_in(tmp_path / "a"), ModelStore(tmp_path / "b")
    fingerprint = package.pack(here, "vthink-0.1")
    assert package.pack(here, "vthink-0.1") == fingerprint
    file = package.path_of(here, fingerprint)
    assert b"a private note" not in file.read_bytes()
    copy = tmp_path / "copy"
    copy.write_bytes(file.read_bytes())
    assert package.install(there, copy, fingerprint) == "vthink-0.1"
    a, b = here.load("vthink-0.1"), there.load("vthink-0.1")
    assert all(torch.equal(a.model.params[name], b.model.params[name]) for name in a.model.params)
    assert b.tokenizer.encode("in into") == a.tokenizer.encode("in into")
    assert b.decision == a.decision and package.installed(there) == {fingerprint: "vthink-0.1"}
    with pytest.raises(ModelError, match="No model is active"):
        there.active()  # receiving never switches it on


def test_an_own_model_with_the_same_name_is_kept(tmp_path):
    here, there = model_in(tmp_path / "a"), model_in(tmp_path / "b", seed=2)
    fingerprint = package.pack(here, "vthink-0.1")
    before = there.load("vthink-0.1").model.params["token"].clone()
    copy = tmp_path / "copy"
    copy.write_bytes(package.path_of(here, fingerprint).read_bytes())
    name = package.install(there, copy, fingerprint)
    assert name == f"vthink-0.1-{fingerprint[:8]}" and name in there.versions()
    assert torch.equal(there.load("vthink-0.1").model.params["token"], before)

    # Stopped before the package was kept: the next try does not make a second copy.
    package.path_of(there, fingerprint).replace(copy)
    assert package.install(there, copy, fingerprint) == name
    assert len(there.versions()) == 2 and package.path_of(there, fingerprint).exists()


def test_unfinished_models_are_not_shared(tmp_path):
    store = model_in(tmp_path, "early", preview=True)
    store.save("words", Transformer(SMALL), Tokenizer(), {"purpose": "language"})
    for version in ("early", "words"):
        with pytest.raises(ModelError, match="finished"):
            package.pack(store, version)
    with pytest.raises(ModelError):
        package.pack(store, "../x")


def test_harmful_packages_are_refused(tmp_path, monkeypatch):
    store = model_in(tmp_path)
    good = package.path_of(store, package.pack(store, "vthink-0.1")).read_bytes()
    with zipfile.ZipFile(io.BytesIO(good)) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    with np.load(io.BytesIO(parts["weights.npz"])) as saved:
        arrays = dict(saved)

    def weights(**changes):
        data = io.BytesIO()
        np.savez(data, **{**arrays, **changes})
        return with_info({**parts, "weights.npz": data.getvalue()})

    def raw_weights(name, content):
        with zipfile.ZipFile(io.BytesIO(parts["weights.npz"])) as archive:
            inner = {n: archive.read(n) for n in archive.namelist()}
        return with_info({**parts, "weights.npz": rebuild({**inner, name: content})})

    def tokenizer(merges, **changes):
        return with_info({**parts, "tokenizer.json": json.dumps(
            {"format": "vthink-bpe", "version": 1, "merges": merges, **changes}).encode()})

    def config(**changes):
        return with_info(parts, config={**SMALL.to_dict(), **changes})

    def decision(value):
        return {**parts, "decision.json": json.dumps(value).encode()}

    class Run:
        def __reduce__(self):
            return open, (str(tmp_path / "the-program-ran"), "w")
    small_bomb = b"\x93NUMPY\x01\x00v\x00" + (
        "{'descr': '<f4', 'fortran_order': False, 'shape': (900000000000, 16), }".ljust(117)
        + "\n").encode()
    last_row = arrays["token"].copy()
    last_row[-1] = np.nan  # a token that the trial question does not use
    bad = {
        "one hidden value": weights(token=last_row),
        "a changed part": {**parts, "tokenizer.json": parts["tokenizer.json"] + b" "},
        "a program in the weights": weights(token=np.array([Run()], dtype=object)),
        "a wrong shape": weights(token=arrays["token"][:-1]),
        "a huge shape": raw_weights("token.npy", small_bomb),
        "another kind of number": weights(token=arrays["token"].astype("f8")),
        "not a number": weights(token=np.full_like(arrays["token"], np.nan)),
        "endless": weights(token=np.full_like(arrays["token"], np.inf)),
        "too large to calculate": weights(**{n: np.full_like(a, 3e38) for n, a in arrays.items()}),
        "an extra part": weights(more=np.zeros(3, "f4")),
        "huge settings": config(vocabulary=65_536, width=1024, layers=24, heads=16),
        "endless settings": config(width=10 ** 30),
        "no heads": config(heads=0),
        "wrong marks": config(marks=1),
        "settings as text": config(width="16"),
        "new settings": with_info(parts, config={**SMALL.to_dict(), "extra": 1}),
        "a token of the future": tokenizer([[8, 264]]),
        "a token with a job": tokenizer([[2, 8]]),
        "a negative token": tokenizer([[-1, 8]]),
        "too many tokens": tokenizer([[8, 8]] * 1000),
        "broken merges": tokenizer([8]),
        "another tokenizer": tokenizer([], format="other"),
        "a decision as text": decision({"least": "0"}),
        "an endless decision": decision({"least": float("inf")}),
        "no number as decision": decision({"least": float("nan")}),
        "an unknown decision": decision({"run": 1}),
        "a list as decision": decision([1]),
        "a bad name": with_info(parts, version="../../evil"),
        "a name as number": with_info(parts, version=5),
        "another purpose": with_info(parts, purpose="language"),
        "deep text": {**parts, "info.json": b"[" * 90_000},
        "a missing part": {n: c for n, c in parts.items() if n != "decision.json"},
        "a path": {**parts, "../evil.txt": b"x"},
        "a large description": {**parts, "info.json": parts["info.json"] + b" " * 200_000},
    }
    path = tmp_path / "bad.model"
    for name, content in bad.items():
        path.write_bytes(rebuild(content))
        with pytest.raises(ModelError):
            package.check(path)
            pytest.fail(name)
    path.write_bytes(rebuild(parts, compression=zipfile.ZIP_DEFLATED))
    with pytest.raises(ModelError, match="packed"):
        package.check(path)
    with zipfile.ZipFile(path, "w") as archive:  # only one part, so the file is not smaller
        for name, content in parts.items():
            archive.writestr(name, content, zipfile.ZIP_DEFLATED if name == "info.json" else None)
    with pytest.raises(ModelError, match="packed"):
        package.check(path)
    with monkeypatch.context() as patch:  # refused before memory is used for a huge model
        patch.setattr(package, "Transformer", lambda config: pytest.fail("memory was used"))
        path.write_bytes(rebuild(bad["huge settings"]))
        with pytest.raises(ModelError, match="size does not fit"):
            package.check(path)
    for data in (b"", b"text", good[:-30], good[:len(good) // 2]):
        path.write_bytes(data)
        with pytest.raises(ModelError):
            package.check(path)
    assert not (tmp_path / "the-program-ran").exists()
    path.write_bytes(rebuild(parts))
    package.check(path)  # the unchanged parts are fine


def test_long_tokens_are_refused():
    doubling = [[8, 8], *([264 + n, 264 + n] for n in range(40))]
    with pytest.raises(ValueError, match="tokenizer"):
        package._check_tokenizer({"format": "vthink-bpe", "version": 1, "merges": doubling}, 60_000)


def test_members_receive_a_model_and_choose_it_themselves(pcs, owner):  # noqa: F811
    first, second = pcs("first"), pcs("second")
    invite(owner, first)
    invite(owner, second, name="Ravi")
    model_in(owner.store.root)
    owner.share_model("company", "vthink-0.1", "user:1")
    owner.share_model("company", "vthink-0.1", "user:1")  # twice changes nothing
    [model] = owner.ledger.models("company").values()
    first.sync()
    owner.turn_off()
    second.sync()
    assert ModelStore(second.store.root).versions() == []
    know(first, second)
    second.sync()  # from the other member
    for member in (first, second):
        store = ModelStore(member.store.root)
        assert store.versions() == ["vthink-0.1"] and not store.active_path.exists()
        [space] = member.status()["spaces"]
        assert space["models"] == [{"model": "vthink-0.1", "sha256": model["sha256"], "here": True,
                                    "problem": None}]
        store.use_for_answers("vthink-0.1")
        assert store.active()["version"] == "vthink-0.1"


def test_only_the_owner_shares_models(pcs, owner):  # noqa: F811
    publisher = pcs("publisher")
    invite(owner, publisher, "publisher")
    model_in(publisher.store.root, "mine")
    with pytest.raises(BundleError, match="Only the owner"):
        publisher.share_model("company", "mine", "user:1")
    # Even when the publisher's program is changed to sign it anyway.
    publisher.ledger._append("company", {
        "action": "model", "actor": "user:1", "space": "company", "model": "mine",
        "sha256": "a" * 64, "shared": True})
    owner.sync()
    assert owner.ledger.models("company") == {} and owner.ledger.problem() is None
    assert len(owner.ledger.lines("company")[publisher.ledger.me]) == 1


def test_a_stopped_model_is_not_given_out(pcs, owner, tmp_path):  # noqa: F811
    first = pcs("first")
    invite(owner, first)
    model_in(owner.store.root)
    owner.share_model("company", "vthink-0.1", "user:1")
    [sha] = owner.ledger.models("company")
    owner.stop_model("company", sha, "user:1")
    first.sync()
    assert ModelStore(first.store.root).versions() == []
    # Not even when the member's program asks for it.
    with Peer(first.ledger, "127.0.0.1", owner.port, owner.ledger.me) as peer:
        with pytest.raises(BundleError, match="does not have this model"):
            peer.fetch("/v1/model", {"space": "company", "sha256": sha}, tmp_path / "x", 10 ** 8)
    with pytest.raises(BundleError, match="not shared"):
        owner.stop_model("company", sha, "user:1")
    owner.share_model("company", "vthink-0.1", "user:1")  # and it can be shared again
    first.sync()
    assert ModelStore(first.store.root).versions() == ["vthink-0.1"]


def test_a_false_or_harmful_model_does_not_stop_sharing(pcs, owner, tmp_path, monkeypatch):  # noqa: F811
    member = pcs("member")
    invite(owner, member)
    model_in(owner.store.root)
    owner.share_model("company", "vthink-0.1", "user:1")
    false = tmp_path / "false"
    false.write_bytes(b"another file")
    real = owner._model_file
    owner.turn_off()
    owner._model_file = lambda fingerprint: false
    owner.turn_on()
    member.sync()
    assert "does not match" in problem(member)
    owner.turn_off()
    owner._model_file = real
    owner.turn_on()
    member.sync()  # tried again, because only that one answer was false
    assert ModelStore(member.store.root).versions() == ["vthink-0.1"] and problem(member) is None

    harmful = b"signed by the owner, but not a model"
    sha = hashlib.sha256(harmful).hexdigest()
    package.path_of(ModelStore(owner.store.root), sha).write_bytes(harmful)
    owner.ledger.share_model("company", "new", sha, True, "user:1")
    teach(owner, tmp_path, "Office opens at nine.")
    member.sync()
    assert len(member.store.active_paths("company")) == 2  # files still arrive
    assert "cannot be used" in problem(member)
    asked = []
    monkeypatch.setattr("AIEngine.network.sharing.Peer.fetch", lambda *a: asked.append(a))
    member.sync()
    assert asked == []  # the same bad file is not fetched every half minute
    [bad] = [m for m in member.status()["spaces"][0]["models"] if m["sha256"] == sha]
    assert bad["here"] is False and "cannot be used" in bad["problem"]


def test_an_owner_makes_a_lost_package_again(pcs, owner):  # noqa: F811
    member = pcs("member")
    invite(owner, member)
    store = model_in(owner.store.root)
    owner.share_model("company", "vthink-0.1", "user:1")
    member.sync()
    [sha] = owner.ledger.models("company")
    package.path_of(store, sha).unlink()  # as after restoring a backup
    know(owner, member)
    owner.sync()
    assert package.path_of(store, sha).exists() and store.versions() == ["vthink-0.1"]


def test_models_through_the_service(pcs, owner):  # noqa: F811
    from fastapi.testclient import TestClient

    from AIEngine.service import create_app
    client = TestClient(create_app(None, "k" * 32, owner),
                        headers={"X-Engine-Key": "k" * 32, "X-Actor": "user:7"})
    assert client.get("/models").json() == []
    model_in(owner.store.root)
    model_in(owner.store.root, "vthink-0.2", preview=True)
    assert client.post("/models/activate", json={"version": "none"}).status_code == 503
    assert client.post("/models/activate", json={"version": "vthink-0.1"}).status_code == 200
    assert client.get("/models").json() == [
        {"version": "vthink-0.1", "active": True, "previous": False, "finished": True, "received": False},
        {"version": "vthink-0.2", "active": False, "previous": False, "finished": False, "received": False}]
    path = "/network/spaces/company/models"
    assert "finished" in client.post(path, json={"version": "vthink-0.2"}).json()["error"]
    assert client.post(path, json={"version": "vthink-0.1"}).status_code == 200
    [model] = client.get("/network").json()["spaces"][0]["models"]
    assert client.get("/knowledge/history").json()["entries"][0]["shared"] is True
    assert client.delete(f"{path}/{model['sha256']}").status_code == 200
    assert client.get("/network").json()["spaces"][0]["models"] == []

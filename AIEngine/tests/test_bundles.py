import hashlib
import json
import zipfile

import pytest

from AIEngine.bundles import (BundleError, DocumentInput, KnowledgeStore, read_bundle,
                              read_extracted)
from AIEngine.config import Limits

LIMITS = Limits(min_free_bytes=0)


@pytest.fixture
def store(tmp_path):
    return KnowledgeStore(tmp_path / "data", LIMITS)


@pytest.fixture
def policy(tmp_path):
    path = tmp_path / "छुट्टी policy.md"
    path.write_text("Employees get 12 days of leave.", "utf-8")
    return DocumentInput(path, {"passages": [{"text": "Employees get 12 days of leave."}]})


def add(store, document, space="company", **options):
    return store.create(space, "Leave policy", [document], **options).bundle_id


def rewrite(source, target, changes=None, extra=(), fix_checksums=True):
    """Copy a bundle while changing parts of it, as damage or an attacker would."""
    with zipfile.ZipFile(source) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    files.update(changes or {})
    if fix_checksums:
        files["checksums.sha256"] = "".join(
            f"{hashlib.sha256(data).hexdigest()}  {name}\n"
            for name, data in files.items() if name != "checksums.sha256").encode()
    with zipfile.ZipFile(target, "w") as archive:
        for name, data in [*files.items(), *extra]:
            archive.writestr(name, data)
    return target


def stored(store):
    return next(store.knowledge.glob("*.vkb"))


def manifest_with(source, **changes):
    with zipfile.ZipFile(source) as archive:
        return json.dumps({**json.loads(archive.read("manifest.json")), **changes}).encode()


def test_create_activate_and_read(store, policy):
    bundle = add(store, policy)
    assert store.active_paths("company") == []
    store.set_active(bundle, True)
    [path] = store.active_paths("company")
    assert store.inspect(bundle).documents[0]["fileName"] == "छुट्टी policy.md"
    assert read_extracted(path, "document_001")["passages"][0]["text"].startswith("Employees")


def test_spaces_are_separate(store, policy):
    store.set_active(add(store, policy), True)
    assert store.active_paths("personal") == []
    add(store, policy, space="personal")  # the same file may exist in another space


def test_export_and_import_on_another_computer(store, policy, tmp_path):
    bundle = add(store, policy)
    exported = store.export(bundle, tmp_path)
    other = KnowledgeStore(tmp_path / "other", LIMITS)
    assert other.import_bundle(exported).bundle_id == bundle
    assert not other.list_bundles()[0]["active"]
    with pytest.raises(BundleError, match="already exists"):
        store.export(bundle, tmp_path)


def test_duplicates_are_rejected(store, policy, tmp_path):
    bundle = add(store, policy)
    with pytest.raises(BundleError, match="already in"):
        add(store, policy)
    with pytest.raises(BundleError, match="already stored"):
        store.import_bundle(store.export(bundle, tmp_path))


def test_update_rollback_and_confirm(store, policy):
    bundle = add(store, policy)
    store.set_active(bundle, True)
    policy.path.write_text("Employees get 15 days of leave.", "utf-8")
    add(store, policy, bundle_id=bundle)
    assert store.inspect(bundle).version == 2
    assert store.list_bundles()[0]["active"]
    assert store.rollback(bundle) == 1
    add(store, policy, bundle_id=bundle)
    assert store.inspect(bundle).version == 3
    store.confirm(bundle)
    assert len(list(store.knowledge.glob("*.vkb"))) == 1
    with pytest.raises(BundleError, match="no previous"):
        store.rollback(bundle)


def test_delete_keeps_models_and_other_bundles(store, policy, tmp_path):
    model = store.root / "Models" / "model.bin"
    model.write_bytes(b"weights")
    other = tmp_path / "other.txt"
    other.write_text("Other")
    first, second = add(store, policy), add(store, DocumentInput(other))
    store.delete(first)
    assert [entry["bundleId"] for entry in store.list_bundles()] == [second]
    assert store.inspect(second) and model.exists()
    assert not list(store.knowledge.glob(f"{first}*"))


def contents(path):
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def test_no_damaged_byte_can_change_content(store, policy, tmp_path):
    add(store, policy)
    data, good = stored(store).read_bytes(), contents(stored(store))
    path, rejected = tmp_path / "damaged.vkb", 0
    for position in range(len(data)):
        damaged = bytearray(data)
        damaged[position] ^= 0xFF
        path.write_bytes(damaged)
        try:
            read_bundle(path)
        except BundleError:
            rejected += 1
        else:
            # Unused ZIP header fields may differ, but never the content.
            assert contents(path) == good
    assert rejected > len(data) / 2


def test_changed_content_and_cut_files_are_rejected(store, policy, tmp_path):
    add(store, policy)
    changed = rewrite(stored(store), tmp_path / "a.vkb",
                      {"original/document_001.md": b"Employees get 99 days."}, fix_checksums=False)
    with pytest.raises(BundleError, match="Checksum failed"):
        store.import_bundle(changed)
    cut = tmp_path / "b.vkb"
    cut.write_bytes(stored(store).read_bytes()[:-40])
    with pytest.raises(BundleError, match="damaged"):
        store.import_bundle(cut)
    assert list(store.staging.iterdir()) == []


@pytest.mark.parametrize("name", ["../evil.txt", "original/../../evil.txt", "C:/evil.txt",
                                  "/evil.txt", "run.exe"])
def test_unsafe_names_are_rejected(store, policy, tmp_path, name):
    add(store, policy)
    with pytest.raises(BundleError, match="unsafe|damaged"):
        read_bundle(rewrite(stored(store), tmp_path / "x.vkb", extra=[(name, b"x")]))


def test_backslash_name_is_rejected(store, policy, tmp_path):
    add(store, policy)
    path = rewrite(stored(store), tmp_path / "x.vkb", extra=[("original/evil.txt", b"x")])
    # Python's ZIP writer would change the backslash, so put it in the raw bytes.
    path.write_bytes(path.read_bytes().replace(b"original/evil.txt", b"original\\evil.txt"))
    with pytest.raises(BundleError, match="unsafe"):
        read_bundle(path)


@pytest.mark.parametrize("change", [
    {"formatVersion": 2}, {"formatVersion": True}, {"format": "zip"}, {"bundleId": "../x"},
    {"spaceId": "A B"}, {"bundleVersion": 0}, {"documents": []}, {"documents": [1]}])
def test_bad_manifest_is_rejected(store, policy, tmp_path, change):
    add(store, policy)
    manifest = manifest_with(stored(store), **change)
    with pytest.raises(BundleError):
        read_bundle(rewrite(stored(store), tmp_path / "x.vkb", {"manifest.json": manifest}))


def test_size_limits(store, policy):
    add(store, policy)
    for limits in (Limits(bundle_bytes=10), Limits(unpacked_bytes=10), Limits(files=2)):
        with pytest.raises(BundleError):
            read_bundle(stored(store), limits)


def test_import_cannot_move_a_bundle_to_another_space(store, policy, tmp_path):
    add(store, policy)
    manifest = manifest_with(stored(store), spaceId="personal", bundleVersion=2)
    moved = rewrite(stored(store), tmp_path / "x.vkb", {"manifest.json": manifest})
    with pytest.raises(BundleError, match="different knowledge space"):
        store.import_bundle(moved)


def test_power_cut_before_the_switch_keeps_old_version(store, policy, monkeypatch):
    bundle = add(store, policy)
    with monkeypatch.context() as patch:
        patch.setattr(KnowledgeStore, "_save", lambda *_: (_ for _ in ()).throw(OSError("cut")))
        with pytest.raises(OSError):
            add(store, policy, bundle_id=bundle)
    (store.staging / "half.tmp").write_bytes(b"half")
    reopened = KnowledgeStore(store.root, LIMITS)
    assert reopened.inspect(bundle).version == 1
    assert list(reopened.staging.iterdir()) == []
    assert len(list(reopened.knowledge.glob("*.vkb"))) == 1


def test_interrupted_delete_is_finished(store, policy, monkeypatch):
    bundle = add(store, policy)
    with monkeypatch.context() as patch:
        patch.setattr(KnowledgeStore, "_finish_delete",
                      lambda *_: (_ for _ in ()).throw(OSError("cut")))
        with pytest.raises(OSError):
            store.delete(bundle)
    assert store.list_bundles() == []
    assert list(KnowledgeStore(store.root, LIMITS).knowledge.glob("*.vkb")) == []


@pytest.mark.parametrize("damage", ["missing", "corrupt"])
def test_lost_catalog_is_rebuilt_inactive(store, policy, damage):
    bundle = add(store, policy)
    store.set_active(bundle, True)
    if damage == "missing":
        store.catalog_path.unlink()
    else:
        store.catalog_path.write_text("{broken")
    [entry] = KnowledgeStore(store.root, LIMITS).list_bundles()
    assert entry["bundleId"] == bundle and not entry["active"]


def test_low_disk_space(tmp_path, policy):
    store = KnowledgeStore(tmp_path / "data", Limits(min_free_bytes=10 ** 18))
    with pytest.raises(BundleError, match="free space"):
        add(store, policy)


def test_changes_are_audited(store, policy):
    bundle = add(store, policy, actor="admin1")
    with pytest.raises(BundleError):
        store.rollback(bundle)
    lines = (store.root / "Audit" / "knowledge.jsonl").read_text("utf-8").splitlines()
    records = [json.loads(line) for line in lines]
    assert [(r["action"], r["result"]) for r in records] == [("create", "ok"),
                                                             ("rollback", "failed")]
    assert records[0]["actor"] == "admin1" and "Employees" not in "".join(lines)

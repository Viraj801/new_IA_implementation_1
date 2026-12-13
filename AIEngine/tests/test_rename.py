"""The change from the old names: nothing is lost, and the old names do not come back."""
import json
import shutil
import subprocess
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from AIEngine import config, old_names, rename_data
from AIEngine.backup import BackupStore
from AIEngine.backup import store as store_module
from AIEngine.bundles import DocumentInput
from AIEngine.errors import ModelError
from AIEngine.ledger import Ledger, open_store
from AIEngine.neural_network import Config, Transformer
from AIEngine.neural_network.checkpoint import ModelStore
from AIEngine.retrieval import SearchEngine
from AIEngine.tests.test_bundles import contents, rewrite
from AIEngine.tokenizer import Tokenizer

PROJECT = Path(__file__).parents[2]


def to_old(root):
    """Turn a new data folder into one from before the change."""
    for path in (root / "Knowledge").glob("*.vkb"):
        path.rename(path.with_suffix(".qkb"))
    models = root / old_names.MODELS
    (root / old_names.NEW_MODELS).rename(models)
    folder = (models / "checkpoints/vthink-0.1").rename(models / "checkpoints/qkey-0.1")
    tokenizer = json.loads((folder / "tokenizer.json").read_text("utf-8"))
    (folder / "tokenizer.json").write_text(json.dumps({**tokenizer, "format": "qkey-bpe"}), "utf-8")
    info = json.loads((folder / "info.json").read_text("utf-8"))
    info["version"] = "qkey-0.1"
    info["sha256"]["tokenizer.json"] = old_names._hash(folder / "tokenizer.json")
    (folder / "info.json").write_text(json.dumps(info), "utf-8")
    (models / "active.json").write_text('{"version": "qkey-0.1", "previous": null}', "utf-8")


@pytest.fixture
def old(tmp_path, monkeypatch):
    """An old installation with a bundle, a model, a chat, training files and keys."""
    monkeypatch.setenv("VTHINK_KEY_FOLDER", str(tmp_path / "old-keys"))
    root = tmp_path / "old"
    store = open_store(root)
    source = tmp_path / "leave.txt"
    source.write_text("x", "utf-8")
    bundle = store.create("company", "Leave", [
        DocumentInput(source, {"passages": [{"text": "Employees get 12 days of leave."}]})])
    store.set_active(bundle.bundle_id, True)
    SearchEngine(store).search("company", "leave")
    models = ModelStore(root)
    models.save("vthink-0.1", Transformer(Config(300, 24, 1, 2, 64)), Tokenizer(),
                {"purpose": "answers"})
    models.save_decision("vthink-0.1", {"least": 1.0})
    (root / "Conversations/2026-12").mkdir(parents=True)
    (root / "Conversations/2026-12/user_1.jsonl").write_text('{"question": "qkey?"}\n', "utf-8")
    training = root / "Models/training_data"
    training.mkdir()
    Tokenizer().save(training / "tokenizer.json")
    (training / "progress-qkey-0.1.pt").write_bytes(b"progress")
    to_old(root)
    monkeypatch.setenv("VTHINK_KEY_FOLDER", str(tmp_path / "new-keys"))
    return root


def snapshot(root):
    return {path.relative_to(root).as_posix(): path.read_bytes()
            for path in root.rglob("*") if path.is_file()}


def copy(old):
    new = old.with_name("new")
    rename_data.copy(old, new, old.with_name("old-keys"))
    return new


def test_everything_arrives_and_the_old_data_is_untouched(old):
    before = snapshot(old), snapshot(old.with_name("old-keys"))
    new = copy(old)
    assert (snapshot(old), snapshot(old.with_name("old-keys"))) == before
    assert rename_data.check(new) == {"bundles": 1, "model": "vthink-0.1", "chats": 1}
    store = open_store(new)
    [result] = SearchEngine(store).search("company", "leave")
    assert result.passage["text"] == "Employees get 12 days of leave."
    assert ModelStore(new).load().decision == {"least": 1.0}
    assert (new / "Conversations/2026-12/user_1.jsonl").read_text("utf-8") == '{"question": "qkey?"}\n'
    names = [path.as_posix() for path in new.rglob("*")]
    assert not [name for name in names if "qkey" in name or name.endswith(".qkb")]
    assert (new / "Models/training_data/progress-vthink-0.1.pt").read_bytes() == b"progress"
    assert "qkey" not in (new / "Models/training_data/tokenizer.json").read_text("utf-8")


def test_changed_history_is_noticed_after_the_copy(old):
    [line] = (old / "Ledger").rglob("*.jsonl")
    line.write_bytes(line.read_bytes().split(b"\n")[0] + b"\n")  # the end was cut off
    with pytest.raises(rename_data.RenameError):
        rename_data.check(copy(old))


def test_running_again_keeps_newer_data(old):
    new = copy(old)
    (new / "Conversations/2026-12/user_1.jsonl").write_text("newer", "utf-8")
    store = open_store(new)
    store.set_active(store.list_bundles()[0]["bundleId"], False)  # moves the history on
    copy(old)
    assert (new / "Conversations/2026-12/user_1.jsonl").read_text("utf-8") == "newer"
    assert Ledger(new).problem() is None


def test_stopped_copy_leaves_nothing_and_can_be_repeated(old, monkeypatch):
    real, count = shutil.copy2, []

    def fail(source, target):
        count.append(1)
        if len(count) == 4:
            raise OSError("stopped")
        return real(source, target)
    monkeypatch.setattr(shutil, "copy2", fail)
    with pytest.raises(OSError):
        copy(old)
    assert not old.with_name("new").exists() and not old.with_name("new.copying").exists()
    monkeypatch.setattr(shutil, "copy2", real)
    old.with_name("new.copying").mkdir()  # as after a power cut
    assert rename_data.check(copy(old))["bundles"] == 1


def test_damaged_copy_is_refused(old, monkeypatch):
    real = shutil.copy2

    def damage(source, target):
        real(source, target)
        if Path(target).name == "weights.npz":
            Path(target).write_bytes(b"wrong")
    monkeypatch.setattr(shutil, "copy2", damage)
    with pytest.raises(rename_data.RenameError, match="weights.npz"):
        copy(old)
    assert not old.with_name("new").exists()


def test_a_different_key_is_never_replaced(old):
    folder = old.with_name("new-keys")
    folder.mkdir()
    (folder / "node_key.dat").write_bytes(b"another")
    with pytest.raises(rename_data.RenameError, match="different key"):
        copy(old)
    assert (folder / "node_key.dat").read_bytes() == b"another"


def test_damaged_old_model_stays_noticed(old):
    (old / old_names.MODELS / "checkpoints/qkey-0.1/weights.npz").write_bytes(b"wrong")
    with pytest.raises(ModelError, match="damaged"):
        rename_data.check(copy(old))


def test_old_backup_can_be_restored(old, tmp_path, monkeypatch):
    monkeypatch.setenv("VTHINK_KEY_FOLDER", str(tmp_path / "old-keys"))
    with monkeypatch.context() as before:
        before.setattr(store_module, "FOLDERS", (*store_module.FOLDERS[:5], old_names.MODELS))
        backups = BackupStore.__new__(BackupStore)  # the old data is only read, never opened
        backups.root = old
        backups.store = SimpleNamespace(ledger=Ledger(old), paused=nullcontext)
        with open(tmp_path / "old.backup", "wb") as output:
            backups._write_archive(output, bytes(32), {"users": []})
    store_module.unpack(tmp_path / "old.backup", bytes(32), tmp_path / "opened")
    store_module.switch(tmp_path / "restored", tmp_path / "opened")
    assert rename_data.check(tmp_path / "restored")["model"] == "vthink-0.1"


def test_old_bundle_file_can_still_be_imported(old, tmp_path):
    [path] = (old / "Knowledge").glob("*.qkb")
    manifest = contents(path)["manifest.json"].replace(b'"vkb"', b'"qkb"')
    assert b'"qkb"' in manifest
    changed = rewrite(path, tmp_path / "a.qkb", {"manifest.json": manifest})
    store = open_store(tmp_path / "fresh")
    store.import_bundle(changed)
    assert [bundle["title"] for bundle in store.list_bundles()] == ["Leave"]
    assert len(list(store.knowledge.glob("*.vkb"))) == 1


def test_never_starts_empty_beside_old_data(tmp_path, monkeypatch):
    monkeypatch.delenv("VTHINK_DATA_ROOT", raising=False)
    monkeypatch.setattr(config, "NEW_ROOT", tmp_path / "new")
    monkeypatch.setattr(config, "OLD_ROOT", tmp_path / "old")
    assert config.data_root() == tmp_path / "new"
    (tmp_path / "old").mkdir()
    with pytest.raises(SystemExit, match="rename-data"):
        config.data_root()
    (tmp_path / "new").mkdir()
    assert config.data_root() == tmp_path / "new"


# Files that must still know the old names.
ALLOWED = {"AIEngine/old_names.py", "AIEngine/rename_data.py", "AIEngine/config.py",
           "AIEngine/bundles/format.py", "AIEngine/tokenizer/bpe.py",
           "AIEngine/tests/test_rename.py", "VThink.Web/src/Knowledge.tsx", ".gitignore",
           "scripts/rename-data.ps1", "scripts/setup-database.ps1", "scripts/protect-data.ps1",
           "Documentation/REQUIREMENTS.md", "Documentation/COMMAND_LOG.md",
           "Documentation/EXAM_RESULTS.md", "Documentation/GUIDE.md"}


def test_old_name_does_not_come_back():
    if not (PROJECT / ".git").exists() or not shutil.which("git"):
        pytest.skip("not a Git folder")
    found = subprocess.run(["git", "grep", "-ilE", "qkey|qkb", "--", ":!*.pdf"], cwd=PROJECT,
                           capture_output=True, text=True).stdout.splitlines()
    files = subprocess.run(["git", "ls-files"], cwd=PROJECT, capture_output=True,
                           text=True).stdout.splitlines()
    named = [name for name in files if "qkey" in name.lower() and "blueprint" not in name]
    assert set(found) <= ALLOWED and named == []

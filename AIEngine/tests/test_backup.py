import io
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from AIEngine.backup import BackupStore, vault
from AIEngine.backup.store import _inside, same_disk, switch, unpack
from AIEngine.bundles import DocumentInput, KnowledgeStore
from AIEngine.errors import BackupError

LOGIN = {"users": [{"id": 1, "email": "asha@example.com"}], "spaces": []}


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setattr("AIEngine.config.Limits.min_free_bytes", 0)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "windows"))
    store = KnowledgeStore(tmp_path / "data")
    source = tmp_path / "rules.txt"
    source.write_text("Twelve days of leave.")
    store.set_active(store.create("company", "Rules", [DocumentInput(source)]).bundle_id, True)
    for name in ("Conversations/2026-12/user_1.jsonl", "Audio/voices/user_1/rec_1.wav",
                 "Models/qkey_base_model/active.json", "Models/training_data/big.npz",
                 "Working/draft.txt", "Audio/messages/half.wav.tmp"):
        path = store.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"private words in {name}")
    return store


@pytest.fixture
def backups(data, tmp_path):
    made = BackupStore(data)
    made.recovery = made.create_key()
    made.set_settings(str(tmp_path / "disk"), 2, True)
    return made


def files(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_backup_and_restore_bring_everything_back(data, backups, tmp_path):
    backup = tmp_path / "disk" / backups.run(LOGIN)["name"]
    before = files(data.root)
    target = tmp_path / "data.restoring"
    unpack(backup, vault.key_from_text(backups.recovery), target)
    assert json.loads((target / "login.json").read_text()) == LOGIN
    restored = files(target)
    assert "Audio/voices/user_1/rec_1.wav" in restored
    assert not [n for n in restored if "training_data" in n or "Working" in n or ".tmp" in n]
    kept = switch(data.root, target)
    assert files(kept) == before  # the old data is never deleted
    again = KnowledgeStore(data.root)
    assert len(again.active_paths("company")) == 1
    assert not (data.root / "login.json").exists()
    assert BackupStore(again).settings()["folder"] == str(tmp_path / "disk")


def test_backup_hides_its_content(backups, tmp_path):
    raw = (tmp_path / "disk" / backups.run(LOGIN)["name"]).read_bytes()
    for text in (b"private", b"asha", b"Conversations", b"catalog", b"PK\x03\x04"):
        assert text not in raw
    assert vault.load_key() not in vault.key_path().read_bytes()


def test_any_damage_is_noticed(monkeypatch):
    monkeypatch.setattr(vault, "PIECE", 16)
    key, output = os.urandom(32), io.BytesIO()
    sealer = vault.Sealer(output, key)
    sealer.write(b"x" * 40)
    sealer.finish()
    good = output.getvalue()

    def read(data, with_key=key):
        return b"".join(vault.unseal(io.BytesIO(data), with_key))
    assert read(good) == b"x" * 40
    piece, head = 32, vault.HEADER
    bad = [good[:n] + bytes([good[n] ^ 1]) + good[n + 1:] for n in range(len(good))]
    bad += [good[:n] for n in range(len(good))] + [good + b"!", good + good[head:]]
    bad.append(good[:head] + good[head + piece:head + 2 * piece] + good[head:head + piece]
               + good[head + 2 * piece:])  # two pieces swapped
    for data in bad:
        with pytest.raises(BackupError):
            read(data)
    with pytest.raises(BackupError, match="different key"):
        read(good, os.urandom(32))


def test_exact_piece_sizes(monkeypatch):
    monkeypatch.setattr(vault, "PIECE", 16)
    for size in (0, 1, 15, 16, 17, 32, 33):
        output, key = io.BytesIO(), bytes(32)
        sealer = vault.Sealer(output, key)
        sealer.write(b"a" * size)
        sealer.finish()
        assert b"".join(vault.unseal(io.BytesIO(output.getvalue()), key)) == b"a" * size


def test_recovery_key_survives_typing_habits():
    key = os.urandom(32)
    text = vault.recovery_text(key)
    assert vault.key_from_text(f"  {text.lower().replace('-', ' ')} ") == key
    assert vault.key_from_text(text.replace("O", "0").replace("I", "1").replace("B", "8")) == key
    wrong = ("A" if text[0] != "A" else "C") + text[1:]
    for bad in (wrong, text[:-1], "", "hello"):
        with pytest.raises(BackupError):
            vault.key_from_text(bad)


def test_the_key_is_made_once(backups):
    with pytest.raises(BackupError):
        backups.create_key()
    assert vault.recovery_text(vault.load_key()) == backups.recovery


def test_old_backups_are_removed_but_other_files_stay(backups, tmp_path):
    disk = tmp_path / "disk"
    others = ["vthink-20200101-000000.backup", "vthink-20200102-000000.backup", "photo.jpg",
              "vthink-old.backup", "vthink-20200103-000000.backup.partial"]
    for name in others:
        (disk / name).write_bytes(b"x")
    newest = backups.run(LOGIN)["name"]
    assert {p.name for p in disk.iterdir()} == {newest, others[1], "photo.jpg", "vthink-old.backup"}


def test_due_once_a_day(backups, tmp_path):
    assert backups.status()["due"]
    backups.run(LOGIN)
    assert not backups.status()["due"] and backups.status()["last"]["ok"]
    [made] = (tmp_path / "disk").iterdir()
    old = datetime.now(timezone.utc) - timedelta(hours=25)
    made.rename(made.with_name(f"vthink-{old:%Y%m%d-%H%M%S}.backup"))
    assert backups.status()["due"]
    backups.set_settings(str(tmp_path / "disk"), 2, False)
    assert not backups.status()["due"]


def test_problems_are_reported_and_leave_nothing_behind(data, backups, tmp_path, monkeypatch):
    for folder in ("backups", r"..\x", r"\\server\share", str(data.root / "Backups")):
        with pytest.raises(BackupError):
            backups.set_settings(folder, 5, True)

    def fail(*_):
        raise OSError(28, "No space left")
    with monkeypatch.context() as patch:
        patch.setattr(BackupStore, "_write_archive", fail)
        with pytest.raises(BackupError, match="No space left"):
            backups.run(LOGIN)
    assert list((tmp_path / "disk").iterdir()) == []
    assert backups.status()["last"]["ok"] is False
    (tmp_path / "disk").rmdir()
    with pytest.raises(BackupError, match="disk connected"):
        backups.run(LOGIN)


def test_restore_refuses_unexpected_names(tmp_path):
    for name in ("../x", "Knowledge/../../x", "C:/x", "/x", "Working/x", "Audio/a:b", r"Audio\..\x"):
        with pytest.raises(BackupError):
            _inside(tmp_path, name)
    assert _inside(tmp_path, "Audio/a/b.wav") == tmp_path / "Audio" / "a" / "b.wav"


def test_damaged_backup_leaves_no_folder(backups, tmp_path):
    path = tmp_path / "disk" / backups.run(LOGIN)["name"]
    path.write_bytes(path.read_bytes()[:-5])
    with pytest.raises(BackupError):
        unpack(path, vault.load_key(), tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_same_disk(tmp_path):
    assert same_disk(tmp_path, tmp_path / "x")
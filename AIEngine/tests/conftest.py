import pytest


@pytest.fixture(autouse=True)
def own_keys(tmp_path, monkeypatch):
    """Tests make their own keys and never touch the real ones."""
    monkeypatch.setenv("QKEYAI_KEY_FOLDER", str(tmp_path / "windows-keys"))

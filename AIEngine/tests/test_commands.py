import sys

import pytest

from AIEngine import knowledge


@pytest.fixture
def run(tmp_path, monkeypatch, capfd):
    monkeypatch.setenv("VTHINK_DATA_ROOT", str(tmp_path / "data"))
    monkeypatch.setattr("AIEngine.config.Limits.min_free_bytes", 0)

    class Plain:  # the command line sets the encoding of the real screen
        def __init__(self, stream):
            self.stream = stream

        def __getattr__(self, name):
            return getattr(self.stream, name)

        def reconfigure(self, **_):
            pass

    def command(*arguments):
        monkeypatch.setattr(sys, "argv", ["knowledge", *map(str, arguments)])
        monkeypatch.setattr(sys, "stdout", Plain(sys.stdout))
        monkeypatch.setattr(sys, "stderr", Plain(sys.stderr))
        knowledge.main()
        output = capfd.readouterr()
        return output.out + output.err
    return command


def test_forgotten_approval_is_explained_and_easy(run, tmp_path):
    notes = tmp_path / "notes.md"
    notes.write_text("The office opens at 9.", "utf-8")
    assert "No drafts are waiting" in run("approve")
    read = run("read", notes, "--space", "test", "--title", "Notes")
    draft = read.split("Draft: ")[1].split()[0]
    for command in ("search", "ask"):
        message = run(command, "office", "--space", "test")
        assert "Nothing is approved" in message and f"approve {draft}" in message
    assert draft in run("approve", "viraj")
    assert "is active" in run("approve")  # no name needed for the only draft
    assert "The office opens at 9." in run("search", "office", "--space", "test")
    assert "No matching passages" in run("search", "volcano", "--space", "test")


def test_search_in_the_wrong_space_names_the_others(run, tmp_path):
    for space, text in (("personal", "My resume"), ("test", "Office rules")):
        (tmp_path / f"{space}.md").write_text(text, "utf-8")
        run("read", tmp_path / f"{space}.md", "--space", space, "--title", space)
        run("approve")
    message = run("search", "resume", "--space", "test")
    assert "Other spaces: personal" in message and "My resume" not in message


def test_two_drafts_need_a_name(run, tmp_path):
    for name in ("a", "b"):
        (tmp_path / f"{name}.md").write_text(name * 5, "utf-8")
        run("read", tmp_path / f"{name}.md", "--space", "test", "--title", name)
    assert "More than one draft" in run("approve")

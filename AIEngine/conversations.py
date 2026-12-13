"""Questions and answers, kept only in files on the local drive.

Conversations/YYYY-MM/user_<id>.jsonl holds one line per question. Every line names its space and
its chat. Conversations/titles.json holds the names that people gave to their chats.
"""
import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .windows import replace

EARLIER = "earlier"  # questions from before there were separate chats
CHAT_ID = rf"^({EARLIER}|chat_[0-9a-f]{{12}})$"
EARLIER_TITLE = "Earlier questions"
GREETING = "basic reply"  # the model version of an answer that is not from the files
LONGEST_TITLE = 80


class ConversationStore:
    def __init__(self, root: Path):
        self.folder = Path(root) / "Conversations"
        self.titles = self.folder / "titles.json"
        self._lock = threading.RLock()

    def add(self, user_id: int, record: dict, chat: str | None = None) -> str:
        """Keep one question. Without a chat, a new one starts. Returns the chat."""
        chat = chat or f"chat_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)
        path = self.folder / now.strftime("%Y-%m") / f"user_{user_id}.jsonl"
        line = json.dumps({"timeUtc": now.isoformat(timespec="seconds"), "chat": chat,
                           **record}, ensure_ascii=False)
        with self._lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as output:
                output.write(line + "\n")
        return chat

    def history(self, user_id: int, space_id: str, chat: str, limit: int = 200) -> list[dict]:
        """The newest messages of one chat, oldest first."""
        return self._newest(f"*/user_{user_id}.jsonl",
                            lambda record: _is_in(record, space_id, chat), limit)[::-1]

    def chats(self, user_id: int, space_id: str, limit: int = 100) -> list[dict]:
        """The chats of one person in one space, the one used last first."""
        with self._lock:
            records = self._newest(f"*/user_{user_id}.jsonl",
                                   lambda record: record["space"] == space_id)
            names = self._titles().get(str(user_id), {}).get(space_id, {})
        found: dict[str, list[dict]] = {}
        for record in records:
            found.setdefault(record.get("chat", EARLIER), []).append(record)
        return [{"chat": chat, "timeUtc": records[0]["timeUtc"],
                 "title": names.get(chat) or _title(chat, records[::-1])}
                for chat, records in list(found.items())[:limit]]

    def rename(self, user_id: int, space_id: str, chat: str, title: str) -> None:
        with self._lock:
            titles = self._titles()
            names = titles.setdefault(str(user_id), {}).setdefault(space_id, {})
            names[chat] = " ".join(title.split())
            self._write(self.titles, json.dumps(titles, ensure_ascii=False, indent=1))

    def delete(self, user_id: int, space_id: str, chat: str) -> list[dict]:
        """Remove a chat from the drive. Returns what was removed."""
        removed = []
        with self._lock:
            for path in self.folder.glob(f"*/user_{user_id}.jsonl"):
                kept = []
                for line in path.read_text("utf-8").splitlines():
                    record = _read(line)
                    if record and _is_in(record, space_id, chat):
                        removed.append(record)
                    else:
                        kept.append(line + "\n")
                self._write(path, "".join(kept))
            titles = self._titles()
            if titles.get(str(user_id), {}).get(space_id, {}).pop(chat, None):
                self._write(self.titles, json.dumps(titles, ensure_ascii=False, indent=1))
        return removed

    def unanswered(self, space_id: str, limit: int = 100) -> list[dict]:
        """Questions the bot refused, newest first and without names."""
        found = self._newest("*/user_*.jsonl", lambda record: record["space"] == space_id
                             and not record["answered"], limit)
        return [{key: record.get(key) for key in ("timeUtc", "question", "reason")}
                for record in found]

    def _newest(self, pattern: str, wanted, limit: int | None = None) -> list[dict]:
        with self._lock:
            lines = [line for path in sorted(self.folder.glob(pattern))
                     for line in path.read_text("utf-8").splitlines()]
        records = [record for record in map(_read, lines) if record and wanted(record)]
        # Of two questions at the same time, the one written later is the newer one.
        return sorted(records, key=lambda record: record["timeUtc"])[::-1][:limit]

    def _titles(self) -> dict:
        return json.loads(self.titles.read_text("utf-8")) if self.titles.exists() else {}

    @staticmethod
    def _write(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
        temporary.write_text(text, "utf-8")
        replace(temporary, path)


def _read(line: str) -> dict | None:
    try:
        return json.loads(line)
    except ValueError:
        return None  # a line cut short by a power failure


def _is_in(record: dict, space_id: str, chat: str) -> bool:
    return record["space"] == space_id and record.get("chat", EARLIER) == chat


def _title(chat: str, records: list[dict]) -> str:
    """The first real question. A greeting names a chat only when there is nothing else."""
    if chat == EARLIER:
        return EARLIER_TITLE
    real = [record for record in records if record.get("modelVersion") != GREETING]
    return (real or records)[0]["question"][:LONGEST_TITLE]

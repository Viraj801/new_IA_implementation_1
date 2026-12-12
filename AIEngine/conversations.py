"""Questions and answers, kept only in files on the local drive.

Conversations/YYYY-MM/user_<id>.jsonl holds one line per question.
"""
import json
import threading
from datetime import datetime, timezone
from pathlib import Path

_lock = threading.Lock()


class ConversationStore:
    def __init__(self, root: Path):
        self.folder = Path(root) / "Conversations"

    def add(self, user_id: int, record: dict) -> None:
        now = datetime.now(timezone.utc)
        path = self.folder / now.strftime("%Y-%m") / f"user_{user_id}.jsonl"
        line = json.dumps({"timeUtc": now.isoformat(timespec="seconds"), **record},
                          ensure_ascii=False)
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as output:
                output.write(line + "\n")

    def history(self, user_id: int, space_id: str, limit: int = 50) -> list[dict]:
        """The newest messages of one user in one space, oldest first."""
        return self._newest(f"*/user_{user_id}.jsonl",
                            lambda record: record["space"] == space_id, limit)[::-1]

    def unanswered(self, space_id: str, limit: int = 100) -> list[dict]:
        """Questions the bot refused, newest first and without names."""
        found = self._newest("*/user_*.jsonl", lambda record: record["space"] == space_id
                             and not record["answered"], limit)
        return [{key: record.get(key) for key in ("timeUtc", "question", "reason")}
                for record in found]

    def _newest(self, pattern: str, wanted, limit: int) -> list[dict]:
        records = []
        for path in self.folder.glob(pattern):
            for line in path.read_text("utf-8").splitlines():
                try:
                    record = json.loads(line)
                except ValueError:
                    continue  # a line cut short by a power failure
                if wanted(record):
                    records.append(record)
        return sorted(records, key=lambda record: record["timeUtc"], reverse=True)[:limit]

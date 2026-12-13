"""Answers that people wrote for questions the files could not answer.

A suggestion is never used for answers. It waits in Conversations/suggestions.json until an
administrator approves it, and then it becomes normal knowledge through the Knowledge area.
"""
import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .errors import ReadError
from .retrieval.words import words
from .windows import replace

MOST_WAITING = 500
MOST_FROM_ONE = 30  # so one person cannot fill the list
MOST_HANDLED = 1000


class SuggestionStore:
    def __init__(self, root: Path):
        self.path = Path(root) / "Conversations" / "suggestions.json"
        self._lock = threading.Lock()

    def add(self, space: str, question: str, text: str, user_id: int) -> None:
        question, text = " ".join(question.split()), text.strip()
        if not words(question) or not words(text):
            raise ReadError("Write the question and its answer.")
        with self._lock:
            saved = self._read()
            waiting = saved["waiting"]
            if len(waiting) >= MOST_WAITING \
                    or sum(item["userId"] == user_id for item in waiting) >= MOST_FROM_ONE:
                raise ReadError("Many suggestions are waiting. Please try again after an "
                                "administrator has checked them.")
            waiting.append({"id": uuid.uuid4().hex[:12], "space": space, "timeUtc": _now(),
                            "question": question, "text": text, "userId": user_id})
            self._write(saved)

    def waiting(self, space: str) -> list[dict]:
        """Oldest first and without names."""
        return [{key: item[key] for key in ("id", "timeUtc", "question", "text")}
                for item in self._read()["waiting"] if item["space"] == space]

    def finish(self, space: str, questions: list[str], suggestion: str | None) -> None:
        """Remove a suggestion, and the questions that were taught or dismissed.

        Without questions, only the suggestion was rejected and its question stays open.
        """
        with self._lock:
            saved = self._read()
            mine = [item for item in saved["waiting"]
                    if item["space"] == space and item["id"] == suggestion]
            saved["waiting"] = [item for item in saved["waiting"] if item not in mine]
            handled = saved["handled"].setdefault(space, {})
            for question in [*questions, *(item["question"] for item in mine if questions)]:
                handled.pop(_key(question), None)  # so that the newest is always last
                handled[_key(question)] = _now()
            for old in list(handled)[:-MOST_HANDLED]:
                del handled[old]
            self._write(saved)

    def still_open(self, space: str, records: list[dict]) -> list[dict]:
        """Without questions that were handled after they were asked, and each one only once."""
        handled = self._read()["handled"].get(space, {})
        found: dict[str, dict] = {}
        for record in records:
            key = _key(record["question"])
            if record["timeUtc"] > handled.get(key, ""):
                found.setdefault(key, record)
        return list(found.values())

    def _read(self) -> dict:
        saved = json.loads(self.path.read_text("utf-8")) if self.path.exists() else {}
        return {"waiting": [], "handled": {}, **saved}

    def _write(self, saved: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f"{self.path.name}.{uuid.uuid4().hex}.tmp")
        temporary.write_text(json.dumps(saved, ensure_ascii=False, indent=1), "utf-8")
        replace(temporary, self.path)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _key(question: str) -> str:
    return " ".join(word.exact for word in words(question))

"""Answer: a question in, our model's answer and its sources out. Keeps the chats."""
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Literal, NotRequired, TypedDict

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..conversations import ConversationStore
from . import DONE, PROBLEMS, Done, Problem


class AskRequest(BaseModel):
    space: str
    question: str = Field(min_length=1, max_length=500)
    userId: int
    format: Literal["script", "voice"] = "script"


class Source(TypedDict):
    fileName: str
    page: NotRequired[int]
    sheet: NotRequired[str]
    slide: NotRequired[int]
    row: NotRequired[int]
    heading: NotRequired[str]


class VoiceResult(TypedDict):
    """Either a message to play, or why the answer could not be spoken."""
    messageId: NotRequired[str]
    seconds: NotRequired[float]
    problem: NotRequired[str]
    missing: NotRequired[list[str]]


class Answer(TypedDict):
    answered: bool
    text: str
    sources: list[Source]
    conflict: bool
    voice: NotRequired[VoiceResult]


class HistoryItem(Answer):
    timeUtc: str
    question: str


class Unanswered(TypedDict):
    timeUtc: str
    question: str
    reason: str | None


class NotReady(Problem):
    code: str


class Model(TypedDict):
    version: str
    active: bool
    previous: bool   # the one that "go back" returns to
    finished: bool   # false for an early version of a running training
    received: bool   # came from another PC


class ModelRequest(BaseModel):
    version: str = Field(max_length=60)


class Bot:
    """Loads the active model when first needed, and again when it changes."""
    def __init__(self, root: Path, search):
        self.root, self.search = root, search
        self._answerer = None
        self._lock = threading.Lock()

    def models(self):
        from ..neural_network.checkpoint import ModelStore
        return ModelStore(self.root)

    def answerer(self):
        from ..inference.answer import Answerer  # PyTorch takes seconds to load
        with self._lock:
            models = self.models()
            version = models.active()["version"]
            if self._answerer is None or self._answerer.checkpoint.version != version:
                self._answerer = Answerer(self.search, models.load(version))
            return self._answerer


def routes(conversations: ConversationStore, bot: Bot,
           speak: Callable[[int, str], VoiceResult]) -> APIRouter:
    """speak comes from the Voice area: the listener's number and a text to a voice message."""
    router = APIRouter(tags=["answer"], responses=PROBLEMS)

    @router.post("/ask", responses={503: {"model": NotReady}})
    def ask(request: AskRequest) -> Answer:
        answer = bot.answerer().ask(request.space, request.question)
        result = {"answered": answer.answered, "text": answer.text, "sources": answer.sources,
                  "conflict": answer.conflict}
        if request.format == "voice":
            result["voice"] = {"problem": "The files disagree, so compare them as text.",
                               "missing": []} if answer.conflict \
                else speak(request.userId, answer.text)
        conversations.add(request.userId, {
            "space": request.space, "question": request.question, **result,
            "reason": answer.reason, "modelVersion": answer.model_version})
        return result

    @router.get("/history")
    def history(space: str, userId: int) -> list[HistoryItem]:
        return conversations.history(userId, space)

    @router.get("/models")
    def models() -> list[Model]:
        store = bot.models()
        active = store.active() if store.active_path.exists() else {}
        return [{"version": version, "active": version == active.get("version"),
                 "previous": version == active.get("previous"),
                 "finished": not info.get("preview"), "received": "package" in info}
                for version, info in store.describe().items() if info.get("purpose") == "answers"]

    @router.post("/models/activate")
    def activate(request: ModelRequest) -> Done:
        bot.models().use_for_answers(request.version)
        return DONE

    @router.get("/knowledge/spaces/{space}/unanswered")
    def unanswered(space: str) -> list[Unanswered]:
        return conversations.unanswered(space)

    return router

"""Answer: a question in, our model's answer and its sources out. Keeps the chats."""
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Literal, NotRequired, TypedDict

from fastapi import APIRouter, Path as InPath, Query
from pydantic import BaseModel, Field

from ..conversations import CHAT_ID, GREETING, LONGEST_TITLE, ConversationStore
from ..errors import ModelError
from ..suggestions import SuggestionStore
from . import DONE, PROBLEMS, Actor, Done, Problem


class AskRequest(BaseModel):
    space: str
    question: str = Field(min_length=1, max_length=500)
    userId: int
    format: Literal["script", "voice"] = "script"
    asTyped: bool = False  # do not correct the question
    chat: str | None = Field(None, pattern=CHAT_ID)  # without it, a new chat starts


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
    understood: NotRequired[str]      # the corrected question
    suggestions: NotRequired[list[str]]  # after a refusal: questions the files can answer


class ChatAnswer(Answer):
    chat: str


class HistoryItem(Answer):
    timeUtc: str
    question: str


class Chat(TypedDict):
    chat: str
    title: str
    timeUtc: str  # of its newest question


class Rename(BaseModel):
    space: str
    userId: int
    title: str = Field(min_length=1, max_length=LONGEST_TITLE, pattern=r"\S")


class Unanswered(TypedDict):
    timeUtc: str
    question: str
    reason: str | None


class Expected(TypedDict):
    ready: bool  # false while more questions are being prepared
    questions: list[str]


class PreparedAnswer(TypedDict):
    question: str
    answered: bool
    text: str
    sources: list[Source]
    hidden: bool
    added: bool  # typed by an administrator


class PreparedAnswers(TypedDict):
    ready: bool
    items: list[PreparedAnswer]


class QuestionChange(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    action: Literal["hide", "show", "add", "remove"]


class Suggest(BaseModel):
    space: str
    question: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=2000)
    userId: int


class Suggestion(TypedDict):
    id: str
    timeUtc: str
    question: str
    text: str


class Teach(BaseModel):
    question: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=2000)
    asked: str | None = None       # the question as a person typed it
    suggestion: str | None = None  # the one this text came from


class Dismiss(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    suggestion: str | None = None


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
        self._answerer = self._expected = None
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

    def basic(self, space: str, question: str):
        """A greeting is answered without the model, so also before one is trained."""
        from ..inference.answer import Answer
        from ..inference.basics import basic_reply
        from ..inference.topics import is_taught
        text = basic_reply(question, [passage["title"] for passage in self.search.passages(space)
                                      if not is_taught(passage)])
        return Answer(True, text, model_version=GREETING) if text else None

    def first_questions(self, space: str) -> list[str]:
        """Something to press after a greeting."""
        try:
            return self.expected().shown(space)[1][:3]
        except ModelError:
            return []

    def expected(self):
        from ..inference.expected import ExpectedQuestions
        with self._lock:
            if self._expected is None:
                self._expected = ExpectedQuestions(self.root, self.answerer)
            return self._expected


ChatId = Annotated[str, InPath(pattern=CHAT_ID)]


def routes(conversations: ConversationStore, bot: Bot,
           speak: Callable[[int, str], VoiceResult], suggestions: SuggestionStore,
           teach: Callable[[str, str, str, str], object],
           forget: Callable[[int, str], None]) -> APIRouter:
    """speak comes from the Voice area: the listener's number and a text to a voice message.
    teach comes from the Knowledge area: space, question, answer and administrator.
    forget comes from the Voice area too: it removes one voice message of a listener."""
    router = APIRouter(tags=["answer"], responses=PROBLEMS)

    @router.post("/ask", responses={503: {"model": NotReady}})
    def ask(request: AskRequest) -> ChatAnswer:
        basic = bot.basic(request.space, request.question)
        answer = basic or bot.answerer().ask(request.space, request.question, request.asTyped)
        result = {"answered": answer.answered, "text": answer.text, "sources": answer.sources,
                  "conflict": answer.conflict}
        if answer.understood:
            result["understood"] = answer.understood
        if request.format == "voice":
            result["voice"] = {"problem": "The files disagree, so compare them as text.",
                               "missing": []} if answer.conflict \
                else speak(request.userId, answer.text)
        chat = conversations.add(request.userId, {
            "space": request.space, "question": request.question, **result,
            "reason": answer.reason, "modelVersion": answer.model_version},
            request.chat)
        result["chat"] = chat
        if basic:
            result["suggestions"] = bot.first_questions(request.space)
        elif not answer.answered:
            result["suggestions"] = bot.expected().related(
                request.space, answer.understood or request.question)
        return result

    @router.get("/expected", responses={503: {"model": NotReady}})
    def expected(space: str) -> Expected:
        ready, questions = bot.expected().shown(space)
        return {"ready": ready, "questions": questions}

    @router.get("/history")
    def history(space: str, userId: int,
                chat: Annotated[str, Query(pattern=CHAT_ID)]) -> list[HistoryItem]:
        return conversations.history(userId, space, chat)

    @router.get("/chats")
    def chats(space: str, userId: int) -> list[Chat]:
        return conversations.chats(userId, space)

    @router.put("/chats/{chat}")
    def rename(chat: ChatId, request: Rename) -> Done:
        conversations.rename(request.userId, request.space, chat, request.title)
        return DONE

    @router.delete("/chats/{chat}")
    def delete(chat: ChatId, space: str, userId: int) -> Done:
        for record in conversations.delete(userId, space, chat):
            if message := record.get("voice", {}).get("messageId"):
                forget(userId, message)
        return DONE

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
        return suggestions.still_open(space, conversations.unanswered(space))

    @router.post("/suggestions")
    def suggest(request: Suggest) -> Done:
        suggestions.add(request.space, request.question, request.text, request.userId)
        return DONE

    @router.get("/knowledge/spaces/{space}/suggestions")
    def waiting(space: str) -> list[Suggestion]:
        return suggestions.waiting(space)

    @router.post("/knowledge/spaces/{space}/teach")
    def teach_answer(space: str, request: Teach, x_actor: Actor) -> Done:
        teach(space, request.question, request.text, x_actor)
        suggestions.finish(space, [request.question, request.asked or request.question],
                           request.suggestion)
        return DONE

    @router.post("/knowledge/spaces/{space}/dismiss")
    def dismiss(space: str, request: Dismiss) -> Done:
        suggestions.finish(space, [] if request.suggestion else [request.question],
                           request.suggestion)
        return DONE

    @router.get("/knowledge/spaces/{space}/questions", responses={503: {"model": NotReady}})
    def prepared(space: str) -> PreparedAnswers:
        ready, items = bot.expected().look(space)
        hidden = bot.expected().hidden(space)
        return {"ready": ready, "items": [
            {"question": item.question, "answered": item.answer.answered, "text": item.answer.text,
             "sources": item.answer.sources, "hidden": item.question in hidden,
             "added": item.added} for item in items]}

    @router.post("/knowledge/spaces/{space}/questions")
    def change_question(space: str, request: QuestionChange) -> Done:
        bot.expected().change(space, request.question, request.action)
        return DONE

    return router

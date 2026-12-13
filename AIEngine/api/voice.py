"""Voice: recordings in, voice messages out.

VThink.API always sends the signed-in person's own number, so nobody reaches another voice.
"""
from collections.abc import Callable
from typing import Annotated, NotRequired, TypedDict

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from ..errors import VoiceError
from ..voice import VoiceStore, suggest
from ..voice.store import CONSENT
from . import DONE, PROBLEMS, Actor, Done

MAX_RECORDING_BYTES = 8 * 1024 * 1024


class ConsentRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    consent: str


class RecordedWord(TypedDict):
    show: str
    start: float
    end: float


class Recording(TypedDict):
    recordingId: str
    text: str
    seconds: float
    checked: bool
    words: list[RecordedWord]


class MyVoice(TypedDict):
    """Without a voice only exists and consent are sent: the terms to agree to."""
    exists: bool
    consent: str
    inUse: NotRequired[bool]
    name: NotRequired[str]
    minutes: NotRequired[float]
    wordCount: NotRequired[int]
    recordings: NotRequired[list[Recording]]


class Prompts(TypedDict):
    prompts: list[str]
    starters: list[str]
    total: int
    ready: int


class VoiceSummary(TypedDict):
    voiceId: int
    name: str
    inUse: bool
    minutes: float
    wordCount: int


def routes(voices: VoiceStore, passages: Callable[[str], list[dict]]) -> APIRouter:
    """passages comes from the Knowledge area: all texts a space can answer with."""
    router = APIRouter(tags=["voice"], responses=PROBLEMS)

    @router.get("/voice/messages/{message_id}", response_class=FileResponse)
    def message(message_id: str, userId: int):
        path = voices.message_path(userId, message_id)
        if path is None:
            return JSONResponse({"error": "This voice message is no longer stored."}, 404)
        return FileResponse(path, media_type="audio/wav")

    @router.get("/voice/{user}")
    def my_voice(user: int) -> MyVoice:
        return voices.profile(user)

    @router.post("/voice/{user}")
    def create_voice(user: int, request: ConsentRequest) -> Done:
        if request.consent != CONSENT:
            raise VoiceError("Read and accept the recording terms first.")
        voices.create(user, request.name)
        return DONE

    @router.delete("/voice/{user}")
    def delete_my_voice(user: int, x_actor: Actor) -> Done:
        voices.delete(user, x_actor)
        return DONE

    @router.get("/voice/{user}/prompts")
    def prompts(user: int, space: str | None = None) -> Prompts:
        return suggest(voices, user, passages(space) if space else [])

    @router.post("/voice/{user}/recordings")
    def add_recording(user: int, text: Annotated[str, Form(max_length=5000)],
                      file: Annotated[UploadFile, File()]) -> Recording:
        data = file.file.read(MAX_RECORDING_BYTES + 1)
        if len(data) > MAX_RECORDING_BYTES:
            raise VoiceError("The recording is too long.")
        return voices.add(user, text, data)

    @router.get("/voice/{user}/recordings/{key}", response_class=FileResponse)
    def recording(user: int, key: str):
        return FileResponse(voices.recording_path(user, key), media_type="audio/wav")

    @router.post("/voice/{user}/recordings/{key}/confirm")
    def confirm_recording(user: int, key: str) -> Done:
        voices.confirm(user, key)
        return DONE

    @router.delete("/voice/{user}/recordings/{key}")
    def delete_recording(user: int, key: str) -> Done:
        voices.delete_recording(user, key)
        return DONE

    # ---- For administrators only ----

    @router.get("/knowledge/voices")
    def list_voices() -> list[VoiceSummary]:
        return voices.voices()

    @router.post("/knowledge/voices/off")
    def voice_off(x_actor: Actor) -> Done:
        voices.use(None, x_actor)
        return DONE

    @router.post("/knowledge/voices/{user}/use")
    def use_voice(user: int, x_actor: Actor) -> Done:
        voices.use(user, x_actor)
        return DONE

    @router.delete("/knowledge/voices/{user}")
    def delete_voice(user: int, x_actor: Actor) -> Done:
        voices.delete(user, x_actor)
        return DONE

    return router

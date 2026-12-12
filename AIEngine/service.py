"""Local web service used only by QKeyAI.API. Run through scripts/start.ps1.

It listens on this PC only and every request needs the key made at start-up. Login and
permissions are checked by QKeyAI.API before a request arrives here.
"""
import hmac
import os
import re
import shutil
import sys
import tempfile
import threading
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from .backup import BackupStore
from .bundles import BundleError
from .config import data_root
from .conversations import ConversationStore
from .errors import BackupError, ModelError, VoiceError
from .ingestion import DraftStore, ReadError
from .ingestion.readers import MAX_FILE_BYTES, READERS
from .ledger import open_store
from .retrieval import SearchEngine
from .voice import VoiceStore, suggest
from .voice.store import CONSENT

MAX_FILES = 20
MAX_RECORDING_BYTES = 8 * 1024 * 1024
PORT = 8601


class AskRequest(BaseModel):
    space: str
    question: str = Field(min_length=1, max_length=500)
    userId: int
    format: Literal["script", "voice"] = "script"


class ConsentRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    consent: str


class TextsRequest(BaseModel):
    texts: list[str]


class SynonymsRequest(BaseModel):
    groups: list[list[str]]


class BackupSettings(BaseModel):
    folder: str = Field(min_length=1, max_length=250)
    keep: int = 14
    automatic: bool = True


class BackupRequest(BaseModel):
    login: dict


class Bot:
    """Loads the active model when first needed, and again when it changes."""
    def __init__(self, root: Path, engine: SearchEngine):
        self.root, self.engine = root, engine
        self._answerer = None
        self._lock = threading.Lock()

    def answerer(self):
        from .inference.answer import Answerer  # PyTorch takes seconds to load
        from .neural_network.checkpoint import ModelStore
        with self._lock:
            models = ModelStore(self.root)
            version = models.active()["version"]
            if self._answerer is None or self._answerer.checkpoint.version != version:
                self._answerer = Answerer(self.engine, models.load(version))
            return self._answerer


def create_app(root: Path, key: str) -> FastAPI:
    if len(key) < 32:
        raise ValueError("QKEYAI_ENGINE_KEY must have at least 32 characters.")
    store = open_store(root)
    drafts, engine = DraftStore(store), SearchEngine(store)
    conversations, bot = ConversationStore(store.root), Bot(store.root, engine)
    voices, backups = VoiceStore(store.root), BackupStore(store)

    def check_key(x_engine_key: Annotated[str, Header()] = "") -> None:
        if not hmac.compare_digest(x_engine_key.encode(), key.encode()):
            raise HTTPException(401, "Wrong engine key.")

    app = FastAPI(dependencies=[Depends(check_key)], docs_url=None, redoc_url=None,
                  openapi_url=None)
    Actor = Annotated[str, Header(alias="X-Actor")]

    @app.exception_handler(BundleError)
    @app.exception_handler(ReadError)
    @app.exception_handler(VoiceError)
    @app.exception_handler(BackupError)
    async def known_problem(_: Request, error: Exception):
        return JSONResponse({"error": str(error)}, 400)

    @app.exception_handler(ModelError)
    async def model_problem(_: Request, error: Exception):
        return JSONResponse({"error": str(error), "code": "model_not_ready"}, 503)

    # ---- Questions ----

    @app.get("/health")
    def health():
        active = store.root / "Models" / "qkey_base_model" / "active.json"
        return {"ok": True, "modelReady": active.exists()}

    @app.post("/ask")
    def ask(request: AskRequest):
        answer = bot.answerer().ask(request.space, request.question)
        result = {"answered": answer.answered, "text": answer.text, "sources": answer.sources,
                  "conflict": answer.conflict}
        if request.format == "voice":
            result["voice"] = {"problem": "The files disagree, so compare them as text.",
                               "missing": []} if answer.conflict \
                else voices.speak(request.userId, answer.text)
        conversations.add(request.userId, {
            "space": request.space, "question": request.question, **result,
            "reason": answer.reason, "modelVersion": answer.model_version})
        return result

    @app.get("/history")
    def history(space: str, userId: int):
        hidden = ("reason", "modelVersion", "space")
        return [{name: value for name, value in record.items() if name not in hidden}
                for record in conversations.history(userId, space)]

    # ---- Voice: QKeyAI.API always sends the signed-in person's own number ----

    @app.get("/voice/messages/{message_id}")
    def message(message_id: str, userId: int):
        path = voices.message_path(userId, message_id)
        if path is None:
            return JSONResponse({"error": "This voice message is no longer stored."}, 404)
        return FileResponse(path, media_type="audio/wav")

    @app.get("/voice/{user}")
    def my_voice(user: int):
        return voices.profile(user)

    @app.post("/voice/{user}")
    def create_voice(user: int, request: ConsentRequest):
        if request.consent != CONSENT:
            raise VoiceError("Read and accept the recording terms first.")
        voices.create(user, request.name)
        return {"ok": True}

    @app.delete("/voice/{user}")
    def delete_my_voice(user: int, x_actor: Actor):
        voices.delete(user, x_actor)
        return {"ok": True}

    @app.get("/voice/{user}/prompts")
    def prompts(user: int, space: str | None = None):
        return suggest(voices, user, engine.passages(space) if space else [])

    @app.post("/voice/{user}/recordings")
    def add_recording(user: int, text: Annotated[str, Form(max_length=5000)],
                      file: Annotated[UploadFile, File()]):
        data = file.file.read(MAX_RECORDING_BYTES + 1)
        if len(data) > MAX_RECORDING_BYTES:
            raise VoiceError("The recording is too long.")
        return voices.add(user, text, data)

    @app.get("/voice/{user}/recordings/{key}")
    def recording(user: int, key: str):
        return FileResponse(voices.recording_path(user, key), media_type="audio/wav")

    @app.post("/voice/{user}/recordings/{key}/confirm")
    def confirm_recording(user: int, key: str):
        voices.confirm(user, key)
        return {"ok": True}

    @app.delete("/voice/{user}/recordings/{key}")
    def delete_recording(user: int, key: str):
        voices.delete_recording(user, key)
        return {"ok": True}

    # ---- Knowledge: QKeyAI.API allows only administrators to reach these ----

    @app.get("/knowledge/bundles")
    def bundles():
        return store.list_bundles()

    @app.post("/knowledge/bundles/import")
    def import_bundle(x_actor: Actor, file: UploadFile = File()):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "upload.qkb"
            _save(file, path, store.limits.bundle_bytes)
            info = store.import_bundle(path, x_actor)
        return {"bundleId": info.bundle_id, "version": info.version}

    @app.get("/knowledge/bundles/{bundle_id}/export")
    def export(bundle_id: str, x_actor: Actor):
        folder = Path(tempfile.mkdtemp())
        try:
            path = store.export(bundle_id, folder, x_actor)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return FileResponse(path, filename=path.name, media_type="application/octet-stream",
                            background=BackgroundTask(shutil.rmtree, folder, True))

    @app.post("/knowledge/bundles/{bundle_id}/{action}")
    def change_bundle(bundle_id: str, action: str, x_actor: Actor):
        if action in ("activate", "deactivate"):
            store.set_active(bundle_id, action == "activate", x_actor)
        elif action == "rollback":
            store.rollback(bundle_id, x_actor)
        else:
            raise HTTPException(404)
        return {"ok": True}

    @app.delete("/knowledge/bundles/{bundle_id}")
    def delete_bundle(bundle_id: str, x_actor: Actor):
        store.delete(bundle_id, x_actor)
        return {"ok": True}

    @app.get("/knowledge/drafts")
    def list_drafts():
        return [{**{key: draft[key] for key in ("draftId", "spaceId", "title", "bundleId")},
                 "files": [document["fileName"] for document in draft["documents"]]}
                for draft in drafts.list_drafts()]

    @app.post("/knowledge/drafts")
    def create_draft(space: Annotated[str, Form()], title: Annotated[str, Form(max_length=200)],
                     files: Annotated[list[UploadFile], File()],
                     bundleId: Annotated[str | None, Form()] = None):
        if len(files) > MAX_FILES:
            raise ReadError(f"Upload at most {MAX_FILES} files at a time.")
        with tempfile.TemporaryDirectory() as folder:
            paths = []
            for number, file in enumerate(files):
                path = Path(folder) / str(number) / safe_name(file.filename or "")
                path.parent.mkdir()
                _save(file, path, MAX_FILE_BYTES)
                paths.append(path)
            return {"draftId": drafts.create(space, title.strip() or paths[0].stem, paths,
                                             bundleId or None)}

    @app.get("/knowledge/drafts/{draft_id}")
    def get_draft(draft_id: str):
        draft = drafts.get(draft_id)
        return {**{key: draft[key] for key in ("draftId", "spaceId", "title", "bundleId")},
                "documents": [{"fileName": document["fileName"],
                               "warnings": document["warnings"], "passages": passages}
                              for document, passages in zip(draft["documents"],
                                                            drafts.texts(draft_id))]}

    @app.put("/knowledge/drafts/{draft_id}/files/{number}")
    def save_draft(draft_id: str, number: int, request: TextsRequest):
        drafts.save_texts(draft_id, number, request.texts)
        return {"ok": True}

    @app.post("/knowledge/drafts/{draft_id}/approve")
    def approve(draft_id: str, x_actor: Actor):
        info = drafts.approve(draft_id, x_actor)
        return {"bundleId": info.bundle_id, "version": info.version}

    @app.delete("/knowledge/drafts/{draft_id}")
    def discard(draft_id: str):
        drafts.discard(draft_id)
        return {"ok": True}

    @app.get("/knowledge/history")
    def signed_history():
        problem = store.ledger.problem()
        return {"problem": problem, "key": store.ledger.me,
                "entries": [] if problem else store.ledger.entries()}

    @app.get("/knowledge/voices")
    def list_voices():
        return voices.voices()

    @app.post("/knowledge/voices/off")
    def voice_off(x_actor: Actor):
        voices.use(None, x_actor)
        return {"ok": True}

    @app.post("/knowledge/voices/{user}/use")
    def use_voice(user: int, x_actor: Actor):
        voices.use(user, x_actor)
        return {"ok": True}

    @app.delete("/knowledge/voices/{user}")
    def delete_voice(user: int, x_actor: Actor):
        voices.delete(user, x_actor)
        return {"ok": True}

    @app.get("/knowledge/spaces/{space}/unanswered")
    def unanswered(space: str):
        return conversations.unanswered(space)

    @app.get("/knowledge/spaces/{space}/synonyms")
    def get_synonyms(space: str):
        return {"groups": engine.synonyms(space)}

    @app.put("/knowledge/spaces/{space}/synonyms")
    def set_synonyms(space: str, request: SynonymsRequest):
        engine.set_synonyms(space, request.groups)
        return {"ok": True}

    # ---- Backups: QKeyAI.API allows only administrators, and adds the login accounts ----

    @app.get("/backup")
    def backup_status():
        return backups.status()

    @app.put("/backup/settings")
    def backup_settings(request: BackupSettings):
        backups.set_settings(request.folder, request.keep, request.automatic)
        return {"ok": True}

    @app.post("/backup/key")
    def backup_key():
        return {"recoveryKey": backups.create_key()}

    @app.post("/backup/run")
    def backup_run(request: BackupRequest):
        return backups.run(request.login)

    return app


def safe_name(name: str) -> str:
    """Keep a readable file name, but nothing that could change where it is saved."""
    name = re.split(r"[/\\]", name)[-1]
    name = re.sub(r'[<>:"|?*\x00-\x1f]', "_", name).strip(" .")
    stem, extension = os.path.splitext(name)
    if not stem or extension.lower() not in READERS and extension.lower() not in (
            ".doc", ".xls", ".ppt"):
        raise ReadError(f"This file type is not supported: {name or 'no name'}")
    if re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", stem):
        stem = "_" + stem
    return stem[:120] + extension


def _save(upload: UploadFile, path: Path, limit: int) -> None:
    size = 0
    with open(path, "wb") as output:
        while chunk := upload.file.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                raise ReadError(f"{upload.filename}: the file is too large.")
            output.write(chunk)


def _stop_with(parent: int) -> None:
    """End this program when the window that started it closes."""
    import ctypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = kernel.OpenProcess(0x00100000, False, parent)  # permission to wait only
    if handle:
        kernel.WaitForSingleObject(ctypes.c_void_p(handle), 0xFFFFFFFF)
        os._exit(0)


def main() -> None:
    import uvicorn
    parent = os.environ.get("QKEYAI_PARENT", "")
    if parent.isdigit() and sys.platform == "win32":
        threading.Thread(target=_stop_with, args=(int(parent),), daemon=True).start()
    key = os.environ.pop("QKEYAI_ENGINE_KEY", "")
    if not key:
        sys.exit("Start VThink.SI with scripts\\start.ps1.")
    uvicorn.run(create_app(data_root(), key), host="127.0.0.1",
                port=int(os.environ.get("QKEYAI_ENGINE_PORT", PORT)), log_level="warning")


if __name__ == "__main__":
    main()

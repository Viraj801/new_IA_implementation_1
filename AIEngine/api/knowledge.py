"""Knowledge: files in, approved and searchable knowledge out. For administrators only."""
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Annotated, Literal, NotRequired, TypedDict

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask

from ..bundles import KnowledgeStore
from ..errors import ReadError
from ..ingestion import DraftStore
from ..ingestion.readers import MAX_FILE_BYTES, READERS
from ..retrieval import SearchEngine
from . import DONE, PROBLEMS, Actor, Done, save_upload

MAX_FILES = 20


class DocumentSummary(TypedDict):
    documentId: str
    fileName: str
    sha256: str
    processingStatus: str


class Bundle(TypedDict):
    bundleId: str
    spaceId: str
    title: str
    version: int
    previousVersion: int | None
    active: bool
    documents: list[DocumentSummary]
    problem: str | None
    readOnly: bool  # shared by another PC, and only its publishers may change it


class BundleVersion(TypedDict):
    bundleId: str
    version: int


class DraftId(TypedDict):
    draftId: str


class DraftSummary(TypedDict):
    draftId: str
    spaceId: str
    title: str
    bundleId: str | None
    files: list[str]


class Passage(TypedDict):
    place: str
    text: str


class DraftDocument(TypedDict):
    fileName: str
    warnings: list[str]
    passages: list[Passage]


class Draft(TypedDict):
    draftId: str
    spaceId: str
    title: str
    bundleId: str | None
    documents: list[DraftDocument]


class HistoryEntry(TypedDict):
    """A change to a bundle has title, version and active. A change of member has name and role.
    A shared model has model and shared."""
    key: str
    number: int
    timeUtc: str
    action: str
    actor: str
    space: str
    title: NotRequired[str]
    version: NotRequired[int]
    active: NotRequired[bool]
    name: NotRequired[str]
    role: NotRequired[str]
    model: NotRequired[str]
    shared: NotRequired[bool]


class SignedHistory(TypedDict):
    problem: str | None
    key: str
    entries: list[HistoryEntry]


class TextsRequest(BaseModel):
    texts: list[str]


class Synonyms(BaseModel):
    groups: list[list[str]]


def routes(store: KnowledgeStore, drafts: DraftStore, engine: SearchEngine) -> APIRouter:
    router = APIRouter(prefix="/knowledge", tags=["knowledge"], responses=PROBLEMS)

    @router.get("/bundles")
    def bundles() -> list[Bundle]:
        return [{**bundle, "readOnly": store.ledger.role(bundle["spaceId"], store.ledger.me)
                 not in ("owner", "publisher")} for bundle in store.list_bundles()]

    @router.post("/bundles/import")
    def import_bundle(x_actor: Actor, file: UploadFile = File()) -> BundleVersion:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "upload.vkb"
            save_upload(file, path, store.limits.bundle_bytes)
            info = store.import_bundle(path, x_actor)
        return {"bundleId": info.bundle_id, "version": info.version}

    @router.get("/bundles/{bundle_id}/export", response_class=FileResponse)
    def export(bundle_id: str, x_actor: Actor):
        folder = Path(tempfile.mkdtemp())
        try:
            path = store.export(bundle_id, folder, x_actor)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return FileResponse(path, filename=path.name, media_type="application/octet-stream",
                            background=BackgroundTask(shutil.rmtree, folder, True))

    @router.post("/bundles/{bundle_id}/{action}")
    def change_bundle(bundle_id: str, action: Literal["activate", "deactivate", "rollback"],
                      x_actor: Actor) -> Done:
        if action == "rollback":
            store.rollback(bundle_id, x_actor)
        else:
            store.set_active(bundle_id, action == "activate", x_actor)
        return DONE

    @router.delete("/bundles/{bundle_id}")
    def delete_bundle(bundle_id: str, x_actor: Actor) -> Done:
        store.delete(bundle_id, x_actor)
        return DONE

    @router.get("/drafts")
    def list_drafts() -> list[DraftSummary]:
        return [{**_head(draft), "files": [document["fileName"]
                                           for document in draft["documents"]]}
                for draft in drafts.list_drafts()]

    @router.post("/drafts")
    def create_draft(space: Annotated[str, Form()], title: Annotated[str, Form(max_length=200)],
                     files: Annotated[list[UploadFile], File()],
                     bundleId: Annotated[str | None, Form()] = None) -> DraftId:
        if len(files) > MAX_FILES:
            raise ReadError(f"Upload at most {MAX_FILES} files at a time.")
        with tempfile.TemporaryDirectory() as folder:
            paths = []
            for number, file in enumerate(files):
                path = Path(folder) / str(number) / safe_name(file.filename or "")
                path.parent.mkdir()
                save_upload(file, path, MAX_FILE_BYTES)
                paths.append(path)
            return {"draftId": drafts.create(space, title.strip() or paths[0].stem, paths,
                                             bundleId or None)}

    @router.get("/drafts/{draft_id}")
    def get_draft(draft_id: str) -> Draft:
        draft = drafts.get(draft_id)
        return {**_head(draft), "documents": [
            {"fileName": document["fileName"], "warnings": document["warnings"],
             "passages": passages}
            for document, passages in zip(draft["documents"], drafts.texts(draft_id))]}

    @router.put("/drafts/{draft_id}/files/{number}")
    def save_draft(draft_id: str, number: int, request: TextsRequest) -> Done:
        drafts.save_texts(draft_id, number, request.texts)
        return DONE

    @router.post("/drafts/{draft_id}/approve")
    def approve(draft_id: str, x_actor: Actor) -> BundleVersion:
        info = drafts.approve(draft_id, x_actor)
        return {"bundleId": info.bundle_id, "version": info.version}

    @router.delete("/drafts/{draft_id}")
    def discard(draft_id: str) -> Done:
        drafts.discard(draft_id)
        return DONE

    @router.get("/history")
    def signed_history() -> SignedHistory:
        problem = store.ledger.problem()
        return {"problem": problem, "key": store.ledger.me,
                "entries": [] if problem else store.ledger.entries()}

    @router.get("/spaces/{space}/synonyms")
    def get_synonyms(space: str) -> Synonyms:
        return Synonyms(groups=engine.synonyms(space))

    @router.put("/spaces/{space}/synonyms")
    def set_synonyms(space: str, request: Synonyms) -> Done:
        engine.set_synonyms(space, request.groups)
        return DONE

    return router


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


def _head(draft: dict) -> dict:
    return {key: draft[key] for key in ("draftId", "spaceId", "title", "bundleId")}

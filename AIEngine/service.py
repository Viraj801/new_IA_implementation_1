"""Local web service used only by VThink.API. Run through scripts/start.ps1.

It listens on this PC only and every request needs the key made at start-up. Login and
permissions are checked by VThink.API before a request arrives here.

The requests themselves are in api/, one file for each area. This file only joins them.
"""
import hmac
import os
import sys
import threading
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from .api import answer, backup, knowledge, network, voice
from .backup import BackupStore
from .bundles import BundleError
from .config import data_root
from .conversations import ConversationStore
from .errors import BackupError, ModelError, ReadError, VoiceError
from .ingestion import DraftStore
from .ledger import open_store
from .network import Sharing
from .retrieval import SearchEngine
from .suggestions import SuggestionStore
from .voice import VoiceStore

PORT = 8601


def create_app(root: Path, key: str, sharing: Sharing | None = None) -> FastAPI:
    if len(key) < 32:
        raise ValueError("VTHINK_ENGINE_KEY must have at least 32 characters.")
    store = sharing.store if sharing else open_store(root)
    sharing = sharing or Sharing(store)
    engine, voices = SearchEngine(store), VoiceStore(store.root)

    def check_key(x_engine_key: Annotated[str, Header()] = "") -> None:
        if not hmac.compare_digest(x_engine_key.encode(), key.encode()):
            raise HTTPException(401, "Wrong engine key.")

    app = FastAPI(dependencies=[Depends(check_key)], docs_url=None, redoc_url=None,
                  openapi_url=None)

    @app.exception_handler(BundleError)
    @app.exception_handler(ReadError)
    @app.exception_handler(VoiceError)
    @app.exception_handler(BackupError)
    async def known_problem(_: Request, error: Exception):
        return JSONResponse({"error": str(error)}, 400)

    @app.exception_handler(ModelError)
    async def model_problem(_: Request, error: Exception):
        return JSONResponse({"error": str(error), "code": "model_not_ready"}, 503)

    @app.get("/health")
    def health():
        active = store.root / "Models" / "vthink_base_model" / "active.json"
        return {"ok": True, "modelReady": active.exists()}

    drafts = DraftStore(store)
    app.include_router(knowledge.routes(store, drafts, engine))
    app.include_router(voice.routes(voices, passages=engine.passages))
    app.include_router(answer.routes(ConversationStore(store.root), answer.Bot(store.root, engine),
                                     speak=voices.speak, forget=voices.forget,
                                     teach=drafts.teach,
                                     suggestions=SuggestionStore(store.root)))
    app.include_router(backup.routes(BackupStore(store)))
    app.include_router(network.routes(sharing))
    app.state.sharing = sharing
    return app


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
    parent = os.environ.get("VTHINK_PARENT", "")
    if parent.isdigit() and sys.platform == "win32":
        threading.Thread(target=_stop_with, args=(int(parent),), daemon=True).start()
    key = os.environ.pop("VTHINK_ENGINE_KEY", "")
    if not key:
        sys.exit("Start VThink.SI with scripts\\start.ps1.")
    app = create_app(data_root(), key)
    # Windows needs a few seconds to say which network this is. The website does not wait for it.
    threading.Thread(target=app.state.sharing.resume, daemon=True).start()
    uvicorn.run(app, host="127.0.0.1",
                port=int(os.environ.get("VTHINK_ENGINE_PORT", PORT)), log_level="warning")


if __name__ == "__main__":
    main()

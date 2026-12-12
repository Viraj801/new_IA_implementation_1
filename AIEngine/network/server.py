"""What other PCs on the Wi-Fi may ask this one. Nothing else of VThink.SI is reachable.

/v1/hello /v1/proof /v1/ask     invitations, protected by the invitation code
/v1/heads /v1/lines /v1/bundle /v1/model
                                only for members of the space, who sign each request
"""
import asyncio
import ipaddress
import json
from collections import Counter

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Route
from uvicorn.protocols.http.h11_impl import H11Protocol

from ..bundles import BundleError, KnowledgeStore
from .invitations import Invitations
from .secure import caller

LARGEST_REQUEST = 64 * 1024
LINES_AT_ONCE = 500
SILENT_SECONDS = 15  # a connection without a request is closed after this
MOST_OF_ONE_PC = 10  # connections at one time
NOT_A_MEMBER = "This PC is not, or no longer, a member of this space."


def create_app(store: KnowledgeStore, invitations: Invitations, model_file,
               on_member=None) -> Starlette:
    """model_file(fingerprint) gives the file of a shared model, or None.
    on_member(key, host, port) is called for each request that a member has signed. The port
    says where that PC can be asked, so members also find each other on networks that do not
    pass on announcements."""
    ledger = store.ledger

    def heads(space: str, _: dict):
        return {"heads": ledger.heads(space)}

    def lines(space: str, message: dict):
        key, first = message.get("key"), message.get("first")
        if not isinstance(key, str) or type(first) is not int or first < 1:
            raise BundleError("The request is not valid.")
        found = ledger.lines(space).get(key, [])
        return {"lines": found[first - 1:first - 1 + LINES_AT_ONCE]}

    def bundle(space: str, message: dict):
        path = store.shared_file(space, str(message.get("sha256")))
        if path is None:
            raise BundleError("This PC does not have this file.")
        return FileResponse(path, media_type="application/octet-stream")

    def model(space: str, message: dict):
        sha256 = str(message.get("sha256"))
        path = model_file(sha256) if sha256 in ledger.models(space) else None
        if path is None:
            raise BundleError("This PC does not have this model.")
        return FileResponse(path, media_type="application/octet-stream")

    def for_members(answer):
        async def handle(request: Request):
            message, body = await _read(request)
            space = message.get("space")

            def work():
                key = caller(ledger, request.headers, request.url.path, body)
                if key is None or not isinstance(space, str) or ledger.role(space, key) is None:
                    return JSONResponse({"error": NOT_A_MEMBER}, 403)
                if on_member:
                    port = request.headers.get("X-VThink-Port", "")
                    on_member(key, request.client.host,
                              int(port) if port.isascii() and port.isdigit() and len(port) < 6 else None)
                found = answer(space, message)
                return found if isinstance(found, FileResponse) else JSONResponse(found)
            return await run_in_threadpool(work)
        return handle

    def for_invited(answer):
        async def handle(request: Request):
            message, _ = await _read(request)
            return JSONResponse(await run_in_threadpool(answer, message) or {"ok": True})
        return handle

    async def known_problem(_: Request, error: Exception):
        return JSONResponse({"error": str(error)}, 400)

    app = Starlette(exception_handlers={BundleError: known_problem}, routes=[
        Route("/v1/hello", for_invited(invitations.hello), methods=["POST"]),
        Route("/v1/proof", for_invited(invitations.proof), methods=["POST"]),
        Route("/v1/ask", for_invited(invitations.ask), methods=["POST"]),
        Route("/v1/heads", for_members(heads), methods=["POST"]),
        Route("/v1/lines", for_members(lines), methods=["POST"]),
        Route("/v1/bundle", for_members(bundle), methods=["POST"]),
        Route("/v1/model", for_members(model), methods=["POST"])])
    app.add_middleware(_OnlyNear)
    return app


async def _read(request: Request) -> tuple[dict, bytes]:
    body = b""
    try:
        async with asyncio.timeout(SILENT_SECONDS):
            async for chunk in request.stream():
                body += chunk
                if len(body) > LARGEST_REQUEST:
                    raise BundleError("The request is too large.")
    except TimeoutError as error:
        raise BundleError("The request took too long.") from error
    try:
        message = json.loads(body)
        if isinstance(message, dict):
            return message, body
    except (ValueError, RecursionError):
        pass
    raise BundleError("The request is not valid.")


def fair_protocol() -> type[H11Protocol]:
    """Strangers on the Wi-Fi can open connections. They must not use up those for members."""
    open_now = Counter()

    class Fair(H11Protocol):
        def connection_made(self, transport):
            super().connection_made(transport)
            self._host, self._before = self.client and self.client[0], None
            open_now[self._host] += 1
            if open_now[self._host] > MOST_OF_ONE_PC:
                transport.abort()
            self._timer = self.loop.call_later(SILENT_SECONDS, self._look)

        def connection_lost(self, error):
            self._timer.cancel()
            open_now[self._host] -= 1
            if not open_now[self._host]:
                del open_now[self._host]
            super().connection_lost(error)

        def _look(self):
            """Close it when nothing is being answered, and nothing was since the last look."""
            if self.cycle is self._before and (self.cycle is None or self.cycle.response_complete):
                return self.transport.abort()
            self._before = self.cycle
            self._timer = self.loop.call_later(SILENT_SECONDS, self._look)
    return Fair


class _OnlyNear:
    """Requests from the internet are refused, even if a router passes them on."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and not is_near(scope["client"][0]):
            return await JSONResponse({"error": "Not allowed."}, 403)(scope, receive, send)
        await self.app(scope, receive, send)


def is_near(address: str) -> bool:
    """An address inside a home or office network."""
    try:
        return ipaddress.ip_address(address).is_private
    except ValueError:
        return False

"""The web requests of each area. One file is one future service, see Documentation/SERVICES.md.

Areas do not import each other. service.py gives each one the few functions it may use from
another area. contracts/ holds the agreed requests and answers, and a test compares them.
"""
from typing import Annotated, TypedDict

from fastapi import Header, UploadFile

from ..errors import ReadError

Actor = Annotated[str, Header(alias="X-Actor")]


class Done(TypedDict):
    ok: bool


class Problem(TypedDict):
    """Every problem has a message that can be shown to people."""
    error: str


DONE: Done = {"ok": True}
PROBLEMS = {400: {"model": Problem}}


def save_upload(upload: UploadFile, path, limit: int) -> None:
    size = 0
    with open(path, "wb") as output:
        while chunk := upload.file.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                raise ReadError(f"{upload.filename}: the file is too large.")
            output.write(chunk)

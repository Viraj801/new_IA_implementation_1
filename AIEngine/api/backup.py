"""Backup: encrypted copies on another disk. For administrators only.

VThink.API adds the login accounts, because only it can read the login database.
"""
from typing import NotRequired, TypedDict

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..backup import BackupStore
from . import DONE, PROBLEMS, Done


class SettingsRequest(BaseModel):
    folder: str = Field(min_length=1, max_length=250)
    keep: int = 14
    automatic: bool = True


class BackupRequest(BaseModel):
    login: dict


class Settings(TypedDict):
    folder: str | None
    keep: int
    automatic: bool


class LastBackup(TypedDict):
    ok: bool
    timeUtc: str
    name: NotRequired[str]
    files: NotRequired[int]
    error: NotRequired[str]


class BackupFile(TypedDict):
    name: str
    bytes: int
    timeUtc: str


class Status(TypedDict):
    settings: Settings
    keyReady: bool
    running: bool
    suggestion: str | None
    sameDisk: bool
    last: LastBackup | None
    due: bool
    backups: list[BackupFile]


class RecoveryKey(TypedDict):
    recoveryKey: str


def routes(backups: BackupStore) -> APIRouter:
    router = APIRouter(prefix="/backup", tags=["backup"], responses=PROBLEMS)

    @router.get("")
    def status() -> Status:
        return backups.status()

    @router.put("/settings")
    def settings(request: SettingsRequest) -> Done:
        backups.set_settings(request.folder, request.keep, request.automatic)
        return DONE

    @router.post("/key")
    def key() -> RecoveryKey:
        return {"recoveryKey": backups.create_key()}

    @router.post("/run")
    def run(request: BackupRequest) -> LastBackup:
        return backups.run(request.login)

    return router

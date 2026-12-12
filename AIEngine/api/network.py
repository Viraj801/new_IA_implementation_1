"""Network: share spaces with invited PCs on the same Wi-Fi. For administrators only.

These are the requests of this PC's own web pages. What other PCs may ask is in
network/server.py, on a separate encrypted port.
"""
from typing import Literal, TypedDict

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..network import Sharing
from . import DONE, PROBLEMS, Actor, Done


class Member(TypedDict):
    key: str
    name: str
    role: str
    me: bool
    online: bool


class SharedModel(TypedDict):
    model: str
    sha256: str
    here: bool
    problem: str | None


class Space(TypedDict):
    """role is null when the owner removed this PC."""
    space: str
    role: str | None
    members: list[Member]
    models: list[SharedModel]
    lastTime: str | None
    problem: str | None


class Waiting(TypedDict):
    id: str
    space: str
    name: str
    role: str
    number: str


class JoiningState(TypedDict):
    space: str
    role: str
    number: str
    agreed: bool
    done: bool
    problem: str | None


class Status(TypedDict):
    on: bool
    problem: str | None
    key: str
    addresses: list[str]
    spaces: list[Space]
    waiting: list[Waiting]
    joining: JoiningState | None


class Invitation(TypedDict):
    id: str
    code: str
    minutes: int


class Switch(BaseModel):
    on: bool


class InviteRequest(BaseModel):
    space: str
    name: str = Field(min_length=1, max_length=100)
    role: Literal["publisher", "reader"]


class JoinRequest(BaseModel):
    code: str = Field(max_length=100)
    address: str = Field(default="", max_length=100)


class RoleRequest(BaseModel):
    role: Literal["publisher", "reader", "removed"]


class ModelRequest(BaseModel):
    version: str = Field(max_length=60)


def routes(sharing: Sharing) -> APIRouter:
    router = APIRouter(prefix="/network", tags=["network"], responses=PROBLEMS)

    @router.get("")
    def status() -> Status:
        return sharing.status()

    @router.put("/sharing")
    def switch(request: Switch) -> Done:
        sharing.turn_on() if request.on else sharing.turn_off()
        return DONE

    @router.post("/invitations")
    def invite(request: InviteRequest, x_actor: Actor) -> Invitation:
        return sharing.invite(request.space, request.name, request.role, x_actor)

    @router.post("/invitations/{invitation_id}/accept")
    def accept(invitation_id: str) -> Done:
        sharing.invitations.accept(invitation_id)
        return DONE

    @router.delete("/invitations/{invitation_id}")
    def cancel(invitation_id: str) -> Done:
        sharing.invitations.cancel(invitation_id)
        return DONE

    @router.put("/spaces/{space}/members/{key}")
    def change_member(space: str, key: str, request: RoleRequest, x_actor: Actor) -> Done:
        sharing.change_member(space, key, request.role, x_actor)
        return DONE

    @router.post("/spaces/{space}/models")
    def share_model(space: str, request: ModelRequest, x_actor: Actor) -> Done:
        sharing.share_model(space, request.version, x_actor)
        return DONE

    @router.delete("/spaces/{space}/models/{sha256}")
    def stop_model(space: str, sha256: str, x_actor: Actor) -> Done:
        sharing.stop_model(space, sha256, x_actor)
        return DONE

    @router.delete("/spaces/{space}")
    def leave(space: str) -> Done:
        sharing.leave(space)
        return DONE

    @router.post("/join")
    def join(request: JoinRequest) -> Done:
        sharing.join(request.code, request.address)
        return DONE

    @router.post("/join/agree")
    def agree() -> Done:
        sharing.agree()
        return DONE

    @router.delete("/join")
    def cancel_join() -> Done:
        sharing.cancel_join()
        return DONE

    @router.post("/sync")
    def sync_now() -> Done:
        sharing.sync_soon()
        return DONE

    return router

"""Enterprise instance with a local directory: invite links and approval to join.

Requires ``org.members``. On a Lynxce-hosted instance Lynxce admits members, so these routes
answer 404 there (``docs/octop-bot-enterprise.md`` §5.4).
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from octop.api.deps import get_server, require_permission
from octop.infra.db.repos.invites import invite_status_payload
from octop.infra.desktop import bot_enterprise_enabled
from octop.infra.enterprise import joining
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import User
from octop.infra.users.invites import DEFAULT_EXPIRES_DAYS, MAX_EXPIRES_DAYS, MIN_EXPIRES_DAYS

router = APIRouter()


def _local_enterprise_only() -> None:
    if not bot_enterprise_enabled():
        raise OctopError.localized(ErrorCode.NOT_FOUND)
    joining.require_local_directory()


class JoinLink(BaseModel):
    id: int
    code: str
    url: str = Field(description="The page a new member opens: <origin>/join?code=…")
    note: str | None = None
    created_at: int
    expires_at: int
    status: str = Field(description="active, expired or disabled.")
    use_count: int
    max_uses: int | None = None
    require_approval: bool
    department_id: str | None = None
    role: str | None = None
    role_name: str | None = None


class JoinLinkCreate(BaseModel):
    require_approval: bool = Field(True, description="New accounts wait for an approval.")
    department_id: str | None = Field(None, description="Department new members join.")
    role: str | None = Field(None, description="Role template id; the plain member role if none.")
    expires_in_days: int = Field(DEFAULT_EXPIRES_DAYS, ge=MIN_EXPIRES_DAYS, le=MAX_EXPIRES_DAYS)
    max_uses: int = Field(50, ge=1, le=10_000)
    note: str | None = Field(None, max_length=200)


class JoinRequest(BaseModel):
    user_id: int
    username: str
    display_name: str | None = None
    email: str | None = None
    department_id: str | None = None
    role: str
    role_name: str | None = None
    created_at: int = Field(description="When they redeemed the link (Unix seconds).")


def _base(request: Request) -> str:
    return str(request.base_url).rstrip("/")


def _link(payload: dict[str, Any], base: str) -> JoinLink:
    return JoinLink(**payload, url=base + joining.join_path(str(payload["code"])))


def _request(row: Any) -> JoinRequest:
    return JoinRequest(
        user_id=row.id,
        username=row.username,
        display_name=row.display_name,
        email=row.email,
        department_id=row.department_id,
        role=str(row.role),
        role_name=row.role_name,
        created_at=int(row.created_at or 0),
    )


@router.get(
    "/invites",
    summary="List the company's invite links",
    response_model=list[JoinLink],
    dependencies=[Depends(_local_enterprise_only)],
)
async def list_links(
    request: Request,
    _: Any = Depends(require_permission("org.members")),
    server: Any = Depends(get_server),
) -> list[JoinLink]:
    rows = await asyncio.to_thread(server.services.invite_repo.list_all)
    base = _base(request)
    return [_link(invite_status_payload(row), base) for row in rows]


@router.post(
    "/invites",
    status_code=201,
    summary="Create an invite link",
    response_model=JoinLink,
    dependencies=[Depends(_local_enterprise_only)],
    description="With require_approval, accounts created from the link wait for an "
    "administrator. The role must be one the creator may grant.",
)
async def create_link(
    body: JoinLinkCreate,
    request: Request,
    actor: User = Depends(require_permission("org.members")),
    server: Any = Depends(get_server),
) -> JoinLink:
    row = await asyncio.to_thread(
        joining.create_link,
        server.services,
        actor,
        require_approval=body.require_approval,
        department_id=body.department_id,
        role=body.role,
        expires_in_days=body.expires_in_days,
        max_uses=body.max_uses,
        note=body.note,
    )
    return _link(invite_status_payload(row), _base(request))


@router.post(
    "/invites/{invite_id}/disable",
    summary="Stop an invite link",
    response_model=JoinLink,
    dependencies=[Depends(_local_enterprise_only)],
)
async def disable_link(
    invite_id: int,
    request: Request,
    actor: User = Depends(require_permission("org.members")),
    server: Any = Depends(get_server),
) -> JoinLink:
    from octop.infra.users.invites import InviteService  # noqa: PLC0415

    payload = await asyncio.to_thread(
        InviteService(server.services).set_enabled, invite_id, enabled=False, actor=actor
    )
    return _link(payload, _base(request))


@router.get(
    "/join-requests",
    summary="List accounts waiting to join",
    response_model=list[JoinRequest],
    dependencies=[Depends(_local_enterprise_only)],
)
async def list_requests(
    _: Any = Depends(require_permission("org.members")),
    server: Any = Depends(get_server),
) -> list[JoinRequest]:
    rows = await asyncio.to_thread(joining.pending, server.services)
    return [_request(row) for row in rows]


@router.post(
    "/join-requests/{user_id}/approve",
    summary="Approve an account",
    response_model=JoinRequest,
    dependencies=[Depends(_local_enterprise_only)],
    description="Enables the account (seat limits apply) and creates its first Bot.",
)
async def approve_request(
    user_id: int,
    actor: User = Depends(require_permission("org.members")),
    server: Any = Depends(get_server),
) -> JoinRequest:
    return _request(await joining.approve(server, actor, user_id))


@router.post(
    "/join-requests/{user_id}/reject",
    status_code=204,
    summary="Reject an account",
    dependencies=[Depends(_local_enterprise_only)],
    description="Deletes the waiting account, so its name can be used again.",
)
async def reject_request(
    user_id: int,
    actor: User = Depends(require_permission("org.members")),
    server: Any = Depends(get_server),
) -> None:
    await joining.reject(server, actor, user_id)

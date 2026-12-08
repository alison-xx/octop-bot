"""Enterprise instance: who I am in the company, and its departments and members.

Only on an enterprise instance (``OCTOP_BOT_ENTERPRISE=1``); 404 elsewhere. The directory is
Lynxce's: departments and members are read-only here and are edited in Lynxce's enterprise
space (``docs/octop-bot-enterprise.md`` §9).
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from octop.api.deps import current_user, get_server, require_permission
from octop.infra.desktop import bot_enterprise_enabled
from octop.infra.enterprise import directory
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import User
from octop.infra.users.permissions import ORG_PERMISSION_KEYS, user_has_permission

router = APIRouter()


def _enterprise_only() -> None:
    if not bot_enterprise_enabled():
        raise OctopError.localized(ErrorCode.NOT_FOUND)


class Department(BaseModel):
    department_id: str
    name: str
    parent_id: str | None = Field(None, description="Parent department; null for a root.")
    member_count: int = Field(description="Active members whose main department this is.")


class MyEnterprise(BaseModel):
    organization_name: str | None = None
    department: Department | None = Field(None, description="My main department.")
    role: str = Field(description="My role template id, e.g. org_owner, org_admin or user.")
    role_name: str | None = None
    employment_status: str = Field(description="active, suspended or left.")
    manages: bool = Field(description="I hold at least one org.* permission.")


class Member(BaseModel):
    id: int
    username: str
    display_name: str | None = None
    role: str
    role_name: str | None = None
    department_id: str | None = None
    employment_status: str
    disabled: bool


class SyncResult(BaseModel):
    organization_name: str | None = None
    departments: int
    members: int = Field(description="Members listed by Lynxce, signed in here or not.")


def _department(row: Any, counts: dict[str, int]) -> Department:
    return Department(
        department_id=row.department_id,
        name=row.name,
        parent_id=row.parent_id,
        member_count=counts.get(row.department_id, 0),
    )


@router.get(
    "/me",
    summary="My place in the company",
    response_model=MyEnterprise,
    dependencies=[Depends(_enterprise_only)],
    description="The signed-in member's company, main department, role and whether they "
    "manage anything. Clients use it to show the enterprise badge and the management section.",
)
async def my_enterprise(
    user: User = Depends(current_user), server: Any = Depends(get_server)
) -> MyEnterprise:
    services = server.services
    row = await asyncio.to_thread(services.user_repo.get, user.id)
    if row is None:
        raise OctopError.localized(ErrorCode.NOT_FOUND)
    department = services.org_department_repo.get(row.department_id) if row.department_id else None
    counts = directory.department_member_counts(services) if department is not None else {}
    return MyEnterprise(
        organization_name=directory.organization_name(services),
        department=_department(department, counts) if department is not None else None,
        role=str(row.role),
        role_name=row.role_name,
        employment_status=row.employment_status,
        manages=any(user_has_permission(user, key) for key in ORG_PERMISSION_KEYS),
    )


@router.get(
    "/departments",
    summary="List the company's departments",
    response_model=list[Department],
    dependencies=[Depends(_enterprise_only)],
    description="The department tree as Lynxce last reported it, parents before children. "
    "Requires org.members.",
)
async def list_departments(
    _: Any = Depends(require_permission("org.members")), server: Any = Depends(get_server)
) -> list[Department]:
    services = server.services
    counts = await asyncio.to_thread(directory.department_member_counts, services)
    rows = await asyncio.to_thread(services.org_department_repo.list_all)
    return [_department(row, counts) for row in rows]


@router.get(
    "/members",
    summary="List the company's member accounts",
    response_model=list[Member],
    dependencies=[Depends(_enterprise_only)],
    description="Members who have signed in to this instance, with role, main department and "
    "employment status. The operator's administrator accounts are not listed. "
    "Requires org.members.",
)
async def list_members(
    _: Any = Depends(require_permission("org.members")), server: Any = Depends(get_server)
) -> list[Member]:
    rows = await asyncio.to_thread(directory.members, server.services)
    return [
        Member(
            id=row.id,
            username=row.username,
            display_name=row.display_name,
            role=str(row.role),
            role_name=row.role_name,
            department_id=row.department_id,
            employment_status=row.employment_status,
            disabled=bool(row.disabled),
        )
        for row in rows
    ]


@router.post(
    "/directory/sync",
    summary="Refresh departments and members from Lynxce",
    response_model=SyncResult,
    dependencies=[Depends(_enterprise_only)],
    description="Reads the company directory through the caller's own Lynxce session and "
    "applies it: departments, roles, main departments, and members who left are disabled and "
    "signed out. Requires org.members and a Lynxce sign-in.",
)
async def sync_directory(
    response: Response,
    user: User = Depends(require_permission("org.members")),
    server: Any = Depends(get_server),
) -> SyncResult:
    response.headers["Cache-Control"] = "no-store"
    result = await directory.sync_now(server.services, server.user_manager, user.id)
    return SyncResult(
        organization_name=result.organization_name,
        departments=len(result.departments),
        members=len(result.members),
    )

"""Invite links and approval to join, on an instance whose directory is local
(``docs/octop-bot-enterprise.md`` §5.4).

A private deployment without a Lynxce directory creates its members itself: an administrator
shares a ``/join?code=…`` link; a link that needs approval creates the account disabled with
``employment_status = 'pending'``, and an administrator approves (enables) or rejects (deletes)
it. On a Lynxce-hosted instance Lynxce admits members (L5), so this flow is refused there.
"""

from __future__ import annotations

import asyncio
from typing import Any

from octop.infra.db.repos.invites import PENDING, InviteRow
from octop.infra.db.repos.users import UserRow
from octop.infra.db.services import SharedServices
from octop.infra.desktop import bot_enterprise_org_id
from octop.infra.enterprise.roles import may_manage_account
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import Role, User
from octop.infra.users.invites import InviteService
from octop.infra.users.permissions import assert_can_assign_permissions


def join_path(code: str) -> str:
    return f"/join?code={code}"


def require_local_directory() -> None:
    """Refuse on a Lynxce-hosted instance, where Lynxce admits members."""
    if bot_enterprise_org_id():
        raise OctopError.localized(ErrorCode.NOT_FOUND)


def _check_role(services: SharedServices, actor: User, role_id: str | None) -> tuple[str, str]:
    """The invite's role template (id, name); ``user`` when none is named."""
    from octop.infra.db.repos.user_roles import UserRoleRepo  # noqa: PLC0415

    role = UserRoleRepo(services.db).get(role_id or Role.USER)
    if role is None:
        raise OctopError.localized(ErrorCode.NOT_FOUND)
    if role.is_admin and not actor.is_admin:
        raise OctopError.localized(ErrorCode.FORBIDDEN)
    if not may_manage_account(str(actor.role), role.user_role_id):
        raise OctopError.localized(ErrorCode.FORBIDDEN)
    if not role.is_admin:
        assert_can_assign_permissions(actor, list(role.permissions))
    return role.user_role_id, role.user_role_name


def create_link(
    services: SharedServices,
    actor: User,
    *,
    require_approval: bool,
    department_id: str | None,
    role: str | None,
    expires_in_days: int,
    max_uses: int,
    note: str | None,
) -> InviteRow:
    require_local_directory()
    if department_id and services.org_department_repo.get(department_id) is None:
        raise OctopError.localized(ErrorCode.NOT_FOUND)
    role_id, role_name = _check_role(services, actor, role)
    return InviteService(services).create(
        created_by=actor.id,
        actor_username=actor.username,
        note=note,
        expires_in_days=expires_in_days,
        max_uses=max_uses,
        role=role_id,
        role_name=role_name,
        require_approval=require_approval,
        department_id=department_id or None,
    )


def pending(services: SharedServices) -> list[UserRow]:
    """Accounts waiting for approval, oldest first."""
    rows = [
        row
        for row in services.user_repo.list(include_disabled=True)
        if row.employment_status == PENDING
    ]
    return sorted(rows, key=lambda row: (row.created_at, row.id))


def _waiting(services: SharedServices, actor: User, user_id: int) -> UserRow:
    row = services.user_repo.get(user_id)
    if row is None or row.employment_status != PENDING:
        raise OctopError.localized(ErrorCode.NOT_FOUND)
    if not may_manage_account(str(actor.role), str(row.role)):
        raise OctopError.localized(ErrorCode.FORBIDDEN)
    if not actor.is_admin:
        assert_can_assign_permissions(actor, list(row.permissions or []))
    return row


async def approve(server: Any, actor: User, user_id: int) -> UserRow:
    """Let a waiting account in: enable it (seat limits apply there), then mark it active."""
    services: SharedServices = server.services
    require_local_directory()
    row = await asyncio.to_thread(_waiting, services, actor, user_id)
    await server.user_manager.enable(row.username)
    await asyncio.to_thread(
        services.user_repo.set_directory_fields,
        row.id,
        department_id=row.department_id,
        employment_status="active",
    )
    await asyncio.to_thread(
        services.audit_repo.write,
        actor=actor.username,
        action="user.join_approve",
        target=row.username,
    )
    from octop.infra.agents.experts.default_agent import (  # noqa: PLC0415
        try_bootstrap_default_agent,
    )

    await try_bootstrap_default_agent(server, user_id=row.id, locale=row.locale)
    after = await asyncio.to_thread(services.user_repo.get, row.id)
    assert after is not None
    return after


async def reject(server: Any, actor: User, user_id: int) -> None:
    """Turn a waiting account away: it is deleted, so the name can be used again."""
    services: SharedServices = server.services
    require_local_directory()
    row = await asyncio.to_thread(_waiting, services, actor, user_id)
    await server.user_manager.remove(row.username)
    await asyncio.to_thread(
        services.audit_repo.write,
        actor=actor.username,
        action="user.join_reject",
        target=row.username,
    )

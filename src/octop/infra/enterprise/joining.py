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

from octop.infra.db.repos.invites import PENDING, InviteRow, invite_status_payload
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


def _may_grant(actor: User, role: Any) -> bool:
    """Whether *actor* may hand out *role* (a role template row)."""
    if role.is_admin and not actor.is_admin:
        return False
    if not may_manage_account(str(actor.role), role.user_role_id):
        return False
    if not role.is_admin:
        try:
            assert_can_assign_permissions(actor, list(role.permissions))
        except OctopError:
            return False
    return True


def _check_role(services: SharedServices, actor: User, role_id: str | None) -> tuple[str, str]:
    """The invite's role template (id, name); ``user`` when none is named."""
    from octop.infra.db.repos.user_roles import UserRoleRepo  # noqa: PLC0415

    role = UserRoleRepo(services.db).get(role_id or Role.USER)
    if role is None:
        raise OctopError.localized(ErrorCode.NOT_FOUND)
    if not _may_grant(actor, role):
        raise OctopError.localized(ErrorCode.FORBIDDEN)
    return role.user_role_id, role.user_role_name


def _visible(services: SharedServices, actor: User, invite: InviteRow) -> bool:
    """A link is shown only to someone who may grant its role: its code signs people up.

    Links with a role template that no longer resolves are hidden (they cannot be redeemed)."""
    if actor.is_admin:
        return True
    from octop.infra.db.repos.user_roles import UserRoleRepo  # noqa: PLC0415

    repo = UserRoleRepo(services.db)
    if invite.role:
        role = repo.get(invite.role)
    elif invite.role_name:
        role = repo.get_by_name(invite.role_name)
    else:
        role = repo.get(Role.USER)
    return role is not None and _may_grant(actor, role)


def link_payload(invite: InviteRow) -> dict[str, Any]:
    return dict(invite_status_payload(invite))


def list_links(services: SharedServices, actor: User) -> list[dict[str, Any]]:
    """The invite links *actor* may see: those whose role they may grant."""
    require_local_directory()
    return [
        link_payload(row)
        for row in services.invite_repo.list_all()
        if _visible(services, actor, row)
    ]


def disable_link(services: SharedServices, actor: User, invite_id: int) -> dict[str, Any]:
    require_local_directory()
    invite = services.invite_repo.get(invite_id)
    if invite is None or not _visible(services, actor, invite):
        raise OctopError.localized(ErrorCode.NOT_FOUND)
    return dict(InviteService(services).set_enabled(invite_id, enabled=False, actor=actor))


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
    if department_id:
        department = services.org_department_repo.get(department_id)
        if department is None or department.disabled_at is not None:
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
        if row.employment_status == PENDING and row.disabled
    ]
    return sorted(rows, key=lambda row: (row.created_at, row.id))


def _waiting(services: SharedServices, actor: User, user_id: int) -> UserRow:
    row = services.user_repo.get(user_id)
    # Only an account that is still disabled is waiting: reject deletes it, so an account
    # someone already let in another way must never match.
    if row is None or row.employment_status != PENDING or not row.disabled:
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

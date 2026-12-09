"""The company directory on a Lynxce-hosted enterprise instance (``docs/octop-bot-enterprise.md`` §5).

Lynxce owns members, roles and departments. The instance reads them with a member's own Lynxce
session (``/api/user/my-enterprise`` and ``/api/user/enterprise/departments``, which every
member may read) and mirrors what it needs:

- the department tree, read-only here;
- each signed-in member's role template (owner → 「企业所有者」, admin → 「企业管理员」,
  member → ``user``), main department and employment status.

Only data from the configured organization (``OCTOP_BOT_ENTERPRISE_ORG_ID``) is trusted. A
member who is no longer listed, or whom Lynxce disabled, is disabled here and signed out.
Octop ``admin`` accounts (the operator) are never touched.

Once provisioning configured the company's own Lynxce application (:mod:`lynxce_app`), every
read uses its application secret instead of a member's session: sign-in reads that member,
"sync" and a reconcile every 15 minutes read the whole directory, and Lynxce's signed change
webhooks refresh single members as they change.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any

from octop.infra.auth import lynxce_cloud
from octop.infra.db.repos.org_departments import OrgDepartmentRow
from octop.infra.db.repos.user_roles import ORG_ADMIN_ROLE_ID, ORG_OWNER_ROLE_ID, UserRoleRepo
from octop.infra.db.services import SharedServices
from octop.infra.desktop import bot_enterprise_org_id
from octop.infra.enterprise import lynxce_app
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.utils.ulid import new_ulid

logger = logging.getLogger(__name__)

MY_ENTERPRISE = "/api/user/my-enterprise"
DEPARTMENTS = "/api/user/enterprise/departments"
LEFT_REASON = "enterprise_left"
"""``UserManager.disable`` reason for a member the directory no longer lists as active."""

ACTIVE, SUSPENDED, LEFT = "active", "suspended", "left"
_ROLE_TEMPLATES = {"owner": ORG_OWNER_ROLE_ID, "admin": ORG_ADMIN_ROLE_ID}
_ENTERPRISE_ROLES = frozenset(_ROLE_TEMPLATES.values())
ORGANIZATION_NAME_KEY = "enterprise.organization_name"
_FRESH_FOR = 60.0
_last_sync = 0.0


@dataclass(frozen=True)
class Member:
    account_id: str
    role: str
    status: str
    department_external_id: str | None


@dataclass(frozen=True)
class Directory:
    organization_id: str
    organization_name: str | None
    members: dict[str, Member]
    departments: list[dict[str, Any]]


def _text(value: object, limit: int = 200) -> str | None:
    return value.strip()[:limit] or None if isinstance(value, str) else None


def parse_directory(enterprise: object, departments: object) -> Directory | None:
    """The organization the two Lynxce reads describe, or ``None`` outside any enterprise."""
    if not isinstance(enterprise, dict) or enterprise.get("isEnterprise") is not True:
        return None
    org = enterprise.get("organization")
    if not isinstance(org, dict) or not _text(org.get("id")):
        return None
    members: dict[str, Member] = {}
    for raw in org.get("members") or []:
        member = parse_member(raw)
        if member is not None:
            members[member.account_id] = member
    listed = departments if isinstance(departments, list) else []
    rows = [d for d in listed if isinstance(d, dict) and _text(d.get("id"))]
    return Directory(
        organization_id=str(_text(org.get("id"))),
        organization_name=_text(org.get("name"), 120),
        members=members,
        departments=rows,
    )


def parse_member(raw: object) -> Member | None:
    """One Lynxce member entry; ``None`` when it names nobody."""
    if not isinstance(raw, dict) or not _text(raw.get("userId")):
        return None
    return Member(
        account_id=str(_text(raw.get("userId"))),
        role=str(raw.get("role") or "member"),
        status=ACTIVE if (raw.get("status") or "active") == "active" else SUSPENDED,
        department_external_id=_text(raw.get("departmentId")),
    )


def department_rows(
    departments: list[dict[str, Any]], known: dict[str, str]
) -> list[OrgDepartmentRow]:
    """Lynxce departments as ``org_departments`` rows.

    *known* maps a Lynxce id to the department id it already has here, so ids stay stable.
    A parent that is missing, or a cycle, makes the department a root.
    """
    by_external = {str(_text(d.get("id"))): d for d in departments}
    ids = {ext: known.get(ext) or new_ulid() for ext in by_external}

    def chain(ext: str) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        current: str | None = ext
        while current is not None and current in by_external and current not in seen:
            seen.add(current)
            out.append(ids[current])
            current = _text(by_external[current].get("parentId"))
        if current is not None and current in seen:
            return [ids[ext]]  # its parents loop back: a root, as the docstring says
        return list(reversed(out))

    rows: list[OrgDepartmentRow] = []
    for ext, raw in by_external.items():
        path = chain(ext)
        rows.append(
            OrgDepartmentRow(
                department_id=ids[ext],
                parent_id=path[-2] if len(path) > 1 else None,
                name=_text(raw.get("name"), 120) or ext,
                path="/" + "/".join(path) + "/",
                external_id=ext,
                sort_order=int(raw.get("sortOrder") or 0)
                if isinstance(raw.get("sortOrder"), int)
                else 0,
            )
        )
    return rows


async def read_directory(services: SharedServices, user_id: int) -> Directory | None:
    """Read the directory: with the company's application when configured, otherwise
    through this account's Lynxce session."""
    creds = lynxce_app.credentials()
    if creds is not None:
        return parse_directory(*await lynxce_app.read_snapshot(creds))
    enterprise = await lynxce_cloud.request_cloud(services, user_id, "GET", MY_ENTERPRISE)
    if not isinstance(enterprise, dict) or enterprise.get("isEnterprise") is not True:
        return None
    departments = await lynxce_cloud.request_cloud(services, user_id, "GET", DEPARTMENTS)
    return parse_directory(enterprise, departments)


def lynxce_provider_id(services: SharedServices) -> int:
    from octop.infra.cloud.bot_cloud.accounts import _provider_id  # noqa: PLC0415

    return _provider_id(services)


async def apply_directory(services: SharedServices, users: Any, directory: Directory) -> None:
    """Mirror *directory* onto the departments and the members who already have an account."""
    known = {
        row.external_id: row.department_id
        for row in services.org_department_repo.list_all()
        if row.external_id
    }
    services.settings_repo.set(ORGANIZATION_NAME_KEY, directory.organization_name or "")
    rows = department_rows(directory.departments, known)
    # Rules naming a removed department stay: they match nobody now, so whatever they
    # narrowed stays narrowed instead of opening to everyone.
    await asyncio.to_thread(services.org_department_repo.replace_all, rows)
    by_external = {
        row.external_id: row.department_id
        for row in await asyncio.to_thread(services.org_department_repo.list_all)
    }
    provider_id = await asyncio.to_thread(lynxce_provider_id, services)
    templates = UserRoleRepo(services.db)
    for row in await asyncio.to_thread(services.user_repo.list, include_disabled=True):
        if str(row.role) == "admin" or row.sso_provider_id != provider_id or not row.sso_subject:
            continue
        member = directory.members.get(str(row.sso_subject))
        await _apply_member(services, users, templates, row, member, by_external)


async def _apply_member(
    services: SharedServices,
    users: Any,
    templates: UserRoleRepo,
    row: Any,
    member: Member | None,
    departments: dict[str | None, str],
) -> None:
    status = LEFT if member is None else member.status
    department_id = (
        departments.get(member.department_external_id) if member is not None else None
    ) or (row.department_id if member is None else None)
    if department_id != row.department_id or status != row.employment_status:
        services.user_repo.set_directory_fields(
            row.id, department_id=department_id, employment_status=status
        )
    if status != ACTIVE:
        if not row.disabled:
            await users.disable(row.username, reason=LEFT_REASON)
            users.revoke_sessions(row.id, api_tokens=True)
        return
    if row.disabled and users.disabled_reason(row.id) == LEFT_REASON:
        await users.enable(row.username)
    assert member is not None
    role = _ROLE_TEMPLATES.get(member.role) or (
        "user" if str(row.role) in _ENTERPRISE_ROLES else str(row.role)
    )
    if role == str(row.role):
        return
    template = templates.get(role)
    if template is None:
        logger.warning("enterprise role template %s is missing", role)
        return
    await users.set_role(row.username, role)
    services.user_repo.set_role_name(row.id, template.user_role_name)
    await users.set_permissions(row.username, list(template.permissions))
    users.revoke_sessions(row.id)


async def admit(services: SharedServices, users: Any, user_id: int) -> None:
    """Sign-in check on an enterprise instance: refresh the directory, keep members only.

    Raises ``ENTERPRISE_NOT_MEMBER`` (and disables the account) unless this Lynxce account is
    an active member of the configured organization.
    """
    global _last_sync
    organization_id = bot_enterprise_org_id()
    if organization_id is None:
        logger.error("enterprise instance without OCTOP_BOT_ENTERPRISE_ORG_ID refuses sign-in")
        raise OctopError.localized(ErrorCode.ENTERPRISE_NOT_MEMBER)
    row = await asyncio.to_thread(services.user_repo.get, user_id)
    if row is None:
        raise OctopError.localized(ErrorCode.ENTERPRISE_NOT_MEMBER)
    creds = lynxce_app.credentials()
    directory: Directory | None = None
    member: Member | None = None
    if creds is not None:
        # The application only ever sees its own company: one read for this member.
        if row.sso_subject:
            member = parse_member(await lynxce_app.read_member(creds, str(row.sso_subject)))
    else:
        directory = await read_directory(services, user_id)
        if directory is not None and directory.organization_id == organization_id:
            member = directory.members.get(str(row.sso_subject))
    if member is None or member.status != ACTIVE:
        if not row.disabled:
            await users.disable(row.username, reason=LEFT_REASON)
            users.revoke_sessions(row.id, api_tokens=True)
        services.user_repo.set_directory_fields(
            row.id, department_id=row.department_id, employment_status=LEFT
        )
        raise OctopError.localized(ErrorCode.ENTERPRISE_NOT_MEMBER)
    if time.monotonic() - _last_sync < _FRESH_FOR or (
        directory is None and _knows_department(services, member)
    ):
        # Synced a moment ago, or the application read just this member and their
        # department is already here (the reconcile keeps the rest): refresh this one.
        rows = {r.external_id: r.department_id for r in services.org_department_repo.list_all()}
        await _apply_member(services, users, UserRoleRepo(services.db), row, member, rows)
        return
    if directory is None:
        await sync_from_app(services, users)
        return
    await apply_directory(services, users, directory)
    _last_sync = time.monotonic()


def _knows_department(services: SharedServices, member: Member) -> bool:
    if member.department_external_id is None:
        return True
    return any(
        r.external_id == member.department_external_id
        for r in services.org_department_repo.list_all()
    )


async def sync_now(services: SharedServices, users: Any, user_id: int) -> Directory:
    """Refresh the whole directory: with the company's application when configured,
    otherwise through this manager's Lynxce session."""
    global _last_sync
    if lynxce_app.credentials() is not None:
        return await sync_from_app(services, users)
    directory = await read_directory(services, user_id)
    row = await asyncio.to_thread(services.user_repo.get, user_id)
    caller = (
        directory.members.get(str(row.sso_subject))
        if directory is not None and row is not None and row.sso_subject
        else None
    )
    # The caller must be an active member of the company in the very list being applied:
    # an empty or foreign list can never disable the company's accounts.
    if (
        directory is None
        or directory.organization_id != bot_enterprise_org_id()
        or caller is None
        or caller.status != ACTIVE
    ):
        raise OctopError.localized(ErrorCode.ENTERPRISE_NOT_MEMBER)
    await apply_directory(services, users, directory)
    _last_sync = time.monotonic()
    return directory


async def sync_from_app(services: SharedServices, users: Any) -> Directory:
    """Read the whole directory with the company's application and apply it."""
    global _last_sync
    creds = lynxce_app.credentials()
    if creds is None:
        raise OctopError.localized(ErrorCode.ENTERPRISE_DIRECTORY_UNAVAILABLE)
    directory = parse_directory(*await lynxce_app.read_snapshot(creds))
    # A company always has an active owner: a list without one, or another company's, is a
    # broken read, and applying it would disable everyone.
    if (
        directory is None
        or directory.organization_id != bot_enterprise_org_id()
        or not any(m.status == ACTIVE for m in directory.members.values())
    ):
        logger.error("Lynxce directory snapshot refused: wrong organization or no active member")
        raise OctopError.localized(ErrorCode.ENTERPRISE_DIRECTORY_UNAVAILABLE)
    await apply_directory(services, users, directory)
    _last_sync = time.monotonic()
    return directory


async def apply_member_change(services: SharedServices, users: Any, account_id: str) -> None:
    """A webhook said this Lynxce member changed: read them back and apply what Lynxce says
    now, so events arriving out of order or twice change nothing extra."""
    creds = lynxce_app.credentials()
    if creds is None:
        return
    member = parse_member(await lynxce_app.read_member(creds, account_id))
    if member is not None and not _knows_department(services, member):
        await sync_from_app(services, users)  # a department this instance has not seen yet
        return
    provider_id = await asyncio.to_thread(lynxce_provider_id, services)
    row = next(
        (
            r
            for r in await asyncio.to_thread(services.user_repo.list, include_disabled=True)
            if r.sso_provider_id == provider_id
            and str(r.sso_subject) == account_id
            and str(r.role) != "admin"
        ),
        None,
    )
    if row is None:
        return  # no account here yet: sign-in creates it
    rows = {r.external_id: r.department_id for r in services.org_department_repo.list_all()}
    await _apply_member(services, users, UserRoleRepo(services.db), row, member, rows)


RECONCILE_JOB_ID = "enterprise-directory-reconcile"
RECONCILE_JOB_TRIGGER = "cron:*/15 * * * *"


def install_reconcile_job(cron_manager: Any, services: Any, runtime: Any) -> None:
    """Apply the full directory every 15 minutes once the company's application is
    configured; webhooks are hints, this is the record (contract §6). ``services`` and
    ``runtime`` are callables returning the current singletons."""

    async def _run() -> None:
        svc, rt = services(), runtime()
        if svc is None or rt is None or lynxce_app.credentials() is None:
            return
        try:
            await sync_from_app(svc, rt.user_manager)
        except Exception:  # noqa: BLE001 - the next run tries again
            logger.exception("enterprise directory reconcile failed")

    cron_manager.schedule_system_job(RECONCILE_JOB_ID, trigger=RECONCILE_JOB_TRIGGER, func=_run)


def organization_name(services: SharedServices) -> str | None:
    return services.settings_repo.get(ORGANIZATION_NAME_KEY) or None


def members(services: SharedServices) -> list[Any]:
    """The company's member accounts: everyone but the operator's ``admin`` accounts."""
    return [row for row in services.user_repo.list(include_disabled=True) if row.role != "admin"]


def department_member_counts(services: SharedServices) -> dict[str, int]:
    """Active members per main department (children not included)."""
    counts: dict[str, int] = {}
    for row in members(services):
        if row.department_id and row.employment_status == ACTIVE:
            counts[row.department_id] = counts.get(row.department_id, 0) + 1
    return counts

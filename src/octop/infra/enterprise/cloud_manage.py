"""Enterprise management on the shared Octop Bot cloud, without a dedicated instance.

On bot.lynxce.cn every tenant is a separate account, so nothing here reads this server's own
tables across tenants. Members, departments, credits and quotas are the company's records in
Lynxce: they are read and written with the signed-in manager's own Lynxce session, so Lynxce
decides what the manager may see and change. This module also refuses anyone whose fresh
``my-enterprise`` answer does not make them an owner or admin of an enterprise with an active
plan. Phone numbers and other contact details Lynxce lists stay here.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from octop.infra.auth import lynxce_cloud
from octop.infra.db.services import SharedServices
from octop.infra.enterprise import directory, usage
from octop.infra.errors import ErrorCode, OctopError

MANAGER_ROLES = frozenset({"owner", "admin"})


@dataclass(frozen=True)
class CloudDepartment:
    department_id: str
    name: str
    parent_id: str | None
    member_count: int


@dataclass(frozen=True)
class CloudMember:
    account_id: str
    name: str | None
    role: str
    status: str
    department_id: str | None


@dataclass(frozen=True)
class CloudDirectory:
    organization_name: str | None
    my_role: str
    departments: list[CloudDepartment]
    members: list[CloudMember]


def _text(value: object, limit: int = 120) -> str | None:
    return value.strip()[:limit] or None if isinstance(value, str) else None


def _active(org: dict[str, Any]) -> bool:
    subscription = org.get("subscription")
    if not isinstance(subscription, dict) or subscription.get("status") != "active":
        return False
    end = subscription.get("currentPeriodEnd")
    try:
        return isinstance(end, str) and datetime.fromisoformat(end) > datetime.now(UTC)
    except ValueError:
        return False


def _manager_org(data: object) -> tuple[dict[str, Any], str]:
    """The organization and the caller's role, or a refusal for anyone but its managers."""
    if not isinstance(data, dict) or data.get("isEnterprise") is not True:
        raise OctopError.localized(ErrorCode.NOT_FOUND)
    org = data.get("organization")
    role = data.get("myRole")
    if not isinstance(org, dict) or not _text(org.get("id")) or not _active(org):
        raise OctopError.localized(ErrorCode.NOT_FOUND)
    if role not in MANAGER_ROLES:
        raise OctopError.localized(ErrorCode.FORBIDDEN)
    return org, str(role)


async def require_manager(services: SharedServices, user_id: int) -> dict[str, Any]:
    """Read ``my-enterprise`` now (no cache) and return the organization the caller manages."""
    data = await lynxce_cloud.request_cloud(services, user_id, "GET", directory.MY_ENTERPRISE)
    org, _role = _manager_org(data)
    return org


def parse(enterprise: object, departments: object) -> CloudDirectory:
    """The members and departments a manager sees, without contact details."""
    org, role = _manager_org(enterprise)
    members: list[CloudMember] = []
    seen: set[str] = set()
    for raw in org.get("members") or []:
        if not isinstance(raw, dict):
            continue
        account_id = _text(raw.get("userId"), 64)
        if not account_id or account_id in seen:
            continue
        seen.add(account_id)
        members.append(
            CloudMember(
                account_id=account_id,
                name=_text(raw.get("displayName")) or _text(raw.get("nickname")),
                role=str(raw.get("role") or "member"),
                status=directory.ACTIVE
                if (raw.get("status") or "active") == "active"
                else directory.SUSPENDED,
                department_id=_text(raw.get("departmentId"), 64),
            )
        )
    counts: dict[str, int] = {}
    for member in members:
        if member.department_id and member.status == directory.ACTIVE:
            counts[member.department_id] = counts.get(member.department_id, 0) + 1
    rows = departments if isinstance(departments, list) else []
    depts: list[CloudDepartment] = []
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        dept_id = _text(raw.get("id"), 64)
        if not dept_id:
            continue
        depts.append(
            CloudDepartment(
                department_id=dept_id,
                name=_text(raw.get("name")) or dept_id,
                parent_id=_text(raw.get("parentId"), 64),
                member_count=counts.get(dept_id, 0),
            )
        )
    return CloudDirectory(
        organization_name=_text(org.get("name")),
        my_role=role,
        departments=depts,
        members=members,
    )


async def read_directory(services: SharedServices, user_id: int) -> CloudDirectory:
    enterprise = await lynxce_cloud.request_cloud(services, user_id, "GET", directory.MY_ENTERPRISE)
    _manager_org(enterprise)
    departments = await lynxce_cloud.request_cloud(services, user_id, "GET", directory.DEPARTMENTS)
    return parse(enterprise, departments)


def _credits(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return round(float(value), 2)


async def member_quotas(
    services: SharedServices, user_id: int
) -> tuple[str | None, list[usage.MemberQuota]]:
    """This period's start and each member's quota and spend, named from the Lynxce directory.

    Unlike the dedicated instance this never looks members up in this server's accounts.
    """
    org = await require_manager(services, user_id)
    people: dict[str, dict[str, Any]] = {}
    for raw in org.get("members") or []:
        if isinstance(raw, dict) and _text(raw.get("userId"), 64):
            people[str(_text(raw.get("userId"), 64))] = raw
    data = await lynxce_cloud.request_cloud(services, user_id, "GET", usage.MEMBER_USAGE)
    out: list[usage.MemberQuota] = []
    raw_members = data.get("members") if isinstance(data, dict) else None
    for raw in raw_members if isinstance(raw_members, list) else []:
        account_id = raw.get("userId") if isinstance(raw, dict) else None
        if not isinstance(account_id, str) or not account_id:
            continue
        person = people.get(account_id, {})
        calls = raw.get("callCount")
        out.append(
            usage.MemberQuota(
                account_id=account_id,
                user_id=None,
                name=_text(person.get("displayName")) or _text(person.get("nickname")),
                department_id=_text(person.get("departmentId"), 64),
                role=str(person.get("role") or "member"),
                monthly_credits=_credits(raw.get("periodQuotaUnits")),
                used_credits=_credits(raw.get("quotaUsedUnits")) or 0.0,
                period_credits=_credits(raw.get("periodUnits")) or 0.0,
                calls=calls if isinstance(calls, int) and not isinstance(calls, bool) else 0,
            )
        )
    start = data.get("periodStart") if isinstance(data, dict) else None
    return (start if isinstance(start, str) else None), out


async def set_quotas(
    services: SharedServices, user_id: int, account_ids: list[str], monthly_credits: float | None
) -> tuple[list[str], list[str]]:
    """Set members' monthly quotas in Lynxce, after checking the caller manages the company."""
    usage.check_quota(monthly_credits, account_ids)
    await require_manager(services, user_id)
    return await usage.set_quotas(services, user_id, account_ids, monthly_credits)


__all__ = [
    "CloudDepartment",
    "CloudDirectory",
    "CloudMember",
    "member_quotas",
    "parse",
    "read_directory",
    "require_manager",
    "set_quotas",
]

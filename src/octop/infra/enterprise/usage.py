"""Company usage and member quotas (``docs/octop-bot-enterprise.md`` §7.7).

Tokens come from this instance's ``usage_log``. Credits, quotas and the billing period are
Lynxce's: they are read and written with the signed-in manager's own Lynxce session, so
Lynxce checks that the manager may see and set them.
"""

from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass
from typing import Any, Literal

from octop.infra.auth import lynxce_cloud
from octop.infra.db.services import SharedServices
from octop.infra.enterprise import directory
from octop.infra.errors import ErrorCode, OctopError

GroupBy = Literal["member", "department", "bot", "model"]
GROUP_BY: tuple[GroupBy, ...] = ("member", "department", "bot", "model")

MEMBER_USAGE = "/api/user/enterprise/member-usage"
QUOTA = "/api/user/quota"
MAX_QUOTA_CREDITS = 100_000_000
MAX_QUOTA_MEMBERS = 500


def usage_by(
    services: SharedServices, group_by: GroupBy, start: int, end: int
) -> list[dict[str, Any]]:
    """``usage_log`` totals per member, department, Bot or model, each with a display name."""
    rows = services.usage_repo.grouped(start=start, end=end, group_by=group_by)
    names: dict[str, str] = {}
    if group_by == "member":
        for user in services.user_repo.list(include_disabled=True):
            names[str(user.id)] = user.display_name or user.username
    elif group_by == "department":
        names = {d.department_id: d.name for d in services.org_department_repo.list_all()}
    elif group_by == "bot":
        names = {a.agent_id: a.name for a in services.agent_repo.list_all()}
    for row in rows:
        key = row["key"]
        row["name"] = (names.get(key) if key is not None else None) or row["name"] or key
    return rows


def _credits(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return round(float(value), 2)


@dataclass(frozen=True)
class MemberQuota:
    account_id: str
    """The member's Lynxce account; quotas are set by it."""
    user_id: int | None
    """Their account here, or ``None`` before their first sign-in."""
    name: str | None
    department_id: str | None
    role: str
    """Lynxce role: owner, admin or member. An owner has no quota."""
    monthly_credits: float | None
    """``None`` shares the company credits; ``0`` blocks the member."""
    used_credits: float
    """Counted against the quota this period (cloud computers' holds included)."""
    period_credits: float
    calls: int


async def member_quotas(
    services: SharedServices, user_id: int
) -> tuple[str | None, list[MemberQuota]]:
    """This period's start and every member's quota and spend, as Lynxce reports them."""
    data = await lynxce_cloud.request_cloud(services, user_id, "GET", MEMBER_USAGE)
    enterprise = await lynxce_cloud.request_cloud(services, user_id, "GET", directory.MY_ENTERPRISE)
    listed = directory.parse_directory(enterprise, [])
    people = listed.members if listed is not None else {}
    provider_id = await asyncio.to_thread(directory.lynxce_provider_id, services)
    accounts = {
        str(row.sso_subject): row
        for row in await asyncio.to_thread(services.user_repo.list, include_disabled=True)
        if row.sso_provider_id == provider_id and row.sso_subject
    }
    out: list[MemberQuota] = []
    raw_members = data.get("members") if isinstance(data, dict) else None
    for raw in raw_members if isinstance(raw_members, list) else []:
        account_id = raw.get("userId") if isinstance(raw, dict) else None
        if not isinstance(account_id, str) or not account_id:
            continue
        row = accounts.get(account_id)
        person = people.get(account_id)
        calls = raw.get("callCount")
        out.append(
            MemberQuota(
                account_id=account_id,
                user_id=int(row.id) if row is not None else None,
                name=(row.display_name or row.username) if row is not None else None,
                department_id=row.department_id if row is not None else None,
                role=person.role if person is not None else "member",
                monthly_credits=_credits(raw.get("periodQuotaUnits")),
                used_credits=_credits(raw.get("quotaUsedUnits")) or 0.0,
                period_credits=_credits(raw.get("periodUnits")) or 0.0,
                calls=calls if isinstance(calls, int) and not isinstance(calls, bool) else 0,
            )
        )
    start = data.get("periodStart") if isinstance(data, dict) else None
    return (start if isinstance(start, str) else None), out


def check_quota(monthly_credits: float | None, account_ids: list[str]) -> None:
    if not account_ids or len(account_ids) > MAX_QUOTA_MEMBERS:
        raise OctopError(ErrorCode.SLASH_BAD_ARGS, "choose 1 to 500 members", status=400)
    if monthly_credits is not None and not (
        math.isfinite(monthly_credits) and 0 <= monthly_credits <= MAX_QUOTA_CREDITS
    ):
        raise OctopError(ErrorCode.SLASH_BAD_ARGS, "invalid monthly credits", status=400)


async def set_quotas(
    services: SharedServices, user_id: int, account_ids: list[str], monthly_credits: float | None
) -> tuple[list[str], list[str]]:
    """Set each member's monthly quota in Lynxce; ``(updated, refused)`` account ids.

    Lynxce refuses owners, and admins setting other admins or themselves.
    """
    check_quota(monthly_credits, account_ids)
    body = {"periodQuotaUnits": monthly_credits}
    updated: list[str] = []
    refused: list[str] = []
    for account_id in dict.fromkeys(account_ids):
        path = f"/api/user/enterprise/members/{account_id}/quota"
        try:
            await lynxce_cloud.request_cloud(services, user_id, "PATCH", path, json=body)
        except OctopError as exc:
            if (
                exc.code is not ErrorCode.BOT_CLOUD_REQUEST_REJECTED
                and exc.code is not ErrorCode.NOT_FOUND
            ):
                raise
            refused.append(account_id)
        else:
            updated.append(account_id)
    return updated, refused


@dataclass(frozen=True)
class MyQuota:
    monthly_credits: float
    used_credits: float
    remaining_credits: float


async def my_quota(services: SharedServices, user_id: int) -> MyQuota | None:
    """The member's own monthly quota, or ``None`` when they share the company credits."""
    data = await lynxce_cloud.request_cloud(services, user_id, "GET", QUOTA)
    if not isinstance(data, dict) or data.get("effectiveCreditsSource") != "member_period_quota":
        return None
    limit = _credits(data.get("effectiveCreditsLimit"))
    if limit is None:
        return None
    return MyQuota(
        monthly_credits=limit,
        used_credits=_credits(data.get("effectiveCreditsUsed")) or 0.0,
        remaining_credits=_credits(data.get("effectiveCreditsRemaining")) or 0.0,
    )


__all__ = [
    "GROUP_BY",
    "GroupBy",
    "MAX_QUOTA_CREDITS",
    "MAX_QUOTA_MEMBERS",
    "MemberQuota",
    "MyQuota",
    "check_quota",
    "member_quotas",
    "my_quota",
    "set_quotas",
    "usage_by",
]

"""Whether a cloud account belongs to a Lynxce enterprise with an active plan.

Lynxce's ``/api/user/my-enterprise`` also lists colleagues and their phone numbers; only the
few fields below leave this module.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime

from pydantic import BaseModel, Field

from octop.infra.auth import lynxce_cloud
from octop.infra.db.services import SharedServices
from octop.infra.errors import ErrorCode, OctopError

_TTL = 300.0
_cache: dict[tuple[int, str], tuple[float, EnterpriseStatus]] = {}


class EnterpriseStatus(BaseModel):
    is_enterprise: bool = False
    active: bool = False
    can_manage: bool = False
    organization_name: str | None = None
    plan_name: str | None = None
    organization_id: str | None = Field(default=None, exclude=True)


def _text(value: object) -> str | None:
    return value.strip()[:120] or None if isinstance(value, str) else None


def _active(subscription: object) -> bool:
    if not isinstance(subscription, dict) or subscription.get("status") != "active":
        return False
    end = subscription.get("currentPeriodEnd")
    try:
        return isinstance(end, str) and datetime.fromisoformat(end) > datetime.now(UTC)
    except ValueError:
        return False


def _status(data: object) -> EnterpriseStatus:
    if not isinstance(data, dict) or data.get("isEnterprise") is not True:
        return EnterpriseStatus()
    org = data.get("organization")
    org = org if isinstance(org, dict) else {}
    subscription = org.get("subscription")
    return EnterpriseStatus(
        is_enterprise=True,
        active=_active(subscription),
        can_manage=data.get("myRole") in ("owner", "admin"),
        organization_name=_text(org.get("name")),
        plan_name=_text(subscription.get("planName")) if isinstance(subscription, dict) else None,
        organization_id=_text(org.get("id")),
    )


async def enterprise_status(services: SharedServices, user_id: int) -> EnterpriseStatus:
    """The account's enterprise standing, cached for a few minutes per Lynxce account."""
    account = await asyncio.to_thread(lynxce_cloud.cloud_status, services, user_id)
    if not account.account_id:
        raise OctopError.localized(ErrorCode.BOT_CLOUD_ACCOUNT_REQUIRED)
    key = (user_id, account.account_id)
    hit = _cache.get(key)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    data = await lynxce_cloud.request_cloud(
        services, user_id, "GET", "/api/user/my-enterprise", expected_account_id=account.account_id
    )
    status = _status(data)
    if len(_cache) > 10_000:
        _cache.clear()
    _cache[key] = (time.monotonic() + _TTL, status)
    return status

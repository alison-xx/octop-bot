"""Enterprise instance: company-wide switches for data and compliance.

Reading needs ``org.audit`` or ``org.policies``; changing needs ``org.policies``. Every change is
audited. The policy engine (E2a) later serves the same switches from ``org_policies``.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from octop.api.deps import current_user, get_server, require_permission
from octop.infra.desktop import bot_enterprise_enabled
from octop.infra.enterprise import settings as company_settings
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import User
from octop.infra.users.permissions import user_has_permission

router = APIRouter()


def _enterprise_only() -> None:
    if not bot_enterprise_enabled():
        raise OctopError.localized(ErrorCode.NOT_FOUND)


class EnterpriseSettings(BaseModel):
    action_recording: bool = Field(
        description="Record which tools members' Bots call (no arguments, output or "
        "conversation), kept 90 days, under the bot_action audit category."
    )
    watermark: bool = Field(
        description="Draw each member's name and account with the time over the chat area."
    )


class EnterpriseSettingsPatch(BaseModel):
    action_recording: bool | None = None
    watermark: bool | None = None


def _read(server: Any) -> EnterpriseSettings:
    return EnterpriseSettings(**company_settings.read(server.services.repos))


@router.get(
    "/settings",
    summary="Read the company's data switches",
    response_model=EnterpriseSettings,
    dependencies=[Depends(_enterprise_only)],
    description="Requires org.audit or org.policies.",
)
async def get_settings(
    user: User = Depends(current_user), server: Any = Depends(get_server)
) -> EnterpriseSettings:
    if not (user_has_permission(user, "org.audit") or user_has_permission(user, "org.policies")):
        raise OctopError.localized(ErrorCode.FORBIDDEN)
    return await asyncio.to_thread(_read, server)


@router.patch(
    "/settings",
    summary="Change the company's data switches",
    response_model=EnterpriseSettings,
    dependencies=[Depends(_enterprise_only)],
    description="Only the fields sent change. Audited as enterprise.settings.update. "
    "Requires org.policies.",
)
async def patch_settings(
    body: EnterpriseSettingsPatch,
    user: User = Depends(require_permission("org.policies")),
    server: Any = Depends(get_server),
) -> EnterpriseSettings:
    changes = body.model_dump(exclude_none=True)
    values = await asyncio.to_thread(
        company_settings.update, server.services.repos, actor=user.username, changes=changes
    )
    return EnterpriseSettings(**values)

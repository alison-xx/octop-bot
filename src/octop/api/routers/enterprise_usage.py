"""Enterprise usage, member quotas and the member preview.

Only on an enterprise instance (``docs/octop-bot-enterprise.md`` §7.7, §8). Tokens come from
this instance; credits and quotas are Lynxce's and go through the manager's own Lynxce session.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from octop.api.deps import current_user, get_server, require_permission
from octop.infra.db.repos.usage import resolve_usage_window
from octop.infra.desktop import bot_enterprise_enabled
from octop.infra.enterprise import directory, usage
from octop.infra.enterprise import preview as member_preview
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import User

router = APIRouter()


def _enterprise_only() -> None:
    if not bot_enterprise_enabled():
        raise OctopError.localized(ErrorCode.NOT_FOUND)


class UsageGroup(BaseModel):
    key: str | None = Field(
        description="Member id, department id, Bot id or model; null for usage without one."
    )
    name: str | None = None
    input_tokens: int
    output_tokens: int
    total_tokens: int
    model_calls: int
    chat_turns: int
    members: int = Field(description="Members with usage in this group.")


class UsageReport(BaseModel):
    group_by: usage.GroupBy
    start: int = Field(description="Unix seconds, inclusive.")
    end: int = Field(description="Unix seconds, exclusive.")
    groups: list[UsageGroup]


@router.get(
    "/usage",
    summary="Company usage by member, department, Bot or model",
    response_model=UsageReport,
    dependencies=[Depends(_enterprise_only)],
    description="Token usage on this instance in one window (the same aliases as /api/usage: "
    "today, last_7d, last_30d, month:YYYY-MM, range:YYYY-MM-DD:YYYY-MM-DD, …), in the server "
    "timezone. Departments are the members' current ones. Requires org.usage.",
)
async def company_usage(
    group_by: usage.GroupBy = "member",
    window: str = Query("last_30d", max_length=40),
    _: Any = Depends(require_permission("org.usage")),
    server: Any = Depends(get_server),
) -> UsageReport:
    timezone = str(getattr(getattr(server, "config", None), "default_timezone", None) or "UTC")
    try:
        start, end = resolve_usage_window(window, timezone=timezone)
    except ValueError:
        raise OctopError(ErrorCode.SLASH_BAD_ARGS, "invalid window", status=400) from None
    rows = await asyncio.to_thread(usage.usage_by, server.services, group_by, start, end)
    return UsageReport(
        group_by=group_by, start=start, end=end, groups=[UsageGroup(**r) for r in rows]
    )


class MemberQuotaOut(BaseModel):
    account_id: str = Field(description="The member's Lynxce account; PUT /quota takes it.")
    user_id: int | None = Field(None, description="Their account here; null before sign-in.")
    name: str | None = None
    department_id: str | None = None
    role: str = Field(description="Lynxce role: owner, admin or member. Owners have no quota.")
    monthly_credits: float | None = Field(
        None, description="Monthly quota; null shares the company credits, 0 blocks the member."
    )
    used_credits: float = Field(description="Counted against the quota this period.")
    period_credits: float = Field(description="Spent this period.")
    calls: int = Field(description="Billed calls, all time.")


class QuotaReport(BaseModel):
    period_start: str | None = Field(None, description="ISO time this billing period began.")
    members: list[MemberQuotaOut]


@router.get(
    "/quota",
    summary="Members' monthly quotas and spend",
    response_model=QuotaReport,
    dependencies=[Depends(_enterprise_only)],
    description="Read from Lynxce with the signed-in manager's Lynxce session, so they must be "
    "an owner or admin there. Requires org.quota.",
)
async def get_quota(
    user: User = Depends(require_permission("org.quota")), server: Any = Depends(get_server)
) -> QuotaReport:
    start, rows = await usage.member_quotas(server.services, int(user.id))
    return QuotaReport(period_start=start, members=[MemberQuotaOut(**row.__dict__) for row in rows])


class QuotaBody(BaseModel):
    account_ids: list[str] = Field(min_length=1, max_length=usage.MAX_QUOTA_MEMBERS)
    monthly_credits: float | None = Field(
        description="Monthly quota in credits; null shares the company credits, 0 blocks.",
        ge=0,
        le=usage.MAX_QUOTA_CREDITS,
    )


class QuotaResult(BaseModel):
    updated: list[str]
    refused: list[str] = Field(
        description="Lynxce refused these: owners, and for an admin, other admins and themselves."
    )


@router.put(
    "/quota",
    summary="Set members' monthly quota",
    response_model=QuotaResult,
    dependencies=[Depends(_enterprise_only)],
    description="Writes each member's quota in Lynxce, which enforces it on every model call "
    "and cloud computer. Requires org.quota.",
)
async def put_quota(
    body: QuotaBody,
    user: User = Depends(require_permission("org.quota")),
    server: Any = Depends(get_server),
) -> QuotaResult:
    services = server.services
    updated, refused = await usage.set_quotas(
        services, int(user.id), body.account_ids, body.monthly_credits
    )
    if updated:
        services.audit_repo.write(
            actor=user.username,
            action="enterprise.quota.set",
            target=None,
            payload=json.dumps({"members": updated, "monthly_credits": body.monthly_credits}),
        )
    return QuotaResult(updated=updated, refused=refused)


class MyQuotaOut(BaseModel):
    limited: bool = Field(description="False: the member shares the company credits.")
    monthly_credits: float | None = None
    used_credits: float | None = None
    remaining_credits: float | None = None


@router.get(
    "/me/quota",
    summary="My monthly company quota",
    response_model=MyQuotaOut,
    dependencies=[Depends(_enterprise_only)],
    description="The signed-in member's quota as Lynxce enforces it: used and remaining this "
    "month, or limited=false when they share the company credits.",
)
async def my_quota(
    user: User = Depends(current_user), server: Any = Depends(get_server)
) -> MyQuotaOut:
    mine = await usage.my_quota(server.services, int(user.id))
    if mine is None:
        return MyQuotaOut(limited=False)
    return MyQuotaOut(limited=True, **mine.__dict__)


class RuleOut(BaseModel):
    subject_type: str
    subject_id: str
    mode: str
    include_children: bool


class PreviewItem(BaseModel):
    key: str
    name: str
    visible: bool = Field(description="Whether the member sees it.")
    mode: str | None = Field(
        None, description="required, default, available or denied; null when no rule names them."
    )
    source: member_preview.Source = Field(
        description="rules: decided by the listed rules; open: no rules, everyone keeps it; "
        "not_named: rules exist and none names the member; unassigned: a company connector "
        "no rule gives to anyone."
    )
    rules: list[RuleOut] = Field(description="The rules that name the member.")
    knowledge_permission: str | None = Field(
        None, description="Knowledge only: edit or manage granted to the member."
    )


class PreviewViewer(BaseModel):
    user_id: int
    username: str
    display_name: str | None = None
    role: str | None = None
    department_id: str | None = None
    group_ids: list[str]


class MemberPreview(BaseModel):
    member: PreviewViewer
    default_model: str | None = Field(None, description="Model key the company sets for them.")
    models: list[PreviewItem]
    bots: list[PreviewItem] = Field(description="Company Bot templates.")
    knowledge: list[PreviewItem] = Field(description="Knowledge bases with rules or grants.")
    connectors: list[PreviewItem] = Field(
        default_factory=list, description="Company connectors (no credentials)."
    )


def _items(items: list[member_preview.Item]) -> list[PreviewItem]:
    return [
        PreviewItem(
            key=i.key,
            name=i.name,
            visible=i.visible,
            mode=i.mode,
            source=i.source,
            rules=[RuleOut(**r.__dict__) for r in i.rules],
            knowledge_permission=i.knowledge_permission,
        )
        for i in items
    ]


@router.get(
    "/preview/{user_id}",
    summary="See the company's resources as one member",
    response_model=MemberPreview,
    dependencies=[Depends(_enterprise_only)],
    description="Which models, company Bots, knowledge bases and company connectors the member "
    "gets, and the rules "
    "behind each. Nothing is changed. Requires org.members.",
)
async def preview_member(
    user_id: int,
    _: Any = Depends(require_permission("org.members")),
    server: Any = Depends(get_server),
) -> MemberPreview:
    services = server.services

    def run() -> MemberPreview:
        row = next((m for m in directory.members(services) if int(m.id) == user_id), None)
        if row is None:
            raise OctopError.localized(ErrorCode.NOT_FOUND)
        seen = member_preview.preview(services.repos, user_id)
        return MemberPreview(
            member=PreviewViewer(
                user_id=user_id,
                username=row.username,
                display_name=row.display_name,
                role=seen.viewer.role,
                department_id=seen.viewer.department_id,
                group_ids=sorted(seen.viewer.group_ids),
            ),
            default_model=seen.default_model,
            models=_items(seen.models),
            bots=_items(seen.bots),
            knowledge=_items(seen.knowledge),
            connectors=_items(seen.connectors),
        )

    return await asyncio.to_thread(run)

"""Octop Bot cloud: the account's enterprise plan, where to open one, and the few management
pages a company's owners and admins use here without a dedicated instance."""

import asyncio
import json

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from octop.api.common.bot_desktop import AccountServices, Owner
from octop.infra.auth.lynxce_enterprise import EnterpriseStatus, enterprise_status
from octop.infra.desktop import bot_enterprise_enabled, bot_enterprise_offer_enabled
from octop.infra.enterprise import cloud_manage, usage
from octop.infra.enterprise.instances import InstanceStatus, instance_for
from octop.infra.errors import ErrorCode, OctopError

router = APIRouter(prefix="/enterprise")
PRICING_URL = "https://octop-bot.lynxce.cn/pricing.html#enterprise"


class EnterpriseDiscovery(EnterpriseStatus):
    offer: bool = Field(
        description="Invite this account to open an enterprise plan: it is not in an "
        "enterprise, or its enterprise's plan is not active."
    )
    pricing_url: str = Field(description="The enterprise plans on the Octop Bot website.")
    instance_url: str | None = Field(
        default=None,
        description="The company's dedicated instance (https origin), when it has one. Clients "
        "offer to switch to it.",
    )
    instance_status: InstanceStatus | None = Field(
        default=None,
        description="active: members can sign in; sleeping: it wakes on the first visit "
        "(about a minute); suspended: the company space is paused; preparing: not open to "
        "members yet. Null without an instance.",
    )
    cloud_manage: bool = Field(
        default=False,
        description="This account may manage its company's members, departments and quotas "
        "here (an owner or admin of an enterprise with an active plan).",
    )


@router.get(
    "/discover",
    summary="Tell whether my Lynxce account has an active enterprise plan",
    response_model=EnterpriseDiscovery,
    description="Octop Bot cloud only, when the operator offers enterprise plans "
    "(404 otherwise). Reads the signed-in Lynxce account's enterprise and returns only its "
    "name, the plan name, whether the plan is active and whether the account may manage it, "
    "plus where the company's dedicated instance is and whether members can use it yet.",
)
async def discover(
    user: Owner, services: AccountServices, response: Response
) -> EnterpriseDiscovery:
    if not bot_enterprise_offer_enabled():
        raise OctopError.localized(ErrorCode.NOT_FOUND)
    response.headers["Cache-Control"] = "private, no-store"
    status = await enterprise_status(services, user.id)
    # Reading the index touches the filesystem: keep it off the event loop.
    instance = (
        await asyncio.to_thread(instance_for, status.organization_id)
        if status.is_enterprise
        else None
    )
    return EnterpriseDiscovery(
        **status.model_dump(),
        offer=not (status.is_enterprise and status.active),
        pricing_url=PRICING_URL,
        instance_url=instance.url if instance else None,
        instance_status=instance.status if instance else None,
        cloud_manage=status.is_enterprise and status.active and status.can_manage,
    )


def _shared_cloud_only() -> None:
    """The shared cloud, when it offers enterprise plans; a dedicated instance has /api/enterprise."""
    if not bot_enterprise_offer_enabled() or bot_enterprise_enabled():
        raise OctopError.localized(ErrorCode.NOT_FOUND)


class CloudDepartmentOut(BaseModel):
    department_id: str = Field(description="Lynxce department id.")
    name: str
    parent_id: str | None = None
    member_count: int = Field(description="Active members whose department this is.")


class CloudMemberOut(BaseModel):
    account_id: str = Field(description="The member's Lynxce account; PUT /quota takes it.")
    name: str | None = None
    role: str = Field(description="Lynxce role: owner, admin or member.")
    status: str = Field(description="active or suspended.")
    department_id: str | None = None


class CloudDirectoryOut(BaseModel):
    organization_name: str | None = None
    my_role: str = Field(description="owner or admin.")
    departments: list[CloudDepartmentOut]
    members: list[CloudMemberOut]


@router.get(
    "/cloud/directory",
    summary="My company's members and departments",
    response_model=CloudDirectoryOut,
    dependencies=[Depends(_shared_cloud_only)],
    description="Shared Octop Bot cloud only. Read from Lynxce with the signed-in account's own "
    "session; only an owner or admin of an enterprise with an active plan gets an answer. No "
    "phone numbers or other contact details.",
)
async def cloud_directory(
    user: Owner, services: AccountServices, response: Response
) -> CloudDirectoryOut:
    response.headers["Cache-Control"] = "private, no-store"
    found = await cloud_manage.read_directory(services, user.id)
    return CloudDirectoryOut(
        organization_name=found.organization_name,
        my_role=found.my_role,
        departments=[CloudDepartmentOut(**d.__dict__) for d in found.departments],
        members=[CloudMemberOut(**m.__dict__) for m in found.members],
    )


class SpenderOut(BaseModel):
    account_id: str
    name: str | None = None
    credits: float


class CloudOverviewOut(BaseModel):
    organization_name: str | None = None
    plan_name: str | None = None
    period_end: str | None = Field(None, description="When the plan's current period ends.")
    members_active: int
    members_suspended: int
    departments: int
    period_start: str | None = Field(None, description="When this billing period began.")
    period_credits: float = Field(description="Credits the whole company spent this period.")
    limited_members: int = Field(description="Members with a monthly quota of their own.")
    blocked_members: int = Field(description="Members whose monthly quota is 0.")
    near_limit: list[SpenderOut] = Field(
        description="Members who used at least 80% of their quota; credits is what remains."
    )
    top_spenders: list[SpenderOut] = Field(description="The five biggest spenders this period.")


@router.get(
    "/cloud/overview",
    summary="My company at a glance",
    response_model=CloudOverviewOut,
    dependencies=[Depends(_shared_cloud_only)],
    description="Shared Octop Bot cloud only; owners and admins. Plan, members, this period's "
    "spend, quotas close to their limit and the biggest spenders, all read from Lynxce with "
    "the signed-in account's own session.",
)
async def cloud_overview(
    user: Owner, services: AccountServices, response: Response
) -> CloudOverviewOut:
    response.headers["Cache-Control"] = "private, no-store"
    found = await cloud_manage.overview(services, user.id)
    return CloudOverviewOut(
        **{
            **found.__dict__,
            "near_limit": [SpenderOut(**s.__dict__) for s in found.near_limit],
            "top_spenders": [SpenderOut(**s.__dict__) for s in found.top_spenders],
        }
    )


class CloudMemberQuotaOut(BaseModel):
    account_id: str
    user_id: None = Field(None, description="Always null here: no account lookup on the cloud.")
    name: str | None = None
    department_id: str | None = None
    role: str
    monthly_credits: float | None = Field(
        None, description="Monthly quota; null shares the company credits, 0 blocks the member."
    )
    used_credits: float
    period_credits: float
    calls: int


class CloudQuotaReport(BaseModel):
    period_start: str | None = None
    members: list[CloudMemberQuotaOut]


@router.get(
    "/cloud/quota",
    summary="My company's members' spend and monthly quotas",
    response_model=CloudQuotaReport,
    dependencies=[Depends(_shared_cloud_only)],
    description="Shared Octop Bot cloud only; owners and admins. Read from Lynxce with the "
    "signed-in account's own session.",
)
async def cloud_quota(
    user: Owner, services: AccountServices, response: Response
) -> CloudQuotaReport:
    response.headers["Cache-Control"] = "private, no-store"
    start, rows = await cloud_manage.member_quotas(services, user.id)
    return CloudQuotaReport(
        period_start=start, members=[CloudMemberQuotaOut(**r.__dict__) for r in rows]
    )


class CloudQuotaBody(BaseModel):
    account_ids: list[str] = Field(min_length=1, max_length=usage.MAX_QUOTA_MEMBERS)
    monthly_credits: float | None = Field(
        description="Monthly quota in credits; null shares the company credits, 0 blocks.",
        ge=0,
        le=usage.MAX_QUOTA_CREDITS,
    )


class CloudQuotaResult(BaseModel):
    updated: list[str]
    refused: list[str] = Field(
        description="Lynxce refused these: owners, and for an admin, other admins and themselves."
    )


@router.put(
    "/cloud/quota",
    summary="Set my company's members' monthly quota",
    response_model=CloudQuotaResult,
    dependencies=[Depends(_shared_cloud_only)],
    description="Shared Octop Bot cloud only; owners and admins. Lynxce stores the quota and "
    "enforces it on every model call and cloud computer.",
)
async def put_cloud_quota(
    body: CloudQuotaBody, user: Owner, services: AccountServices
) -> CloudQuotaResult:
    updated, refused = await cloud_manage.set_quotas(
        services, user.id, body.account_ids, body.monthly_credits
    )
    if updated:
        await asyncio.to_thread(
            services.audit_repo.write,
            actor=user.username,
            action="enterprise.quota.set",
            target=None,
            payload=json.dumps({"members": updated, "monthly_credits": body.monthly_credits}),
        )
    return CloudQuotaResult(updated=updated, refused=refused)

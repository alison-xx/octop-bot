"""Octop Bot cloud: the account's enterprise plan, and where to open one."""

from fastapi import APIRouter, Response
from pydantic import Field

from octop.api.common.bot_desktop import AccountServices, Owner
from octop.infra.auth.lynxce_enterprise import EnterpriseStatus, enterprise_status
from octop.infra.desktop import bot_enterprise_offer_enabled
from octop.infra.errors import ErrorCode, OctopError

router = APIRouter(prefix="/enterprise")
PRICING_URL = "https://octop-bot.lynxce.cn/pricing.html#enterprise"


class EnterpriseDiscovery(EnterpriseStatus):
    offer: bool = Field(
        description="Invite this account to open an enterprise plan: it is not in an "
        "enterprise, or its enterprise's plan is not active."
    )
    pricing_url: str = Field(description="The enterprise plans on the Octop Bot website.")


@router.get(
    "/discover",
    summary="Tell whether my Lynxce account has an active enterprise plan",
    response_model=EnterpriseDiscovery,
    description="Octop Bot cloud only, when the operator offers enterprise plans "
    "(404 otherwise). Reads the signed-in Lynxce account's enterprise and returns only its "
    "name, the plan name, whether the plan is active and whether the account may manage it.",
)
async def discover(
    user: Owner, services: AccountServices, response: Response
) -> EnterpriseDiscovery:
    if not bot_enterprise_offer_enabled():
        raise OctopError.localized(ErrorCode.NOT_FOUND)
    response.headers["Cache-Control"] = "private, no-store"
    status = await enterprise_status(services, user.id)
    return EnterpriseDiscovery(
        **status.model_dump(),
        offer=not (status.is_enterprise and status.active),
        pricing_url=PRICING_URL,
    )

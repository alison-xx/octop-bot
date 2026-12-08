"""Private enterprise deployments: the seat license, and the cloud's enterprise-code lookup."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from octop.api.common.client_ip import resolve_client_ip
from octop.api.deps import get_server, require_permission
from octop.infra.desktop import bot_cloud_enabled
from octop.infra.enterprise.codes import LookupLimiter, format_code, lookup_code
from octop.infra.enterprise.license import (
    GRACE_DAYS,
    LicenseStatus,
    install_license,
    license_enforced,
    license_status,
)
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import User

license_router = APIRouter()
code_router = APIRouter()
_lookups = LookupLimiter()


class LicenseInfo(BaseModel):
    state: Literal["unlicensed", "invalid", "valid", "grace", "expired"] = Field(
        description="unlicensed: none installed; invalid: the stored one fails verification; "
        "grace: past its expiry date, still working; expired: past the grace period, only "
        "company managers can sign in."
    )
    seat_limit: int = Field(description="Enabled accounts allowed (3 without a license).")
    seats_used: int = Field(description="Enabled accounts now.")
    grace_days: int = Field(description="Days a license keeps working after its expiry date.")
    customer: str | None = None
    license_id: str | None = None
    kind: Literal["subscription", "perpetual", "trial"] | None = None
    issued_at: int | None = Field(default=None, description="Unix seconds.")
    expires_at: int | None = Field(default=None, description="Unix seconds; none if perpetual.")
    grace_ends_at: int | None = Field(default=None, description="Unix seconds.")


class LicenseInstall(BaseModel):
    license: str = Field(min_length=1, max_length=8192, description="The license text.")


def _info(status: LicenseStatus) -> LicenseInfo:
    found = status.license
    return LicenseInfo(
        state=status.state,
        seat_limit=status.seat_limit,
        seats_used=status.seats_used,
        grace_days=GRACE_DAYS,
        customer=found.customer if found else None,
        license_id=found.license_id if found else None,
        kind=found.kind if found else None,
        issued_at=found.issued_at if found else None,
        expires_at=found.expires_at if found else None,
        grace_ends_at=status.grace_ends_at,
    )


def _require_enforced() -> None:
    if not license_enforced():
        raise OctopError(ErrorCode.NOT_FOUND, "no license on this server")


@license_router.get(
    "/license",
    summary="Show the enterprise license and seat use",
    response_model=LicenseInfo,
    description="Private enterprise deployments only (404 elsewhere). Needs `org.overview`.",
)
async def get_license(
    user: User = Depends(require_permission("org.overview")),
    server: Any = Depends(get_server),
) -> LicenseInfo:
    _require_enforced()
    return _info(license_status(server.services))


@license_router.put(
    "/license",
    summary="Install an enterprise license",
    response_model=LicenseInfo,
    description="Verifies the signature offline and replaces the installed license. A license "
    "past its grace period is refused (400 `ENTERPRISE_LICENSE_INVALID`). Accounts above a "
    "smaller seat count keep working; new accounts wait for a free seat. Needs `org.overview`.",
)
async def put_license(
    body: LicenseInstall,
    user: User = Depends(require_permission("org.overview")),
    server: Any = Depends(get_server),
) -> LicenseInfo:
    _require_enforced()
    return _info(install_license(server.services, body.license, actor=user.username))


class EnterpriseCodeResult(BaseModel):
    code: str = Field(description="The code, formatted for display (ABCD-2345).")
    origin: str = Field(description="The company's Octop Bot server address.")
    name: str = Field(description="The company name.")


@code_router.get(
    "/enterprise/code/{code}",
    summary="Look up an enterprise code",
    response_model=EnterpriseCodeResult,
    description="Public, Octop Bot cloud only (404 elsewhere or for an unknown code). Turns the "
    "short code an employee types into the company's server address. Rate limited per client.",
)
async def get_enterprise_code(
    code: str, request: Request, response: Response, server: Any = Depends(get_server)
) -> EnterpriseCodeResult:
    if not bot_cloud_enabled():
        raise OctopError(ErrorCode.NOT_FOUND, "enterprise codes are kept by Octop Bot cloud")
    _lookups.check(resolve_client_ip(request))
    found = lookup_code(server.services.settings_repo, code)
    if found is None:
        raise OctopError(ErrorCode.NOT_FOUND, "unknown enterprise code")
    response.headers["Cache-Control"] = "no-store"
    return EnterpriseCodeResult(code=format_code(found.code), origin=found.origin, name=found.name)

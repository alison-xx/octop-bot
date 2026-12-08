"""Seat licenses for private enterprise deployments (``docs/octop-bot-enterprise-onprem.md``)."""

from octop.infra.enterprise.license.state import (
    GRACE_DAYS,
    UNLICENSED_SEATS,
    LicenseStatus,
    ensure_member_access,
    ensure_seat_available,
    install_license,
    is_license_manager,
    license_enforced,
    license_status,
    seat_taken,
)
from octop.infra.enterprise.license.token import License, LicenseError, sign_license, verify_license

__all__ = [
    "GRACE_DAYS",
    "UNLICENSED_SEATS",
    "License",
    "LicenseError",
    "LicenseStatus",
    "ensure_member_access",
    "ensure_seat_available",
    "install_license",
    "is_license_manager",
    "license_enforced",
    "license_status",
    "seat_taken",
    "sign_license",
    "verify_license",
]

"""License status and seat checks on a private enterprise deployment.

Only a private deployment (``OCTOP_BOT_ENTERPRISE=1`` without ``OCTOP_BOT_CLOUD``) needs a
license; a Lynxce-hosted company instance counts seats in Lynxce. Rules (2026-12-09):

- No license: at most ``UNLICENSED_SEATS`` enabled accounts, enough to try the deployment.
- Seats: every enabled account takes one. When they are all taken, no account can be
  created or re-enabled; existing accounts keep working, even under a smaller license.
- Expiry: a subscription or trial license keeps working ``GRACE_DAYS`` past its expiry
  date with a notice. After that only company managers (``org.overview``) can sign in,
  so they can install a new license. A perpetual license never expires.

Verification is offline: it trusts this server's clock and needs no network.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from octop.infra.desktop import bot_cloud_enabled, bot_enterprise_enabled, bot_enterprise_org_id
from octop.infra.enterprise.license.token import License, LicenseError, verify_license
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.permissions import user_has_permission

if TYPE_CHECKING:
    from octop.infra.db.services import SharedServices
    from octop.infra.users.identity import User

logger = logging.getLogger(__name__)

SETTING_KEY = "enterprise.license"
UNLICENSED_SEATS = 3
GRACE_DAYS = 30
_GRACE_SECONDS = GRACE_DAYS * 86400
# The access gate runs on every request; the license itself changes rarely.
_ACCESS_CACHE_SECONDS = 30.0

LicenseState = Literal["unlicensed", "invalid", "valid", "grace", "expired"]


def license_enforced() -> bool:
    """A private enterprise deployment, where seats come from an installed license.

    An instance bound to a Lynxce organization is hosted by Lynxce, which counts its seats.
    """
    return bot_enterprise_enabled() and not bot_cloud_enabled() and bot_enterprise_org_id() is None


@dataclass(frozen=True)
class LicenseStatus:
    state: LicenseState
    seat_limit: int
    seats_used: int
    license: License | None
    grace_ends_at: int | None

    @property
    def seats_full(self) -> bool:
        return self.seats_used >= self.seat_limit

    @property
    def members_blocked(self) -> bool:
        """Past the grace period, or the stored license no longer verifies: only company
        managers may sign in (to install a good license). Failing narrow keeps a damaged
        license from lifting the expiry block."""
        return self.state in ("expired", "invalid")


def _now(now: int | None) -> int:
    return int(time.time()) if now is None else now


def _stored_license(services: SharedServices) -> tuple[License | None, bool]:
    """The installed license, and whether a stored one failed verification."""
    text = services.settings_repo.get(SETTING_KEY)
    if not text:
        return None, False
    try:
        return verify_license(text), False
    except LicenseError as exc:
        logger.warning("Stored enterprise license is not valid: %s", exc)
        return None, True


def _state_of(found: License | None, invalid: bool, now: int) -> tuple[LicenseState, int | None]:
    if found is None:
        return ("invalid" if invalid else "unlicensed"), None
    if found.expires_at is None:
        return "valid", None
    grace_ends_at = found.expires_at + _GRACE_SECONDS
    if now < found.expires_at:
        return "valid", grace_ends_at
    if now < grace_ends_at:
        return "grace", grace_ends_at
    return "expired", grace_ends_at


def license_status(services: SharedServices, *, now: int | None = None) -> LicenseStatus:
    found, invalid = _stored_license(services)
    state, grace_ends_at = _state_of(found, invalid, _now(now))
    limit = found.seats if found is not None else UNLICENSED_SEATS
    return LicenseStatus(
        state=state,
        seat_limit=limit,
        seats_used=services.user_repo.count_active(),
        license=found,
        grace_ends_at=grace_ends_at,
    )


def install_license(
    services: SharedServices, text: str, *, actor: str | None, now: int | None = None
) -> LicenseStatus:
    """Verify and store a license. A license already past its grace period is refused."""
    try:
        found = verify_license(text)
    except LicenseError as exc:
        raise OctopError(
            ErrorCode.ENTERPRISE_LICENSE_INVALID, str(exc), details={"reason": str(exc)}
        ) from exc
    state, _ = _state_of(found, False, _now(now))
    if state == "expired":
        raise OctopError(
            ErrorCode.ENTERPRISE_LICENSE_INVALID,
            "license has expired",
            details={"reason": "expired"},
        )
    services.settings_repo.set(SETTING_KEY, "".join(text.split()))
    services.audit_repo.write(
        actor=actor,
        action="enterprise.license.install",
        target=found.license_id,
        payload=f'{{"seats": {found.seats}, "kind": "{found.kind}"}}',
    )
    _clear_access_cache()
    return license_status(services, now=now)


def ensure_seat_available(services: SharedServices, *, now: int | None = None) -> None:
    """Raise unless one more enabled account fits the license. No-op off private deployments."""
    if not license_enforced():
        return
    status = license_status(services, now=now)
    if status.seats_used == 0:
        return  # The first account sets the server up; it can then install the license.
    if status.members_blocked:
        raise OctopError(
            ErrorCode.ENTERPRISE_LICENSE_EXPIRED, "enterprise license expired or invalid"
        )
    if status.seats_full:
        raise OctopError(
            ErrorCode.ENTERPRISE_SEATS_FULL,
            "every licensed seat is taken",
            details={"used": status.seats_used, "seats": status.seat_limit},
        )


_seat_lock = threading.Lock()
_SEAT_LOCK_KEY = "octop:enterprise-seats"


@contextmanager
def seat_taken(services: SharedServices, *, now: int | None = None) -> Iterator[None]:
    """Check for a free seat, then hold it until the block that takes it ends.

    The check and the account write inside the block are one step for every server process
    and CLI run on this database: SQLite holds its write lock (``BEGIN IMMEDIATE``) and
    PostgreSQL a transaction advisory lock, so two creations cannot both see the last seat.
    """
    if not license_enforced():
        yield
        return
    # One waiter per process: a waiter holds a pooled connection, and the lock holder
    # still needs one of its own for the write.
    with _seat_lock, services.db.transaction() as conn:
        if services.db.dialect == "postgresql":
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(?, 0))", (_SEAT_LOCK_KEY,))
        ensure_seat_available(services, now=now)
        yield


_access_lock = threading.Lock()
_access_cache: tuple[float, bool] | None = None


def _clear_access_cache() -> None:
    global _access_cache
    with _access_lock:
        _access_cache = None


def _members_blocked_cached(services: SharedServices) -> bool:
    global _access_cache
    clock = time.monotonic()
    with _access_lock:
        cached = _access_cache
    if cached is not None and cached[0] > clock:
        return cached[1]
    found, invalid = _stored_license(services)
    blocked = _state_of(found, invalid, _now(None))[0] in ("expired", "invalid")
    with _access_lock:
        _access_cache = (clock + _ACCESS_CACHE_SECONDS, blocked)
    return blocked


def is_license_manager(user: User) -> bool:
    """Who keeps access after expiry to install a new license: admins and company managers."""
    return user_has_permission(user, "org.overview")


def ensure_member_access(services: SharedServices, user: User) -> None:
    """Raise for members once the license is past its grace period. No-op elsewhere."""
    if not license_enforced() or is_license_manager(user):
        return
    if _members_blocked_cached(services):
        raise OctopError(
            ErrorCode.ENTERPRISE_LICENSE_EXPIRED, "enterprise license expired or invalid"
        )

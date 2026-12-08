"""Enterprise seat licenses: offline signature checks, expiry, grace and seat limits."""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_pem_public_key

from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.repos.audit import AuditRepo
from octop.infra.db.repos.settings import SettingsRepo
from octop.infra.db.repos.users import UserRepo
from octop.infra.enterprise.license import (
    UNLICENSED_SEATS,
    LicenseError,
    ensure_member_access,
    ensure_seat_available,
    install_license,
    license_status,
    sign_license,
    verify_license,
)
from octop.infra.enterprise.license import state as license_state
from octop.infra.enterprise.license import token as license_token
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import User

DAY = 86400
KEY = Ed25519PrivateKey.generate()


def _pem(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)


def _payload(**over: Any) -> dict[str, Any]:
    now = int(time.time())
    base: dict[str, Any] = {
        "v": 1,
        "kid": "test",
        "license_id": "lic_1",
        "customer": "示例公司",
        "seats": 5,
        "kind": "subscription",
        "issued_at": now - DAY,
        "expires_at": now + 365 * DAY,
    }
    return {**base, **over}


def _issue(**over: Any) -> str:
    return sign_license(_payload(**over), KEY)


@pytest.fixture(autouse=True)
def test_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(license_token.PUBLIC_KEYS, "test", _pem(KEY))
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    monkeypatch.delenv("OCTOP_BOT_CLOUD", raising=False)
    monkeypatch.delenv("OCTOP_BOT_ENTERPRISE_ORG_ID", raising=False)
    license_state._clear_access_cache()


@pytest.fixture
def services(tmp_path: Path) -> Any:
    db = SqlitePool(tmp_path / "octop.db")
    run_migrations(db)
    return SimpleNamespace(
        settings_repo=SettingsRepo(db), user_repo=UserRepo(db), audit_repo=AuditRepo(db)
    )


def _add_users(services: Any, count: int) -> list[int]:
    start = services.user_repo.count()
    return [
        services.user_repo.create(username=f"u{start + i}", password_hash=None, role="user")
        for i in range(count)
    ]


def _member(uid: int = 2, permissions: list[str] | None = None) -> User:
    return User(
        id=uid, username=f"u{uid}", role="user", display_name=None, permissions=permissions or []
    )


def test_shipped_public_keys_are_ed25519() -> None:
    for pem in license_token.PUBLIC_KEYS.values():
        assert load_pem_public_key(pem).public_bytes(Encoding.Raw, PublicFormat.Raw)


def test_round_trip_and_whitespace_tolerant() -> None:
    token = _issue()
    wrapped = "\n".join(token[i : i + 60] for i in range(0, len(token), 60))
    found = verify_license(wrapped + "\n")
    assert (found.customer, found.seats, found.kind, found.key_id) == (
        "示例公司",
        5,
        "subscription",
        "test",
    )


@pytest.mark.parametrize(
    "mutate",
    [
        lambda t: t[:-4] + ("AAAA" if not t.endswith("AAAA") else "BBBB"),
        lambda t: t.replace("OCTOPLIC1", "OCTOPLIC2", 1),
        lambda t: t + ".x",
        lambda t: "",
    ],
)
def test_tampered_tokens_are_refused(mutate: Any) -> None:
    with pytest.raises(LicenseError):
        verify_license(mutate(_issue()))


def test_payload_changed_after_signing_is_refused() -> None:
    other = _issue(seats=5000).split(".")
    token = _issue().split(".")
    with pytest.raises(LicenseError, match="signature"):
        verify_license(".".join([token[0], other[1], token[2]]))


def test_unknown_key_and_other_signer_are_refused() -> None:
    with pytest.raises(LicenseError, match="unknown key"):
        verify_license(sign_license(_payload(kid="nope"), KEY))
    stranger = sign_license(_payload(), Ed25519PrivateKey.generate())
    with pytest.raises(LicenseError, match="signature"):
        verify_license(stranger)


@pytest.mark.parametrize(
    "over",
    [
        {"seats": 0},
        {"seats": True},
        {"kind": "forever"},
        {"kind": "perpetual"},
        {"expires_at": None},
        {"expires_at": 1, "issued_at": 2},
        {"customer": " "},
        {"v": 2},
    ],
)
def test_malformed_payloads_cannot_be_signed(over: dict[str, Any]) -> None:
    with pytest.raises(LicenseError):
        _issue(**over)


def test_unlicensed_allows_three_accounts(services: Any) -> None:
    _add_users(services, UNLICENSED_SEATS - 1)
    ensure_seat_available(services)
    _add_users(services, 1)
    status = license_status(services)
    assert (status.state, status.seat_limit, status.seats_used) == ("unlicensed", 3, 3)
    with pytest.raises(OctopError) as info:
        ensure_seat_available(services)
    assert info.value.code is ErrorCode.ENTERPRISE_SEATS_FULL
    assert info.value.details == {"used": 3, "seats": 3}


def test_first_account_always_fits(services: Any) -> None:
    services.settings_repo.set(
        "enterprise.license",
        _issue(expires_at=int(time.time()) - 90 * DAY, issued_at=int(time.time()) - 400 * DAY),
    )
    ensure_seat_available(services)


def test_license_raises_the_limit_and_disabled_accounts_free_seats(services: Any) -> None:
    uids = _add_users(services, 3)
    status = install_license(services, _issue(seats=4), actor="admin")
    assert (status.state, status.seat_limit, status.seats_used) == ("valid", 4, 3)
    ensure_seat_available(services)
    _add_users(services, 1)
    with pytest.raises(OctopError):
        ensure_seat_available(services)
    services.user_repo.set_disabled(uids[0], True)
    ensure_seat_available(services)


def test_smaller_license_keeps_existing_accounts(services: Any) -> None:
    _add_users(services, 4)
    status = install_license(services, _issue(seats=2), actor="admin")
    assert status.seats_used == 4 and status.seats_full
    ensure_member_access(services, _member())
    with pytest.raises(OctopError):
        ensure_seat_available(services)


def test_grace_then_expired(services: Any) -> None:
    now = int(time.time())
    _add_users(services, 2)
    services.settings_repo.set(
        "enterprise.license", _issue(issued_at=now - 400 * DAY, expires_at=now - 10 * DAY)
    )
    status = license_status(services)
    assert status.state == "grace" and status.grace_ends_at == now - 10 * DAY + 30 * DAY
    ensure_seat_available(services)
    ensure_member_access(services, _member())

    services.settings_repo.set(
        "enterprise.license", _issue(issued_at=now - 400 * DAY, expires_at=now - 31 * DAY)
    )
    license_state._clear_access_cache()
    assert license_status(services).state == "expired"
    with pytest.raises(OctopError) as info:
        ensure_seat_available(services)
    assert info.value.code is ErrorCode.ENTERPRISE_LICENSE_EXPIRED
    with pytest.raises(OctopError) as info:
        ensure_member_access(services, _member())
    assert info.value.code is ErrorCode.ENTERPRISE_LICENSE_EXPIRED
    # Managers keep access, so they can install a new license.
    ensure_member_access(services, User(id=1, username="admin", role="admin", display_name=None))
    ensure_member_access(services, _member(permissions=["org.overview"]))


def test_perpetual_never_expires(services: Any) -> None:
    install_license(services, _issue(kind="perpetual", expires_at=None), actor="admin")
    status = license_status(services, now=int(time.time()) + 50 * 365 * DAY)
    assert status.state == "valid" and status.grace_ends_at is None


def test_install_refuses_expired_and_invalid(services: Any) -> None:
    now = int(time.time())
    for text in [_issue(issued_at=now - 400 * DAY, expires_at=now - 31 * DAY), "garbage"]:
        with pytest.raises(OctopError) as info:
            install_license(services, text, actor="admin")
        assert info.value.code is ErrorCode.ENTERPRISE_LICENSE_INVALID
    assert services.settings_repo.get("enterprise.license") is None


def test_install_writes_audit(services: Any) -> None:
    install_license(services, _issue(), actor="admin")
    rows = services.audit_repo.query(action="enterprise.license.install")
    assert any(r.action == "enterprise.license.install" and r.target == "lic_1" for r in rows)


def test_stored_license_that_no_longer_verifies_counts_as_none(services: Any) -> None:
    services.settings_repo.set("enterprise.license", "OCTOPLIC1.e30.AAAA")
    status = license_status(services)
    assert (status.state, status.seat_limit) == ("invalid", UNLICENSED_SEATS)
    # Fails narrow: members are shut out like after expiry; managers still get in.
    assert status.members_blocked
    with pytest.raises(OctopError) as refused:
        ensure_member_access(services, _member())
    assert refused.value.code is ErrorCode.ENTERPRISE_LICENSE_EXPIRED
    ensure_member_access(services, _member(permissions=["org.overview"]))


@pytest.mark.parametrize(
    ("env", "enforced"),
    [
        ({}, False),
        ({"OCTOP_BOT_ENTERPRISE": "1", "OCTOP_BOT_CLOUD": "1"}, False),
        ({"OCTOP_BOT_ENTERPRISE": "1", "OCTOP_BOT_ENTERPRISE_ORG_ID": "org-x"}, False),
    ],
)
def test_no_checks_off_private_deployments(
    services: Any, monkeypatch: pytest.MonkeyPatch, env: dict[str, str], enforced: bool
) -> None:
    monkeypatch.delenv("OCTOP_BOT_ENTERPRISE", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    _add_users(services, 10)
    assert license_state.license_enforced() is enforced
    ensure_seat_available(services)
    ensure_member_access(services, _member())

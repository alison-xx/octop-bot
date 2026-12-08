"""An enterprise admin manages members but never mints or invites the enterprise owner."""

from __future__ import annotations

import pytest

from octop.infra.enterprise.license import state as license_state
from octop.infra.enterprise.roles import seed_enterprise_roles
from tests.support.auth import TEST_PASSWORD, bearer, login

INVITES = "/api/users/invites"


@pytest.fixture
async def org_admin(env, monkeypatch):
    client, srv, auth = env
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    # Seats are covered by test_enterprise_license_api; these tests need a fourth account.
    monkeypatch.setattr(license_state, "license_enforced", lambda: False)
    seed_enterprise_roles(srv.services.db)
    res = await client.post(
        "/api/users",
        headers=auth,
        json={"username": "oadmin", "password": TEST_PASSWORD, "role": "org_admin"},
    )
    assert res.status_code == 201, res.text
    res = await client.post(
        "/api/users",
        headers=auth,
        json={"username": "owner", "password": TEST_PASSWORD, "role": "org_owner"},
    )
    assert res.status_code == 201, res.text
    token = bearer(await login(client, username="oadmin", password=TEST_PASSWORD))
    return client, token


async def test_org_admin_cannot_create_an_owner(org_admin) -> None:
    client, oadmin = org_admin
    res = await client.post(
        "/api/users",
        headers=oadmin,
        json={
            "username": "fakeowner",
            "password": TEST_PASSWORD,
            "role": "org_owner",
            "permissions": ["users"],
        },
    )
    assert res.status_code == 403, res.text
    # A member account is still fine.
    res = await client.post(
        "/api/users",
        headers=oadmin,
        json={"username": "member", "password": TEST_PASSWORD, "role": "user"},
    )
    assert res.status_code == 201, res.text


async def test_org_admin_cannot_invite_an_owner(org_admin) -> None:
    client, oadmin = org_admin
    res = await client.post(INVITES, headers=oadmin, json={"role": "org_owner"})
    assert res.status_code == 403, res.text

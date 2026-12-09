"""Enterprise instance: team secrets over HTTP. No route ever returns a value."""

from __future__ import annotations

import os

import pytest

from octop.infra.enterprise import team_secrets
from octop.infra.enterprise.roles import ORG_ADMIN_PERMISSIONS, seed_enterprise_roles
from tests.support.auth import create_user

VALUE = "team-secret-value-5c1d"


@pytest.fixture(autouse=True)
def _clean_environment():
    yield
    with team_secrets._lock:
        for name in list(team_secrets._applied):
            os.environ.pop(name, None)
        team_secrets._applied.clear()


@pytest.fixture
async def company(env, monkeypatch):
    c, srv, auth = env
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    seed_enterprise_roles(srv.services.db)
    ops = await create_user(
        c, auth, username="ops", role="org_admin", permissions=sorted(ORG_ADMIN_PERMISSIONS)
    )
    staff = await create_user(c, auth, username="staff")
    return c, ops, staff


async def test_routes_are_hidden_elsewhere(env):
    c, _srv, auth = env
    assert (await c.get("/api/enterprise/secrets", headers=auth)).status_code == 404


async def test_managers_write_values_nobody_reads_back(company):
    c, ops, staff = company

    assert (await c.get("/api/enterprise/secrets", headers=staff)).status_code == 403
    r = await c.put("/api/enterprise/secrets/CRM_API_KEY", headers=staff, json={"value": VALUE})
    assert r.status_code == 403
    assert "CRM_API_KEY" not in os.environ

    r = await c.put("/api/enterprise/secrets/CRM_API_KEY", headers=ops, json={"value": VALUE})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "CRM_API_KEY"
    assert VALUE not in r.text
    assert os.environ["CRM_API_KEY"] == VALUE

    listed = await c.get("/api/enterprise/secrets", headers=ops)
    assert listed.status_code == 200
    assert [s["name"] for s in listed.json()] == ["CRM_API_KEY"]
    assert VALUE not in listed.text

    audit = await c.get("/api/enterprise/audit", headers=ops)
    assert "security.team_secret.set" in audit.text
    assert VALUE not in audit.text

    r = await c.put("/api/enterprise/secrets/OCTOP_HOME", headers=ops, json={"value": VALUE})
    assert r.status_code == 400
    r = await c.put("/api/enterprise/secrets/CRM_API_KEY", headers=ops, json={"value": ""})
    assert r.status_code == 422

    assert (await c.delete("/api/enterprise/secrets/CRM_API_KEY", headers=staff)).status_code == 403
    assert (await c.delete("/api/enterprise/secrets/CRM_API_KEY", headers=ops)).status_code == 204
    assert "CRM_API_KEY" not in os.environ
    assert (await c.get("/api/enterprise/secrets", headers=ops)).json() == []

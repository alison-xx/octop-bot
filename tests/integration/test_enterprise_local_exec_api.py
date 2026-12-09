"""Company limits on members' own computers over HTTP (E2b): pairing, every call, placement."""

from __future__ import annotations

import pytest

from octop.infra.cloud.devices.hub import LocalRequest
from octop.infra.enterprise.roles import ORG_ADMIN_PERMISSIONS, seed_enterprise_roles
from tests.support.auth import create_user

ORG = {"scope_type": "org"}
HOME = "/Users/sales"
DEVICE = "a" * 32


@pytest.fixture
async def company(env_with_provider, monkeypatch):
    c, srv, auth = env_with_provider
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    monkeypatch.setenv("OCTOP_BOT_WEB", "1")
    seed_enterprise_roles(srv.services.db)
    ops = await create_user(
        c, auth, username="ops", role="org_admin", permissions=sorted(ORG_ADMIN_PERMISSIONS)
    )
    sales = await create_user(c, auth, username="sales")
    r = await c.post(
        "/api/agents",
        headers=sales,
        json={
            "name": "helper",
            "config": {"providers": ["openai"], "default_model": "openai:gpt-4o"},
        },
    )
    assert r.status_code in (200, 201), r.text
    # Desktops pair with the hosted edition only.
    monkeypatch.setenv("OCTOP_BOT_CLOUD", "1")
    return c, srv, ops, sales, r.json()["agent_id"]


async def _put(c, headers, entries):
    r = await c.put(
        "/api/enterprise/policies", headers=headers, params=ORG, json={"policies": entries}
    )
    assert r.status_code == 200, r.text


async def _pair(c, headers, root: str):
    body = {"device_id": DEVICE, "label": "Office", "root": root, "home": HOME}
    return await c.post("/api/octop-bot/local-devices/ticket", headers=headers, json=body)


def _denied(r) -> bool:
    return r.status_code == 403 and r.json()["error"]["code"] == "ENTERPRISE_POLICY_DENIED"


async def test_pairing_follows_the_ceiling_and_the_folders(company):
    c, _srv, ops, sales, _agent = company
    assert (await _pair(c, sales, "/Users/sales/Anything")).status_code == 200

    await _put(c, ops, [{"key": "exec.local_ceiling", "value": "never"}])
    assert _denied(await _pair(c, sales, "/Users/sales/Work"))

    await _put(c, ops, [{"key": "exec.local_dirs", "value": ["~/Work"]}])
    assert _denied(await _pair(c, sales, "/Users/sales/Documents"))
    assert _denied(await _pair(c, sales, "/Users/sales/Work/../Documents"))
    assert (await _pair(c, sales, "/Users/sales/Work/q3")).status_code == 200

    me = (await c.get("/api/enterprise/me", headers=sales)).json()
    assert me["effective_policies"]["exec.local_dirs"] == ["~/Work"]


async def test_a_policy_change_reaches_a_connected_desktop(company):
    c, srv, ops, sales, _agent = company
    hub = srv.app_runtime.agent_registry.local_devices
    owner = (await _pair(c, sales, "/Users/sales/Documents")).json()["owner"]
    session = hub.connect(owner, DEVICE, "Office", root="/Users/sales/Documents", home=HOME)

    await _put(c, ops, [{"key": "exec.local_dirs", "value": ["~/Work"]}])
    result = await hub.request(owner, DEVICE, "Helper", LocalRequest(action="list", reason="List"))
    assert "no longer allows the folder" in result.message
    assert session.outgoing.empty() and session.pending is None

    await _put(c, ops, [{"key": "exec.local_ceiling", "value": "never"}])
    result = await hub.request(owner, DEVICE, "Helper", LocalRequest(action="list", reason="List"))
    assert "does not allow operations" in result.message
    assert session.outgoing.empty()
    hub.disconnect(session)


async def test_placement_cannot_choose_the_members_computer(company):
    c, _srv, ops, sales, agent = company
    url = f"/api/octop-bot/local-devices/placement/{agent}"
    assert (await c.put(url, headers=sales, json={"default": "local"})).status_code == 200

    await _put(c, ops, [{"key": "exec.local_ceiling", "value": "never"}])
    assert _denied(await c.put(url, headers=sales, json={"default": "local"}))
    assert _denied(await c.put(url, headers=sales, json={"default": "auto"}))
    assert (await c.put(url, headers=sales, json={"default": "cloud"})).status_code == 200


async def test_policy_folders_must_be_absolute(company):
    c, _srv, ops, _sales, _agent = company
    r = await c.put(
        "/api/enterprise/policies",
        headers=ops,
        params=ORG,
        json={"policies": [{"key": "exec.local_dirs", "value": ["Documents"]}]},
    )
    assert r.status_code == 400

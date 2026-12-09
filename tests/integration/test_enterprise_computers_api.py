"""Members' cloud computers over HTTP (E2c): who may see and reclaim them, and the policy."""

from __future__ import annotations

import pytest

from octop.api.routers import enterprise_policies
from octop.infra.cloud.computers import manager as computers
from octop.infra.cloud.computers.backend import CloudComputer
from octop.infra.enterprise.roles import ORG_ADMIN_PERMISSIONS, seed_enterprise_roles
from octop.infra.errors import OctopError
from tests.support.auth import create_user
from tests.unit.cloud.test_cloud_computers import Billing, Clock, Driver

ORG = {"scope_type": "org"}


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
    bots = []
    for name in ("one", "two"):
        r = await c.post(
            "/api/agents",
            headers=sales,
            json={
                "name": name,
                "config": {"providers": ["openai"], "default_model": "openai:gpt-4o"},
            },
        )
        assert r.status_code in (200, 201), r.text
        bots.append(r.json()["agent_id"])
    monkeypatch.setattr(computers.ComputerManager, "_start_reaper", lambda self: None)
    driver = Driver()
    manager = computers.ComputerManager(srv.services, driver, billing=Billing(), clock=Clock())
    monkeypatch.setattr(enterprise_policies, "_computer_manager", lambda _server: manager)
    uid = srv.services.user_repo.get_by_username("sales").id
    return c, srv, ops, sales, bots, manager, driver, uid


async def _put(c, headers, entries):
    r = await c.put(
        "/api/enterprise/policies", headers=headers, params=ORG, json={"policies": entries}
    )
    assert r.status_code == 200, r.text


async def test_computer_routes_are_hidden_elsewhere(env):
    c, _srv, auth = env
    assert (await c.get("/api/enterprise/computers", headers=auth)).status_code == 404


async def test_members_cannot_list_or_reclaim(company):
    c, _srv, _ops, sales, bots, *_ = company
    assert (await c.get("/api/enterprise/computers", headers=sales)).status_code == 403
    body = {"agent_ids": bots}
    r = await c.post("/api/enterprise/computers/pause", headers=sales, json=body)
    assert r.status_code == 403


async def test_admins_pause_and_delete_members_computers(company):
    c, srv, ops, _sales, bots, manager, driver, uid = company
    await _put(c, ops, [{"key": "computer.max_running", "value": 2}])
    for agent_id in bots:
        CloudComputer(manager, user_id=uid, agent_id=agent_id).execute("ls")

    listed = (await c.get("/api/enterprise/computers", headers=ops)).json()
    assert sorted((m["agent_id"], m["username"], m["state"]) for m in listed) == sorted(
        (agent_id, "sales", "running") for agent_id in bots
    )

    r = await c.post(
        "/api/enterprise/computers/pause", headers=ops, json={"agent_ids": [bots[0], "x"]}
    )
    assert r.json() == {"done": [bots[0]], "failed": ["x"]}
    assert not manager.is_running(bots[0], uid)

    r = await c.post("/api/enterprise/computers/delete", headers=ops, json={"agent_ids": [bots[1]]})
    assert r.json() == {"done": [bots[1]], "failed": []}
    assert ("stop", "ins-2") in driver.calls
    states = {
        m["agent_id"]: m["state"]
        for m in (await c.get("/api/enterprise/computers", headers=ops)).json()
    }
    assert states == {bots[0]: "paused"}

    audit = srv.services.audit_repo.query(action="enterprise.computers.delete", limit=5)
    assert len(audit) == 1 and audit[0].category == "security"


async def test_a_policy_change_stops_the_next_start(company):
    c, _srv, ops, sales, bots, manager, driver, uid = company
    computer = CloudComputer(manager, user_id=uid, agent_id=bots[0])
    computer.execute("ls")
    # One computer at a time by default.
    with pytest.raises(OctopError) as caught:
        CloudComputer(manager, user_id=uid, agent_id=bots[1]).execute("ls")
    assert caught.value.code.value == "ENTERPRISE_POLICY_DENIED"

    await _put(c, ops, [{"key": "computer.allowed", "value": False}])
    with pytest.raises(OctopError):
        computer.execute("pwd")
    manager.tick()
    assert not manager.is_running(bots[0], uid)

    me = (await c.get("/api/enterprise/me", headers=sales)).json()
    assert me["effective_policies"]["computer.allowed"] is False
    assert me["effective_policies"]["computer.max_running"] == 1

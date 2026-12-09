"""Enterprise instance: company connectors over HTTP.

Members use a company connector but never read its credentials, and distribution rules only
ever narrow who gets one.
"""

from __future__ import annotations

import pytest

from octop.api.routers.connectors import _connector_service
from octop.infra.enterprise.roles import ORG_ADMIN_PERMISSIONS, seed_enterprise_roles
from tests.support.auth import create_user, resolve_user_id

SECRET = "company-secret-token-7f3a"


@pytest.fixture
async def company(env, monkeypatch):
    c, srv, auth = env
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    # Four accounts: more than an unlicensed private deployment's seats.
    monkeypatch.setattr("octop.infra.enterprise.license.state.UNLICENSED_SEATS", 10)
    seed_enterprise_roles(srv.services.db)
    ops = await create_user(
        c, auth, username="ops", role="org_admin", permissions=sorted(ORG_ADMIN_PERMISSIONS)
    )
    staff = await create_user(c, auth, username="staff")
    other = await create_user(c, auth, username="other")
    staff_id = await resolve_user_id(c, auth, "staff")
    created = await c.post(
        "/api/connector-instances",
        headers=ops,
        json={"kind": "tencent-docs", "display_name": "公司文档", "credentials": {"token": SECRET}},
    )
    assert created.status_code == 201, created.text
    return c, srv, ops, staff, other, staff_id, created.json()


def _no_secret(response) -> None:
    assert SECRET not in response.text


async def test_routes_are_hidden_elsewhere(env):
    c, _srv, auth = env
    assert (await c.get("/api/enterprise/connectors", headers=auth)).status_code == 404


async def test_members_use_a_company_connector_without_its_credentials(company):
    c, srv, ops, staff, other, staff_id, inst = company
    instance_id = inst["instance_id"]

    listed = await c.get("/api/enterprise/connectors", headers=ops)
    assert listed.status_code == 200
    assert [m["instance_id"] for m in listed.json()["mine"]] == [instance_id]
    assert listed.json()["connectors"] == []
    assert (await c.get("/api/enterprise/connectors", headers=staff)).status_code == 403
    assert (
        await c.post("/api/enterprise/connectors", headers=staff, json={"instance_id": instance_id})
    ).status_code == 403

    adopted = await c.post(
        "/api/enterprise/connectors", headers=ops, json={"instance_id": instance_id}
    )
    assert adopted.status_code == 200, adopted.text
    assert adopted.json()["rules"] == []
    _no_secret(adopted)

    # No rule yet: nobody else sees it.
    ids = [
        r["instance_id"] for r in (await c.get("/api/connector-instances", headers=staff)).json()
    ]
    assert instance_id not in ids

    r = await c.put(
        f"/api/enterprise/connectors/{instance_id}/rules",
        headers=ops,
        json={"rules": [{"subject_type": "user", "subject_id": str(staff_id), "mode": "required"}]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["rules"][0]["mode"] == "required"

    mine = await c.get("/api/connector-instances", headers=staff)
    row = next(x for x in mine.json() if x["instance_id"] == instance_id)
    assert row["enterprise"] is True and row["has_credentials"] is True
    _no_secret(mine)
    ids = [
        r["instance_id"] for r in (await c.get("/api/connector-instances", headers=other)).json()
    ]
    assert instance_id not in ids

    # The member's turns carry it, picked or not.
    svc = _connector_service(srv)
    assert inst["mcp_server_name"] in (
        svc.merge_turn_mcp_servers(staff_id, [], apply_defaults=False) or []
    )

    # Every member-facing path to the credentials or to changing it is refused.
    base = f"/api/connector-instances/{instance_id}"
    for method, url, body in [
        ("get", base, None),
        ("patch", base, {"display_name": "mine"}),
        ("patch", base, {"credentials": {"token": "x"}}),
        ("delete", base, None),
        ("post", f"{base}/test", {}),
        ("post", f"{base}/refresh", {}),
    ]:
        kwargs = {"headers": staff}
        if body is not None:
            kwargs["json"] = body
        resp = await getattr(c, method)(url, **kwargs)
        assert resp.status_code in (403, 404), (method, url, resp.status_code)
        _no_secret(resp)

    # Its maintainer still re-authorizes it, but who gets it is the console's call.
    locked = await c.patch(base, headers=ops, json={"shared": False})
    assert locked.status_code == 403
    assert locked.json()["error"]["code"] == "ENTERPRISE_MANAGED_LOCKED"
    assert (await c.delete(base, headers=ops)).status_code == 403
    detail = await c.get(base, headers=ops)
    assert detail.status_code == 200 and detail.json()["enterprise"] is True
    _no_secret(detail)

    # Back to the maintainer: members lose it.
    released = await c.delete(f"/api/enterprise/connectors/{instance_id}", headers=ops)
    assert released.status_code == 200 and released.json()["rules"] == []
    ids = [
        r["instance_id"] for r in (await c.get("/api/connector-instances", headers=staff)).json()
    ]
    assert instance_id not in ids
    actions = {row.action for row in srv.services.audit_repo.query(limit=50)}
    assert {
        "connector.enterprise.adopt",
        "connector.enterprise.rules",
        "connector.enterprise.release",
    } <= actions


async def test_denied_narrows_a_department_rule(company):
    c, srv, ops, staff, other, staff_id, inst = company
    instance_id = inst["instance_id"]
    await c.post("/api/enterprise/connectors", headers=ops, json={"instance_id": instance_id})
    r = await c.put(
        f"/api/enterprise/connectors/{instance_id}/rules",
        headers=ops,
        json={
            "rules": [
                {"subject_type": "org", "subject_id": "", "mode": "default"},
                {"subject_type": "user", "subject_id": str(staff_id), "mode": "denied"},
            ]
        },
    )
    assert r.status_code == 200, r.text
    staff_ids = [
        x["instance_id"] for x in (await c.get("/api/connector-instances", headers=staff)).json()
    ]
    other_ids = [
        x["instance_id"] for x in (await c.get("/api/connector-instances", headers=other)).json()
    ]
    assert instance_id not in staff_ids
    assert instance_id in other_ids
    svc = _connector_service(srv)
    assert svc.merge_turn_mcp_servers(staff_id, None) is None


async def test_cannot_take_a_members_connector(company):
    c, _srv, ops, staff, _other, _staff_id, _inst = company
    theirs = await c.post(
        "/api/connector-instances",
        headers=staff,
        json={
            "kind": "tencent-docs",
            "display_name": "我的文档",
            "credentials": {"token": "personal"},
            "shared": True,
        },
    )
    assert theirs.status_code == 201
    taken = await c.post(
        "/api/enterprise/connectors",
        headers=ops,
        json={"instance_id": theirs.json()["instance_id"]},
    )
    assert taken.status_code == 404
    rules = await c.put(
        f"/api/enterprise/connectors/{theirs.json()['instance_id']}/rules",
        headers=ops,
        json={"rules": [{"subject_type": "org", "subject_id": "", "mode": "required"}]},
    )
    assert rules.status_code == 404


async def test_maintainer_change_needs_a_manager(company):
    c, _srv, ops, _staff, _other, staff_id, inst = company
    instance_id = inst["instance_id"]
    await c.post("/api/enterprise/connectors", headers=ops, json={"instance_id": instance_id})
    bad = await c.patch(
        f"/api/enterprise/connectors/{instance_id}",
        headers=ops,
        json={"maintainer_user_id": staff_id},
    )
    assert bad.status_code == 400
    paused = await c.patch(
        f"/api/enterprise/connectors/{instance_id}", headers=ops, json={"enabled": False}
    )
    assert paused.status_code == 200 and paused.json()["status"] == "disabled"


async def test_company_policies_limit_members_own_connectors(company):
    c, srv, ops, staff, _other, staff_id, inst = company
    r = await c.put(
        "/api/enterprise/policies",
        headers=ops,
        params={"scope_type": "org", "scope_id": ""},
        json={
            "policies": [
                {"key": "connectors.allowlist", "value": ["github"]},
                {"key": "connectors.custom_mcp", "value": False},
            ]
        },
    )
    assert r.status_code == 200, r.text
    bad = await c.put(
        "/api/enterprise/policies",
        headers=ops,
        params={"scope_type": "org", "scope_id": ""},
        json={"policies": [{"key": "connectors.allowlist", "value": ["no-such-connector"]}]},
    )
    assert bad.status_code == 400

    refused = await c.post(
        "/api/connector-instances",
        headers=staff,
        json={"kind": "tencent-docs", "display_name": "我的文档", "credentials": {"token": "t"}},
    )
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "ENTERPRISE_POLICY_DENIED"
    custom = await c.put(
        "/api/connectors/custom-mcp",
        headers=staff,
        json={
            "servers": {"x": {"transport": "streamable_http", "url": "https://mcp.example.com/mcp"}}
        },
    )
    assert custom.status_code == 403
    assert custom.json()["error"]["code"] == "ENTERPRISE_POLICY_DENIED"

    # The policies bind members, not company connectors: once given, staff still uses it.
    await c.post(
        "/api/enterprise/connectors", headers=ops, json={"instance_id": inst["instance_id"]}
    )
    await c.put(
        f"/api/enterprise/connectors/{inst['instance_id']}/rules",
        headers=ops,
        json={
            "rules": [{"subject_type": "user", "subject_id": str(staff_id), "mode": "available"}]
        },
    )
    svc = _connector_service(srv)
    assert inst["mcp_server_name"] in svc.list_active_mcp_server_names(staff_id)
    me = (await c.get("/api/enterprise/me", headers=staff)).json()
    assert me["effective_policies"]["connectors.allowlist"] == ["github"]

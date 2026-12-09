"""Company policies over HTTP: who may edit them, and that the server enforces them."""

from __future__ import annotations

import pytest

from octop.infra.agents.providers import own_keys
from octop.infra.enterprise import policies
from octop.infra.enterprise.roles import ORG_ADMIN_PERMISSIONS, seed_enterprise_roles
from octop.infra.errors import OctopError
from tests.support.auth import create_user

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
    return c, srv, auth, ops, sales


def _bot(name: str) -> dict:
    return {
        "name": name,
        "config": {"providers": ["openai"], "default_model": "openai:gpt-4o"},
    }


async def _put(c, headers, entries, **scope):
    return await c.put(
        "/api/enterprise/policies", headers=headers, params=scope or ORG, json={"policies": entries}
    )


async def test_policy_routes_are_hidden_elsewhere(env):
    c, _srv, auth = env
    assert (await c.get("/api/enterprise/policies/catalog", headers=auth)).status_code == 404


async def test_members_cannot_read_or_change_policies(company):
    c, _srv, _auth, _ops, sales = company
    assert (await c.get("/api/enterprise/policies/catalog", headers=sales)).status_code == 403
    assert (await c.get("/api/enterprise/policies", headers=sales, params=ORG)).status_code == 403
    r = await _put(c, sales, [{"key": "bots.self_create", "value": True}])
    assert r.status_code == 403


async def test_edit_scopes_and_preview_a_member(company):
    c, srv, _auth, ops, _sales = company
    keys = {
        item["key"]
        for item in (await c.get("/api/enterprise/policies/catalog", headers=ops)).json()
    }
    assert {"bots.self_create", "bots.max", "personal.own_keys_allowed", "data.watermark"} <= keys

    r = await _put(c, ops, [{"key": "bots.max", "value": 5, "locked": True}])
    assert r.status_code == 200, r.text
    sales_id = srv.services.user_repo.get_by_username("sales").id
    scope = {"scope_type": "user", "scope_id": str(sales_id)}
    r = await _put(c, ops, [{"key": "bots.max", "value": 2}], **scope)
    assert r.status_code == 200, r.text
    got = (await c.get("/api/enterprise/policies", headers=ops, params=scope)).json()
    assert got["policies"] == [{"key": "bots.max", "value": 2, "locked": False}]

    scopes = (await c.get("/api/enterprise/policies/scopes", headers=ops)).json()
    assert {(s["scope_type"], s["count"]) for s in scopes} == {("org", 1), ("user", 1)}

    eff = (await c.get(f"/api/enterprise/policies/effective/{sales_id}", headers=ops)).json()
    bots_max = next(p for p in eff["policies"] if p["key"] == "bots.max")
    # The org row is locked, so the member's own row cannot change it.
    assert bots_max == {
        "key": "bots.max",
        "value": 5,
        "source_type": "org",
        "source_id": "",
        "locked_by": "org:",
    }
    assert eff["applies"] is True

    bad = await _put(c, ops, [{"key": "bots.max", "value": "lots"}])
    assert bad.status_code == 400
    bad = await _put(c, ops, [], scope_type="department", scope_id="nope")
    assert bad.status_code == 400
    assert (await c.get("/api/enterprise/policies/effective/99999", headers=ops)).status_code == 404

    audit = srv.services.audit_repo.query(action="enterprise.policies.update", limit=10)
    assert len(audit) == 2 and audit[0].actor == "ops"


async def test_bot_creation_is_stopped_on_the_server(company):
    c, _srv, auth, ops, sales = company
    assert (await c.post("/api/agents", headers=sales, json=_bot("one"))).status_code in (200, 201)

    await _put(c, ops, [{"key": "bots.max", "value": 1}])
    r = await c.post("/api/agents", headers=sales, json=_bot("two"))
    assert r.json()["error"]["code"] == "AGENT_QUOTA_EXCEEDED", r.text

    await _put(c, ops, [{"key": "bots.self_create", "value": False}])
    r = await c.post("/api/agents", headers=sales, json=_bot("three"))
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "ENTERPRISE_POLICY_DENIED"

    me = (await c.get("/api/enterprise/me", headers=sales)).json()
    assert me["effective_policies"]["bots.self_create"] is False

    # The operator's admin is not bound by company policies.
    assert (await c.post("/api/agents", headers=auth, json=_bot("ops-bot"))).status_code in (
        200,
        201,
    )


async def test_own_keys_are_off_until_the_company_allows_them(company, monkeypatch):
    c, srv, _auth, ops, sales = company
    body = {"vendor": "custom", "api_key": "sk-test-0000000000", "base_url": "https://x.test"}
    r = await c.post("/api/octop-bot/model-keys", headers=sales, json=body)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "ENTERPRISE_POLICY_DENIED"
    r = await c.put("/api/octop-bot/model-keys/k1/model", headers=sales, json={"model_id": "m"})
    assert r.status_code == 403
    me = (await c.get("/api/enterprise/me", headers=sales)).json()
    assert me["effective_policies"]["personal.own_keys_allowed"] is False

    await _put(c, ops, [{"key": "personal.own_keys_allowed", "value": True}])
    r = await c.post("/api/octop-bot/model-keys", headers=sales, json=body)
    assert r.status_code != 403 or r.json()["error"]["code"] != "ENTERPRISE_POLICY_DENIED"

    # Every request on a key reads the policy: a key kept from before is refused once the
    # company turns own keys off again, and the Bot falls back to the company's models.
    services = srv.services
    uid = services.user_repo.get_by_username("sales").id
    kept = own_keys.OwnKey(
        "k1", "custom", "Mine", "https://x.test", "openai", "sk-kept-1234567", (("m", "m"),), 0
    )
    own_keys._save(services, uid, [kept])
    model = own_keys.OwnKeyModel(uid, "own:k1", "m", base_url="https://x.test")
    key_fn = model.provider(services).api_key
    assert await key_fn() == "sk-kept-1234567"  # type: ignore[operator]

    await _put(c, ops, [])
    assert policies.enforced(services.repos, uid, policies.PERSONAL_OWN_KEYS) is False
    with pytest.raises(OctopError):
        await key_fn()  # type: ignore[operator]
    from octop.infra.agents.providers import lynxce

    services.settings_repo.set(lynxce._key(uid), '{"connection": "own:k1", "model": "m"}')
    assert lynxce.account_selection(services, uid) is None

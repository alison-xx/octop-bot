"""Enterprise instance: distribution rules, their preview, and the company's default model."""

from __future__ import annotations

from typing import Any

import pytest

from octop.infra.enterprise import distribution
from octop.infra.enterprise.license import state as license_state
from octop.infra.enterprise.roles import ORG_ADMIN_PERMISSIONS, seed_enterprise_roles
from tests.support.auth import create_user, resolve_user_id

MODELS = [
    {"id": "fast", "name": "Fast", "enabled": True, "input": ["text"]},
    {"id": "smart", "name": "Smart", "enabled": True, "input": ["text"]},
]


@pytest.fixture
async def company(env, monkeypatch):
    c, srv, auth = env
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    # Seats are covered by test_enterprise_license_api; this company needs more than the
    # three accounts an unlicensed private deployment allows.
    monkeypatch.setattr(license_state, "license_enforced", lambda: False)
    seed_enterprise_roles(srv.services.db)
    r = await c.post(
        "/api/admin/providers",
        headers=auth,
        json={"name": "acme", "kind": "openai", "api_key": "k", "models": MODELS},
    )
    assert r.status_code == 201, r.text
    ops = await create_user(
        c, auth, username="ops", role="org_admin", permissions=sorted(ORG_ADMIN_PERMISSIONS)
    )
    sales = await create_user(c, auth, username="sales")
    dev = await create_user(c, auth, username="dev")
    ids = {name: await resolve_user_id(c, auth, name) for name in ("ops", "sales", "dev")}
    return c, srv, dev, ops, sales, ids


def _put(key: str, rules: list[dict[str, Any]]) -> dict[str, Any]:
    return {"resource_type": "model", "resource_key": key, "rules": rules}


async def test_distribution_routes_are_hidden_elsewhere(env):
    c, _srv, auth = env
    r = await c.get(
        "/api/enterprise/assignments",
        headers=auth,
        params={"resource_type": "model", "resource_key": "acme/fast"},
    )
    assert r.status_code == 404
    assert (await c.get("/api/enterprise/models", headers=auth)).status_code == 404


async def test_rules_need_the_type_permission_and_real_subjects(company):
    c, _srv, _dev, ops, sales, ids = company
    rule = {"subject_type": "user", "subject_id": str(ids["sales"]), "mode": "default"}
    r = await c.put("/api/enterprise/assignments", headers=sales, json=_put("acme/fast", [rule]))
    assert r.status_code == 403

    for bad in (
        {"subject_type": "department", "subject_id": "nope", "mode": "available"},
        {"subject_type": "user", "subject_id": "999999", "mode": "available"},
        {"subject_type": "role", "subject_id": "ghost", "mode": "available"},
        {"subject_type": "org", "mode": "everything"},
    ):
        r = await c.put("/api/enterprise/assignments", headers=ops, json=_put("acme/fast", [bad]))
        assert r.status_code == 400, bad
    r = await c.put(
        "/api/enterprise/assignments", headers=ops, json=_put("acme/fast", [rule, rule])
    )
    assert r.status_code == 400

    r = await c.put("/api/enterprise/assignments", headers=ops, json=_put("acme/fast", [rule]))
    assert r.status_code == 200, r.text
    got = await c.get(
        "/api/enterprise/assignments",
        headers=ops,
        params={"resource_type": "model", "resource_key": "acme/fast"},
    )
    assert got.json() == [{**rule, "include_children": True}]

    # An empty list opens the model to everyone again.
    r = await c.put("/api/enterprise/assignments", headers=ops, json=_put("acme/fast", []))
    assert r.status_code == 200 and r.json() == []


async def test_preview_and_member_view_follow_the_rules(company):
    c, srv, dev, ops, sales, ids = company
    rules = [
        {"subject_type": "role", "subject_id": "user", "mode": "available"},
        {"subject_type": "user", "subject_id": str(ids["sales"]), "mode": "required"},
        {"subject_type": "user", "subject_id": str(ids["dev"]), "mode": "denied"},
    ]
    preview = await c.post(
        "/api/enterprise/assignments/preview",
        headers=ops,
        json={"resource_type": "model", "rules": rules},
    )
    assert preview.status_code == 200, preview.text
    # ops holds org_admin, so the role rule misses it; admin is never counted.
    assert preview.json() == {
        "total": 3,
        "open": 0,
        "hidden": 2,
        "available": 0,
        "default": 0,
        "required": 1,
    }

    r = await c.put("/api/enterprise/assignments", headers=ops, json=_put("acme/smart", rules))
    assert r.status_code == 200, r.text
    models = {m["key"]: m for m in (await c.get("/api/enterprise/models", headers=ops)).json()}
    assert set(models) == {"acme/fast", "acme/smart"}
    assert len(models["acme/smart"]["rules"]) == 3 and models["acme/fast"]["rules"] == []

    mine = {m["model"]: m for m in (await c.get("/api/providers/resolved", headers=sales)).json()}
    assert mine["smart"]["enterprise_mode"] == "required"
    assert mine["fast"]["enterprise_mode"] is None
    theirs = {m["model"] for m in (await c.get("/api/providers/resolved", headers=dev)).json()}
    assert theirs == {"fast"}

    repos = srv.services.repos
    assert distribution.default_model(repos, ids["sales"]) == "acme/smart"
    assert distribution.default_model(repos, ids["dev"]) is None
    assert srv.app_runtime.agent_registry.enterprise_default_model_ref(ids["sales"]) == "acme/smart"


async def test_required_beats_default_for_the_company_model(company):
    _c, srv, _dev, _ops, _sales, ids = company
    repos = srv.services.repos
    everyone = [distribution.Rule("org", "", "default")]
    distribution.save_rules(repos, "model", "acme/fast", everyone, by=1)
    assert distribution.default_model(repos, ids["dev"]) == "acme/fast"
    mine = [distribution.Rule("user", str(ids["dev"]), "required")]
    distribution.save_rules(repos, "model", "acme/smart", mine, by=1)
    assert distribution.default_model(repos, ids["dev"]) == "acme/smart"
    assert distribution.default_model(repos, ids["sales"]) == "acme/fast"

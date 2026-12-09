"""Enterprise instance: company usage, members' monthly quotas and the member preview."""

from __future__ import annotations

from typing import Any

import pytest

from octop.infra.db.repos.org_departments import OrgDepartmentRow
from octop.infra.enterprise import directory, distribution
from octop.infra.enterprise import usage as company_usage
from octop.infra.enterprise.license import state as license_state
from octop.infra.enterprise.roles import ORG_ADMIN_PERMISSIONS, seed_enterprise_roles
from tests.support.auth import create_user, resolve_user_id

MODELS = [
    {"id": "fast", "name": "Fast", "enabled": True, "input": ["text"]},
    {"id": "smart", "name": "Smart", "enabled": True, "input": ["text"]},
    {"id": "secret", "name": "Secret", "enabled": True, "input": ["text"]},
]


@pytest.fixture
async def company(env, monkeypatch):
    c, srv, auth = env
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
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
    ids = {name: await resolve_user_id(c, auth, name) for name in ("ops", "sales")}
    srv.services.org_department_repo.replace_all(
        [OrgDepartmentRow(department_id="d-sales", parent_id=None, name="销售部", path="/d-sales/")]
    )
    srv.services.user_repo.set_directory_fields(
        ids["sales"], department_id="d-sales", employment_status="active"
    )
    return c, srv, ops, sales, ids


async def test_usage_quota_and_preview_are_hidden_elsewhere(env):
    c, _srv, auth = env
    for path in ("/api/enterprise/usage", "/api/enterprise/quota", "/api/enterprise/preview/1"):
        assert (await c.get(path, headers=auth)).status_code == 404, path
    assert (await c.get("/api/enterprise/me/quota", headers=auth)).status_code == 404


async def test_usage_groups_by_member_department_bot_and_model(company):
    c, srv, ops, sales, ids = company
    repo = srv.services.usage_repo
    repo.record(
        agent_id="bot-a",
        user_id=ids["sales"],
        input_tokens=100,
        output_tokens=50,
        model="acme:fast",
        agent_name="Sales Bot",
        username="sales",
    )
    repo.record(
        agent_id="bot-a",
        user_id=ids["sales"],
        input_tokens=10,
        output_tokens=5,
        model="acme:smart",
        agent_name="Sales Bot",
        username="sales",
        source="cron",
    )
    repo.record(
        agent_id="bot-b",
        user_id=ids["ops"],
        input_tokens=1,
        output_tokens=1,
        model="acme:fast",
        agent_name="Ops Bot",
        username="ops",
    )

    assert (await c.get("/api/enterprise/usage", headers=sales)).status_code == 403

    async def groups(group_by: str) -> dict[Any, dict[str, Any]]:
        r = await c.get(
            "/api/enterprise/usage", headers=ops, params={"group_by": group_by, "window": "today"}
        )
        assert r.status_code == 200, r.text
        return {g["key"]: g for g in r.json()["groups"]}

    by_member = await groups("member")
    assert by_member[str(ids["sales"])]["total_tokens"] == 165
    assert by_member[str(ids["sales"])]["chat_turns"] == 1
    assert by_member[str(ids["sales"])]["model_calls"] == 2
    assert by_member[str(ids["sales"])]["name"] == "sales"

    by_department = await groups("department")
    assert by_department["d-sales"]["name"] == "销售部"
    assert by_department["d-sales"]["total_tokens"] == 165
    assert by_department[None]["total_tokens"] == 2

    by_bot = await groups("bot")
    assert (by_bot["bot-a"]["name"], by_bot["bot-a"]["members"]) == ("Sales Bot", 1)

    by_model = await groups("model")
    assert by_model["acme:fast"]["total_tokens"] == 152
    assert list(by_model) == ["acme:fast", "acme:smart"]

    r = await c.get("/api/enterprise/usage", headers=ops, params={"window": "day:2026-02-30"})
    assert r.status_code == 400
    r = await c.get("/api/enterprise/usage", headers=ops, params={"group_by": "team"})
    assert r.status_code == 422


@pytest.fixture
def lynxce(monkeypatch):
    calls: list[tuple[str, str, Any]] = []
    state: dict[str, Any] = {"quota": {}}

    async def fake_request(services, user_id, method, path, json=None, **_kw):
        calls.append((method, path, json))
        if path == company_usage.MEMBER_USAGE:
            return {
                "periodStart": "2026-12-01T00:00:00.000Z",
                "members": [
                    {
                        "userId": "lx-owner",
                        "periodQuotaUnits": None,
                        "quotaUsedUnits": 0,
                        "periodUnits": 900.5,
                        "callCount": 40,
                    },
                    {
                        "userId": "lx-sales",
                        "periodQuotaUnits": 1000,
                        "quotaUsedUnits": 320.25,
                        "periodUnits": 320.25,
                        "callCount": 12,
                    },
                    {
                        "userId": "lx-new",
                        "periodQuotaUnits": 0,
                        "quotaUsedUnits": 0,
                        "periodUnits": 0,
                        "callCount": 0,
                    },
                ],
            }
        if path == directory.MY_ENTERPRISE:
            return {
                "isEnterprise": True,
                "organization": {
                    "id": "org-acme",
                    "members": [
                        {"userId": "lx-owner", "role": "owner"},
                        {"userId": "lx-sales", "role": "member"},
                        {"userId": "lx-new", "role": "member"},
                    ],
                },
            }
        if method == "PATCH":
            if "lx-owner" in path:
                raise company_usage.OctopError.localized(
                    company_usage.ErrorCode.BOT_CLOUD_REQUEST_REJECTED, status=403
                )
            return {"periodQuotaUnits": json["periodQuotaUnits"]}
        if path == company_usage.QUOTA:
            return state["quota"]
        raise AssertionError(path)

    monkeypatch.setattr(company_usage.lynxce_cloud, "request_cloud", fake_request)
    return calls, state


async def test_quota_lists_lynxce_members_and_sets_them(company, lynxce):
    c, srv, ops, sales, _ids = company
    calls, _state = lynxce
    provider_id = directory.lynxce_provider_id(srv.services)
    member = await srv.user_manager.resolve_or_create_sso_user(
        provider_id=provider_id, subject="lx-sales", claims={"name": "Sally"}
    )

    assert (await c.get("/api/enterprise/quota", headers=sales)).status_code == 403
    r = await c.get("/api/enterprise/quota", headers=ops)
    assert r.status_code == 200, r.text
    report = r.json()
    assert report["period_start"] == "2026-12-01T00:00:00.000Z"
    rows = {m["account_id"]: m for m in report["members"]}
    assert rows["lx-sales"]["user_id"] == int(member.id)
    assert (rows["lx-sales"]["monthly_credits"], rows["lx-sales"]["used_credits"]) == (
        1000.0,
        320.25,
    )
    assert rows["lx-owner"]["role"] == "owner"
    assert rows["lx-owner"]["monthly_credits"] is None
    assert rows["lx-new"]["user_id"] is None and rows["lx-new"]["monthly_credits"] == 0.0

    calls.clear()
    r = await c.put(
        "/api/enterprise/quota",
        headers=ops,
        json={"account_ids": ["lx-sales", "lx-owner", "lx-sales"], "monthly_credits": 500},
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"updated": ["lx-sales"], "refused": ["lx-owner"]}
    assert calls[0] == (
        "PATCH",
        "/api/user/enterprise/members/lx-sales/quota",
        {"periodQuotaUnits": 500.0},
    )
    rows = srv.services.audit_repo.query(action="enterprise.quota.set")
    assert len(rows) == 1

    for bad in (
        {"account_ids": [], "monthly_credits": 1},
        {"account_ids": ["lx-sales"], "monthly_credits": -1},
    ):
        assert (await c.put("/api/enterprise/quota", headers=ops, json=bad)).status_code == 422


async def test_my_quota_shows_only_a_member_limit(company, lynxce):
    c, _srv, _ops, sales, _ids = company
    _calls, state = lynxce
    state["quota"] = {"effectiveCreditsSource": "wallet", "effectiveCreditsLimit": 99999}
    assert (await c.get("/api/enterprise/me/quota", headers=sales)).json() == {
        "limited": False,
        "monthly_credits": None,
        "used_credits": None,
        "remaining_credits": None,
    }
    state["quota"] = {
        "effectiveCreditsSource": "member_period_quota",
        "effectiveCreditsLimit": 10000,
        "effectiveCreditsUsed": 3200,
        "effectiveCreditsRemaining": 6800,
    }
    assert (await c.get("/api/enterprise/me/quota", headers=sales)).json() == {
        "limited": True,
        "monthly_credits": 10000.0,
        "used_credits": 3200.0,
        "remaining_credits": 6800.0,
    }


async def test_preview_explains_each_model(company):
    c, srv, ops, sales, ids = company
    repos = srv.services.repos
    distribution.save_rules(
        repos, "model", "acme/fast", [distribution.Rule("department", "d-sales", "default")], by=1
    )
    distribution.save_rules(
        repos,
        "model",
        "acme/secret",
        [distribution.Rule("user", str(ids["ops"]), "available")],
        by=1,
    )

    assert (await c.get(f"/api/enterprise/preview/{ids['ops']}", headers=sales)).status_code == 403
    r = await c.get(f"/api/enterprise/preview/{ids['sales']}", headers=ops)
    assert r.status_code == 200, r.text
    seen = r.json()
    assert seen["member"]["username"] == "sales"
    assert seen["member"]["department_id"] == "d-sales"
    assert seen["default_model"] == "acme/fast"
    models = {m["key"]: m for m in seen["models"]}
    assert models["acme/fast"]["source"] == "rules"
    assert models["acme/fast"]["mode"] == "default" and models["acme/fast"]["visible"]
    assert models["acme/fast"]["rules"] == [
        {
            "subject_type": "department",
            "subject_id": "d-sales",
            "mode": "default",
            "include_children": True,
        }
    ]
    assert (models["acme/smart"]["source"], models["acme/smart"]["visible"]) == ("open", True)
    assert (models["acme/secret"]["source"], models["acme/secret"]["visible"]) == (
        "not_named",
        False,
    )

    # The operator's admin account is not a member of the company.
    admin_id = srv.services.user_repo.get_by_username("admin").id
    r = await c.get(f"/api/enterprise/preview/{admin_id}", headers=ops)
    assert r.status_code == 404

"""Enterprise instance: company Bot templates, the Bots made from them, locks and pushes."""

from __future__ import annotations

import asyncio
import os
from typing import Any

import pytest

from octop.infra.agents.settings.profile import parse_config_json
from octop.infra.enterprise import expert_library
from octop.infra.enterprise.license import state as license_state
from octop.infra.enterprise.roles import ORG_ADMIN_PERMISSIONS, seed_enterprise_roles
from octop.infra.errors import OctopError
from tests.support.auth import auth_header, create_user, resolve_user_id

posix_only = pytest.mark.skipif(
    os.name != "posix", reason="local_shell backend workspace file ops unsupported on Windows"
)


async def _running(client: Any, auth: dict[str, str], agent_id: str) -> dict[str, Any]:
    async with asyncio.timeout(30):
        while True:
            r = await client.get(f"/api/agents/{agent_id}", headers=auth)
            assert r.status_code == 200, r.text
            if r.json()["state"] != "starting":
                return dict(r.json())
            await asyncio.sleep(0.05)


@pytest.fixture
async def company(env_with_provider, monkeypatch):
    c, srv, auth = env_with_provider
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    # No ORG_ID: a private deployment, whose unlicensed seat limit (3) is not under test.
    monkeypatch.setattr(license_state, "license_enforced", lambda: False)
    seed_enterprise_roles(srv.services.db)
    ops = await create_user(
        c, auth, username="ops", role="org_admin", permissions=sorted(ORG_ADMIN_PERMISSIONS)
    )
    sales = await create_user(c, auth, username="sales")
    dev = await create_user(c, auth, username="dev")
    ids = {name: await resolve_user_id(c, auth, name) for name in ("ops", "sales", "dev")}
    source = await c.post("/api/agents/from-expert/default", headers=ops, json={"name": "Desk"})
    assert source.status_code == 201, source.text
    source_id = source.json()["agent_id"]
    await _running(c, ops, source_id)
    published = await c.post(
        f"/api/agents/{source_id}/publish-expert", headers=ops, json={"name": "Front desk"}
    )
    assert published.status_code == 201, published.text
    return c, srv, ops, sales, dev, ids, published.json()["id"], source_id


async def _rules(c: Any, ops: dict[str, str], expert_id: str, rules: list[dict[str, Any]]) -> None:
    r = await c.put(
        "/api/enterprise/assignments",
        headers=ops,
        json={"resource_type": "expert_template", "resource_key": expert_id, "rules": rules},
    )
    assert r.status_code == 200, r.text


async def _install(srv: Any, user_id: int) -> list[str]:
    user = srv.user_manager.get_by_id(user_id)
    return await expert_library.install_assigned(srv.services, srv.app_runtime.agent_registry, user)


async def test_template_routes_are_hidden_elsewhere(env):
    c, _srv, auth = env
    assert (await c.get("/api/enterprise/experts", headers=auth)).status_code == 404


async def test_rules_decide_who_sees_a_template(company):
    c, _srv, ops, sales, dev, ids, expert_id, _ = company
    await _rules(
        c,
        ops,
        expert_id,
        [{"subject_type": "user", "subject_id": str(ids["sales"]), "mode": "available"}],
    )
    seen = await c.get("/api/experts/published", headers=sales)
    assert [row["id"] for row in seen.json()] == [expert_id]
    assert (await c.get("/api/experts/published", headers=dev)).json() == []
    assert (await c.get(f"/api/experts/published/{expert_id}", headers=dev)).status_code == 404
    r = await c.post(
        f"/api/experts/published/{expert_id}/install", headers=dev, json={"name": "Mine"}
    )
    assert r.status_code == 404
    # The manager sees every template.
    listed = await c.get("/api/enterprise/experts", headers=ops)
    assert listed.status_code == 200, listed.text
    [item] = listed.json()
    assert item["id"] == expert_id and item["version"] == 1 and item["installed"] == 0
    assert (await c.get("/api/enterprise/experts", headers=sales)).status_code == 403


async def test_default_bots_arrive_once_and_stay_deleted(company):
    c, srv, ops, sales, _dev, ids, expert_id, _ = company
    await _rules(
        c, ops, expert_id, [{"subject_type": "role", "subject_id": "user", "mode": "default"}]
    )

    [agent_id] = await _install(srv, ids["sales"])
    assert await _install(srv, ids["sales"]) == []
    row = await _running(c, sales, agent_id)
    assert row["managed_by"] == "enterprise"
    assert row["enterprise_mode"] == "default"
    assert row["managed_template_id"] == expert_id

    r = await c.delete(f"/api/agents/{agent_id}", headers=sales)
    assert r.status_code == 204, r.text
    assert await _install(srv, ids["sales"]) == []

    # Once the company requires it, it comes back and cannot be deleted.
    await _rules(
        c, ops, expert_id, [{"subject_type": "role", "subject_id": "user", "mode": "required"}]
    )
    [again] = await _install(srv, ids["sales"])
    await _running(c, sales, again)
    r = await c.delete(f"/api/agents/{again}", headers=sales)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "ENTERPRISE_MANAGED_LOCKED"
    # Chief's delete tool is held to the same rule.
    with pytest.raises(OctopError):
        expert_library.assert_not_required(srv.services, again)


@posix_only
async def test_locked_parts_refuse_member_edits_and_take_pushes(company):
    c, srv, ops, sales, _dev, ids, expert_id, source_id = company
    await _rules(
        c,
        ops,
        expert_id,
        [{"subject_type": "user", "subject_id": str(ids["sales"]), "mode": "default"}],
    )
    [agent_id] = await _install(srv, ids["sales"])
    await _running(c, sales, agent_id)

    r = await c.put(
        f"/api/enterprise/experts/{expert_id}/locks",
        headers=ops,
        json={"locked_fields": ["persona", "skills"]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["locked_fields"] == ["persona", "skills"]
    row = (await c.get(f"/api/agents/{agent_id}", headers=sales)).json()
    assert row["locked_fields"] == ["persona", "skills"]

    def write(path: str, content: str) -> Any:
        return c.put(
            f"/api/agents/{agent_id}/workspace/file",
            headers=sales,
            params={"path": path},
            json={"content": content},
        )

    for path in ("SOUL.md", "skills/new/SKILL.md", "agents/helper.md", "./skills//new/SKILL.md"):
        r = await write(path, "member edit")
        assert r.status_code == 403, path
        assert r.json()["error"]["code"] == "ENTERPRISE_MANAGED_LOCKED"
    assert (await write("notes.md", "mine")).status_code == 200
    r = await c.patch(f"/api/agents/{agent_id}", headers=sales, json={"system_prompt": "x"})
    assert r.status_code == 403
    r = await c.patch(f"/api/agents/{agent_id}", headers=sales, json={"skill_package_ids": []})
    assert r.status_code == 403
    r = await c.patch(f"/api/agents/{agent_id}", headers=sales, json={"name": "My desk"})
    assert r.status_code == 200, r.text
    # A whole-config update keeps the Bot's own skill settings.
    before = srv.app_runtime.agent_registry.get_row(agent_id)
    r = await c.patch(
        f"/api/agents/{agent_id}",
        headers=sales,
        json={"config": {"skill_package_ids": ["other"], "skills_disabled": ["example"]}},
    )
    assert r.status_code == 200, r.text
    after = srv.app_runtime.agent_registry.get_row(agent_id)
    assert after.skill_package_ids == before.skill_package_ids
    assert "skills_disabled" not in parse_config_json(after.config_json)
    r = await c.post(f"/api/agents/{agent_id}/skills/example/disable", headers=sales)
    assert r.status_code == 403

    # A new template version reaches the Bot's locked parts on push; the member's own file stays.
    r = await c.put(
        f"/api/agents/{source_id}/workspace/file",
        headers=ops,
        params={"path": "SOUL.md"},
        json={"content": "Company voice v2"},
    )
    assert r.status_code == 200, r.text
    r = await c.post(f"/api/experts/published/{expert_id}/refresh", headers=ops)
    assert r.status_code == 200, r.text
    [item] = (await c.get("/api/enterprise/experts", headers=ops)).json()
    assert (item["version"], item["installed"], item["current"]) == (2, 1, 0)

    assert (
        await c.post(f"/api/enterprise/experts/{expert_id}/push", headers=sales)
    ).status_code == 403
    r = await c.post(f"/api/enterprise/experts/{expert_id}/push", headers=ops)
    assert r.status_code == 200, r.text
    assert r.json() == {"updated": 1, "installed": 0}
    soul = await c.get(
        f"/api/agents/{agent_id}/workspace/file", headers=sales, params={"path": "SOUL.md"}
    )
    assert "Company voice v2" in soul.text
    notes = await c.get(
        f"/api/agents/{agent_id}/workspace/file", headers=sales, params={"path": "notes.md"}
    )
    assert "mine" in notes.text
    [item] = (await c.get("/api/enterprise/experts", headers=ops)).json()
    assert item["current"] == 1


async def test_push_makes_missing_default_bots_and_unpublish_frees_them(company):
    c, srv, ops, sales, _dev, ids, expert_id, _ = company
    await _rules(
        c,
        ops,
        expert_id,
        [{"subject_type": "user", "subject_id": str(ids["sales"]), "mode": "default"}],
    )
    r = await c.post(f"/api/enterprise/experts/{expert_id}/push", headers=ops)
    assert r.status_code == 200, r.text
    assert r.json() == {"updated": 0, "installed": 1}
    [managed] = [
        row
        for row in (await c.get("/api/agents", headers=sales)).json()
        if row.get("managed_by") == "enterprise"
    ]
    await _running(c, sales, managed["agent_id"])

    r = await c.delete(f"/api/experts/published/{expert_id}", headers=ops)
    assert r.status_code == 204, r.text
    row = (await c.get(f"/api/agents/{managed['agent_id']}", headers=sales)).json()
    assert row["managed_by"] is None and row["locked_fields"] == []
    assert srv.services.org_assignment_repo.for_resource("expert_template", expert_id) == []


async def test_a_library_install_is_managed_and_a_push_keeps_to_its_template(company):
    c, srv, ops, sales, _dev, ids, expert_id, _source_id = company
    second = await c.post("/api/agents/from-expert/default", headers=ops, json={"name": "Back"})
    assert second.status_code == 201, second.text
    await _running(c, ops, second.json()["agent_id"])
    other = await c.post(
        f"/api/agents/{second.json()['agent_id']}/publish-expert",
        headers=ops,
        json={"name": "Back office"},
    )
    assert other.status_code == 201, other.text
    other_id = other.json()["id"]
    for key in (expert_id, other_id):
        await _rules(
            c,
            ops,
            key,
            [{"subject_type": "user", "subject_id": str(ids["sales"]), "mode": "default"}],
        )
    r = await c.post(f"/api/enterprise/experts/{expert_id}/push", headers=ops)
    assert r.status_code == 200, r.text
    assert r.json() == {"updated": 0, "installed": 1}
    held = {
        row.resource_key
        for row in srv.services.org_install_repo.for_resource("expert_template", expert_id)
    } | {
        row.resource_key
        for row in srv.services.org_install_repo.for_resource("expert_template", other_id)
    }
    assert held == {expert_id}

    # A member who picks the other template from the library gets a managed Bot too.
    r = await c.post(
        f"/api/experts/published/{other_id}/install", headers=sales, json={"name": "Mine"}
    )
    assert r.status_code == 201, r.text
    row = await _running(c, sales, r.json()["agent_id"])
    assert (row["managed_by"], row["managed_template_id"]) == ("enterprise", other_id)


async def test_a_password_sign_in_brings_the_bot_even_when_its_name_is_taken(company):
    c, srv, ops, sales, _dev, ids, expert_id, _ = company
    mine = await c.post(
        "/api/agents/from-expert/default", headers=sales, json={"name": "Front desk"}
    )
    assert mine.status_code == 201, mine.text
    await _rules(
        c,
        ops,
        expert_id,
        [{"subject_type": "user", "subject_id": str(ids["sales"]), "mode": "required"}],
    )
    sales = await auth_header(c, username="sales")
    async with asyncio.timeout(30):
        while True:
            rows = (await c.get("/api/agents", headers=sales)).json()
            managed = [row for row in rows if row.get("managed_by") == "enterprise"]
            if managed:
                break
            await asyncio.sleep(0.05)
    assert managed[0]["name"] == "Front desk 2"

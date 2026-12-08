"""Enterprise instance: the Lynxce directory, sign-in admission and account-manager limits."""

from __future__ import annotations

from typing import Any

import pytest

from octop.infra.enterprise import directory
from octop.infra.enterprise.roles import (
    ORG_ADMIN_PERMISSIONS,
    ORG_OWNER_PERMISSIONS,
    seed_enterprise_roles,
)
from octop.infra.errors import OctopError
from tests.support.auth import TEST_PASSWORD, create_user, resolve_user_id

ORG = "org-acme"


def _directory(members: list[dict[str, Any]], org: str = ORG) -> dict[str, Any]:
    return {
        "isEnterprise": True,
        "myRole": "owner",
        "organization": {"id": org, "name": "Acme", "members": members},
    }


DEPARTMENTS = [
    {"id": "d-root", "name": "总部", "parentId": None, "sortOrder": 0},
    {"id": "d-sales", "name": "销售部", "parentId": "d-root", "sortOrder": 1},
    {"id": "d-east", "name": "华东组", "parentId": "d-sales", "sortOrder": 0},
]


@pytest.fixture
def enterprise(env, monkeypatch):
    c, srv, auth = env
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE_ORG_ID", ORG)
    monkeypatch.setattr(directory, "_last_sync", 0.0)
    seed_enterprise_roles(srv.services.db)
    state: dict[str, Any] = {"members": [], "org": ORG}

    async def fake_request(services, user_id, method, path, **_kw):
        if path == directory.MY_ENTERPRISE:
            return _directory(state["members"], state["org"])
        if path == directory.DEPARTMENTS:
            return DEPARTMENTS
        raise AssertionError(path)

    monkeypatch.setattr(directory.lynxce_cloud, "request_cloud", fake_request)
    return c, srv, auth, state


async def _lynxce_user(srv, subject: str) -> int:
    provider_id = directory._lynxce_provider_id(srv.services)
    user = await srv.user_manager.resolve_or_create_sso_user(
        provider_id=provider_id, subject=subject, claims={"name": subject}
    )
    return int(user.id)


def _member(user_id: str, role: str = "member", department: str | None = None, **kw: Any):
    return {"userId": user_id, "role": role, "status": "active", "departmentId": department, **kw}


async def test_enterprise_routes_are_hidden_elsewhere(env):
    c, _srv, auth = env
    assert (await c.get("/api/enterprise/me", headers=auth)).status_code == 404
    assert (await c.get("/api/enterprise/departments", headers=auth)).status_code == 404


async def test_sync_mirrors_departments_roles_and_leavers(enterprise):
    c, srv, auth, state = enterprise
    owner = await _lynxce_user(srv, "lx-owner")
    seller = await _lynxce_user(srv, "lx-seller")
    leaver = await _lynxce_user(srv, "lx-leaver")
    state["members"] = [
        _member("lx-owner", "owner", "d-root"),
        _member("lx-seller", "member", "d-east"),
    ]

    # The operator is not in the company's list, so its session cannot apply one.
    refused = await c.post("/api/enterprise/directory/sync", headers=auth)
    assert refused.status_code == 403, refused.text
    assert refused.json()["error"]["code"] == "ENTERPRISE_NOT_MEMBER"
    assert not srv.services.user_repo.get(leaver).disabled

    synced = await directory.sync_now(srv.services, srv.user_manager, owner)
    assert (synced.organization_name, len(synced.departments), len(synced.members)) == (
        "Acme",
        3,
        2,
    )

    repo = srv.services.user_repo
    assert repo.get(owner).role == "org_owner"
    assert set(repo.get(owner).permissions) == set(ORG_OWNER_PERMISSIONS)
    assert repo.get(seller).role == "user"
    left = repo.get(leaver)
    assert left.disabled and left.employment_status == "left"
    admin = repo.get_by_username("admin")
    assert admin.role == "admin" and not admin.disabled

    departments = (await c.get("/api/enterprise/departments", headers=auth)).json()
    by_name = {d["name"]: d for d in departments}
    assert by_name["华东组"]["parent_id"] == by_name["销售部"]["department_id"]
    assert by_name["华东组"]["member_count"] == 1
    east = srv.services.org_department_repo.get(by_name["华东组"]["department_id"])
    assert east.ancestors_and_self() == [
        by_name["总部"]["department_id"],
        by_name["销售部"]["department_id"],
        by_name["华东组"]["department_id"],
    ]

    members = {
        m["username"]: m for m in (await c.get("/api/enterprise/members", headers=auth)).json()
    }
    assert "admin" not in members
    assert members[repo.get(seller).username]["department_id"] == by_name["华东组"]["department_id"]

    # A second sync keeps the department ids; a demoted owner falls back to "user".
    state["members"] = [_member("lx-owner", "member", "d-root"), _member("lx-seller")]
    await directory.sync_now(srv.services, srv.user_manager, seller)
    again = {d.name: d.department_id for d in srv.services.org_department_repo.list_all()}
    assert again["华东组"] == by_name["华东组"]["department_id"]
    assert repo.get(owner).role == "user"
    assert repo.get(seller).department_id is None


async def test_sign_in_admits_only_active_members_of_the_company(enterprise):
    _c, srv, _auth, state = enterprise
    member = await _lynxce_user(srv, "lx-ann")
    outsider = await _lynxce_user(srv, "lx-bob")
    state["members"] = [_member("lx-ann", "admin", "d-sales")]

    await directory.admit(srv.services, srv.user_manager, member)
    row = srv.services.user_repo.get(member)
    assert row.role == "org_admin" and set(row.permissions) == set(ORG_ADMIN_PERMISSIONS)

    with pytest.raises(OctopError) as refused:
        await directory.admit(srv.services, srv.user_manager, outsider)
    assert refused.value.code.value == "ENTERPRISE_NOT_MEMBER"
    assert srv.services.user_repo.get(outsider).disabled

    # Another company's directory is never trusted, even for a listed account.
    state["org"] = "org-other"
    with pytest.raises(OctopError):
        await directory.admit(srv.services, srv.user_manager, member)


async def test_an_empty_list_never_disables_the_company(enterprise):
    _c, srv, _auth, state = enterprise
    member = await _lynxce_user(srv, "lx-ann")
    state["members"] = []
    with pytest.raises(OctopError):
        await directory.sync_now(srv.services, srv.user_manager, member)
    assert not srv.services.user_repo.get(member).disabled


async def test_me_reports_department_and_management(enterprise):
    c, srv, auth, state = enterprise
    parsed = directory.parse_directory(_directory(state["members"]), DEPARTMENTS)
    assert parsed is not None
    await directory.apply_directory(srv.services, srv.user_manager, parsed)
    me = (await c.get("/api/enterprise/me", headers=auth)).json()
    assert me["organization_name"] == "Acme"
    assert me["manages"] is True
    plain = await create_user(c, auth, username="plain")
    mine = (await c.get("/api/enterprise/me", headers=plain)).json()
    assert mine["manages"] is False and mine["department"] is None
    assert (await c.get("/api/enterprise/members", headers=plain)).status_code == 403


async def test_org_admin_cannot_touch_accounts_above_it(enterprise):
    c, srv, auth, _state = enterprise
    org_admin = await create_user(
        c, auth, username="ops", role="org_admin", permissions=sorted(ORG_ADMIN_PERMISSIONS)
    )
    await create_user(
        c, auth, username="boss", role="org_owner", permissions=sorted(ORG_OWNER_PERMISSIONS)
    )
    await create_user(c, auth, username="staff")
    admin_id = await resolve_user_id(c, auth, "admin")
    boss_id = await resolve_user_id(c, auth, "boss")
    staff_id = await resolve_user_id(c, auth, "staff")

    reset = {"new_password": TEST_PASSWORD + "x"}
    for target in (admin_id, boss_id):
        r = await c.post(f"/api/users/{target}/reset-password", headers=org_admin, json=reset)
        assert r.status_code == 403, r.text
        assert (await c.delete(f"/api/users/{target}", headers=org_admin)).status_code == 403
        r = await c.patch(f"/api/users/{target}", headers=org_admin, json={"disabled": True})
        assert r.status_code == 403
    # Nor can it promote anyone to owner, which would hand out user_roles.
    r = await c.patch(f"/api/users/{staff_id}", headers=org_admin, json={"role": "org_owner"})
    assert r.status_code == 403
    # Ordinary members stay manageable.
    r = await c.patch(f"/api/users/{staff_id}", headers=org_admin, json={"display_name": "S"})
    assert r.status_code == 200, r.text
    r = await c.post(f"/api/users/{staff_id}/reset-password", headers=org_admin, json=reset)
    assert r.status_code == 204, r.text
    batch = await c.post(
        "/api/users/batch",
        headers=org_admin,
        json={"user_ids": [admin_id, staff_id], "action": "disable"},
    )
    results = {item["user_id"]: item for item in batch.json()["results"]}
    assert results[admin_id]["ok"] is False
    assert results[staff_id]["ok"] is True


async def test_a_left_member_stays_disabled_until_the_directory_admits_them(
    enterprise, monkeypatch
):
    from types import SimpleNamespace

    from octop.infra.cloud.bot_cloud import accounts

    _c, srv, _auth, state = enterprise
    ann = await _lynxce_user(srv, "lx-ann")
    await srv.user_manager.disable(
        srv.services.user_repo.get(ann).username, reason=directory.LEFT_REASON
    )

    async def nothing(*_a: Any, **_kw: Any) -> None:
        return None

    for name in ("keep_session", "forget_session", "discard_session"):
        monkeypatch.setattr(accounts.lynxce_cloud, name, nothing)
    monkeypatch.setattr(accounts, "ensure_model_key", nothing)
    monkeypatch.setattr(accounts, "ensure_media_scopes", nothing)
    session = SimpleNamespace(account_id="lx-ann", display_name="Ann", binding=None)

    async def unreachable(*_a: Any, **_kw: Any) -> Any:
        raise RuntimeError("Lynxce is down")

    monkeypatch.setattr(directory, "read_directory", unreachable)
    with pytest.raises(RuntimeError):
        await accounts.provision(srv.services, srv.user_manager, session)
    assert srv.services.user_repo.get(ann).disabled
    assert srv.user_manager.disabled_reason(ann) == directory.LEFT_REASON

    monkeypatch.undo()
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE_ORG_ID", ORG)
    monkeypatch.setattr(directory, "_last_sync", 0.0)

    async def listed(services, user_id, method, path, **_kw):
        return _directory(state["members"]) if path == directory.MY_ENTERPRISE else DEPARTMENTS

    monkeypatch.setattr(directory.lynxce_cloud, "request_cloud", listed)
    for name in ("keep_session", "forget_session", "discard_session"):
        monkeypatch.setattr(accounts.lynxce_cloud, name, nothing)
    monkeypatch.setattr(accounts, "ensure_model_key", nothing)
    monkeypatch.setattr(accounts, "ensure_media_scopes", nothing)
    state["members"] = [_member("lx-ann")]
    user = await accounts.provision(srv.services, srv.user_manager, session)
    assert user.id == ann and not srv.services.user_repo.get(ann).disabled


async def test_a_failed_sign_in_never_undoes_a_concurrent_admission(enterprise, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from octop.infra.cloud.bot_cloud import accounts

    _c, srv, _auth, state = enterprise
    ann = await _lynxce_user(srv, "lx-ann")
    await srv.user_manager.disable(
        srv.services.user_repo.get(ann).username, reason=directory.LEFT_REASON
    )
    state["members"] = [_member("lx-ann")]

    async def nothing(*_a: Any, **_kw: Any) -> None:
        return None

    for name in ("keep_session", "forget_session", "discard_session"):
        monkeypatch.setattr(accounts.lynxce_cloud, name, nothing)
    monkeypatch.setattr(accounts, "ensure_model_key", nothing)
    monkeypatch.setattr(accounts, "ensure_media_scopes", nothing)

    first_reading, release_first = asyncio.Event(), asyncio.Event()
    calls = 0
    real_read = directory.read_directory

    async def read(services, user_id):
        nonlocal calls
        calls += 1
        if calls == 1:
            first_reading.set()
            await release_first.wait()
            raise RuntimeError("Lynxce is down")
        return await real_read(services, user_id)

    monkeypatch.setattr(directory, "read_directory", read)
    session = SimpleNamespace(account_id="lx-ann", display_name="Ann", binding=None)
    failing = asyncio.create_task(accounts.provision(srv.services, srv.user_manager, session))
    await first_reading.wait()
    admitted = asyncio.create_task(accounts.provision(srv.services, srv.user_manager, session))
    await asyncio.sleep(0.2)
    release_first.set()
    with pytest.raises(RuntimeError):
        await failing
    user = await admitted
    assert user.id == ann and not srv.services.user_repo.get(ann).disabled

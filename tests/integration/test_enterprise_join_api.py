"""Enterprise instance with a local directory: invite links, waiting accounts, approval."""

from __future__ import annotations

import pytest

from octop.infra.db.repos.org_departments import OrgDepartmentRow
from octop.infra.enterprise import directory
from octop.infra.enterprise.roles import ORG_ADMIN_PERMISSIONS, seed_enterprise_roles
from tests.support.auth import TEST_PASSWORD, create_user


@pytest.fixture
async def company(env, monkeypatch):
    c, srv, auth = env
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    monkeypatch.delenv("OCTOP_BOT_ENTERPRISE_ORG_ID", raising=False)
    seed_enterprise_roles(srv.services.db)
    srv.services.org_department_repo.replace_all(
        [OrgDepartmentRow(department_id="d_sales", parent_id=None, name="Sales", path="/d_sales/")]
    )
    ops = await create_user(
        c, auth, username="ops", role="org_admin", permissions=sorted(ORG_ADMIN_PERMISSIONS)
    )
    member = await create_user(c, auth, username="member")
    return c, srv, auth, ops, member


async def _join(c, code: str, username: str) -> dict:
    r = await c.post(
        "/api/auth/invite/redeem",
        json={"code": code, "username": username, "password": TEST_PASSWORD},
    )
    assert r.status_code == 200, r.text
    return r.json()


async def _can_sign_in(c, username: str) -> bool:
    r = await c.post("/api/auth/login", json={"username": username, "password": TEST_PASSWORD})
    return r.status_code == 200


async def test_link_waits_for_approval(company):
    c, srv, _auth, ops, member = company
    body = {"require_approval": True, "department_id": "d_sales", "max_uses": 5}
    assert (await c.post("/api/enterprise/invites", headers=member, json=body)).status_code == 403
    r = await c.post("/api/enterprise/invites", headers=ops, json=body)
    assert r.status_code == 201, r.text
    link = r.json()
    assert link["url"].endswith(f"/join?code={link['code']}") and link["require_approval"]

    check = await c.post("/api/auth/invite/validate", json={"code": link["code"]})
    assert check.json()["require_approval"] is True

    assert await _join(c, link["code"], "newbie") == {"status": "pending"}
    assert not await _can_sign_in(c, "newbie")

    row = srv.services.user_repo.get_by_username("newbie")
    assert row.disabled and row.employment_status == "pending"

    waiting = (await c.get("/api/enterprise/join-requests", headers=ops)).json()
    assert [w["username"] for w in waiting] == ["newbie"]
    assert waiting[0]["department_id"] == "d_sales"
    assert (await c.get("/api/enterprise/join-requests", headers=member)).status_code == 403

    # Approval takes a seat: with all three taken it is refused and the account keeps waiting.
    r = await c.post(f"/api/enterprise/join-requests/{row.id}/approve", headers=ops)
    assert r.status_code == 403 and "ENTERPRISE_SEATS_FULL" in r.text
    assert srv.services.user_repo.get_by_username("newbie").employment_status == "pending"
    await srv.user_manager.disable("member")

    r = await c.post(f"/api/enterprise/join-requests/{row.id}/approve", headers=ops)
    assert r.status_code == 200, r.text
    assert await _can_sign_in(c, "newbie")
    row = srv.services.user_repo.get_by_username("newbie")
    assert not row.disabled and row.employment_status == "active"
    assert row.department_id == "d_sales"
    assert (await c.get("/api/enterprise/join-requests", headers=ops)).json() == []
    again = await c.post(f"/api/enterprise/join-requests/{row.id}/approve", headers=ops)
    assert again.status_code == 404

    # A waiting account takes no seat, so more people can apply than seats are free.
    # Reject deletes the waiting account.
    assert await _join(c, link["code"], "nope") == {"status": "pending"}
    nope = srv.services.user_repo.get_by_username("nope")
    r = await c.post(f"/api/enterprise/join-requests/{nope.id}/reject", headers=ops)
    assert r.status_code == 204
    assert srv.services.user_repo.get_by_username("nope") is None

    audit = (
        await c.get("/api/enterprise/audit", headers=ops, params={"category": "members"})
    ).json()["items"]
    actions = {i["action"] for i in audit}
    assert {"invite.create", "invite.redeem", "user.join_approve", "user.join_reject"} <= actions


async def test_directory_refresh_leaves_waiting_accounts_alone(company):
    c, srv, _auth, ops, _member = company
    r = await c.post("/api/enterprise/invites", headers=ops, json={"require_approval": True})
    assert await _join(c, r.json()["code"], "newbie") == {"status": "pending"}
    await directory.apply_directory(
        srv.services,
        srv.user_manager,
        directory.Directory(
            organization_id="o", organization_name="Acme", members={}, departments=[]
        ),
    )
    row = srv.services.user_repo.get_by_username("newbie")
    assert row.disabled and row.employment_status == "pending"
    assert not await _can_sign_in(c, "newbie")


async def test_open_link_lets_people_straight_in(company):
    c, srv, _auth, ops, _member = company
    # Without a license a private deployment has three seats, all taken here: free one.
    await srv.user_manager.disable("member")
    r = await c.post("/api/enterprise/invites", headers=ops, json={"require_approval": False})
    joined = await _join(c, r.json()["code"], "walkin")
    assert "access_token" in joined


async def test_roles_an_admin_may_not_grant(company):
    c, _srv, _auth, ops, _member = company
    for role in ("admin", "org_owner"):
        r = await c.post("/api/enterprise/invites", headers=ops, json={"role": role})
        assert r.status_code == 403, role
    r = await c.post("/api/enterprise/invites", headers=ops, json={"department_id": "ghost"})
    assert r.status_code == 404


async def test_not_on_a_lynxce_hosted_instance(company, monkeypatch):
    c, _srv, _auth, ops, _member = company
    r = await c.post("/api/enterprise/invites", headers=ops, json={"require_approval": True})
    code = r.json()["code"]
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE_ORG_ID", "org_1")
    assert (await c.get("/api/enterprise/invites", headers=ops)).status_code == 404
    assert (await c.get("/api/enterprise/join-requests", headers=ops)).status_code == 404
    r = await c.post(
        "/api/auth/invite/redeem",
        json={"code": code, "username": "late", "password": TEST_PASSWORD},
    )
    assert r.status_code == 410


async def test_links_are_shown_only_to_people_who_may_grant_their_role(company):
    c, _srv, auth, ops, _member = company
    r = await c.post("/api/users/invites", headers=auth, json={"role": "admin", "max_uses": 1})
    assert r.status_code == 201, r.text
    admin_link = r.json()
    mine = await c.post("/api/enterprise/invites", headers=ops, json={"require_approval": True})
    assert mine.status_code == 201

    codes = {link["code"] for link in (await c.get("/api/enterprise/invites", headers=ops)).json()}
    assert mine.json()["code"] in codes and admin_link["code"] not in codes
    stop = await c.post(f"/api/enterprise/invites/{admin_link['id']}/disable", headers=ops)
    assert stop.status_code == 404

    every = (await c.get("/api/enterprise/invites", headers=auth)).json()
    assert admin_link["code"] in {link["code"] for link in every}


async def test_enabling_a_waiting_account_elsewhere_lets_it_in(company):
    c, srv, _auth, ops, _member = company
    r = await c.post("/api/enterprise/invites", headers=ops, json={"require_approval": True})
    assert await _join(c, r.json()["code"], "newbie") == {"status": "pending"}
    await srv.user_manager.disable("member")  # free a seat
    await srv.user_manager.enable("newbie")  # e.g. the users page's enable switch

    row = srv.services.user_repo.get_by_username("newbie")
    assert not row.disabled and row.employment_status == "active"
    assert (await c.get("/api/enterprise/join-requests", headers=ops)).json() == []
    reject = await c.post(f"/api/enterprise/join-requests/{row.id}/reject", headers=ops)
    assert reject.status_code == 404
    assert srv.services.user_repo.get_by_username("newbie") is not None

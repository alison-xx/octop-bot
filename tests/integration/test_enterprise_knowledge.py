"""Enterprise instance: company knowledge bases over HTTP (readers, editors, cite-only)."""

from __future__ import annotations

import pytest

from octop.infra.enterprise.roles import ORG_ADMIN_PERMISSIONS, seed_enterprise_roles
from tests.support.auth import create_user, resolve_user_id


@pytest.fixture
async def company(env, monkeypatch):
    c, srv, auth = env
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    seed_enterprise_roles(srv.services.db)
    ops = await create_user(
        c, auth, username="ops", role="org_admin", permissions=sorted(ORG_ADMIN_PERMISSIONS)
    )
    staff = await create_user(c, auth, username="staff")
    staff_id = await resolve_user_id(c, auth, "staff")
    admin_id = await resolve_user_id(c, auth, "admin")
    base = srv.services.knowledge_repo.create_base(
        owner_user_id=admin_id, name="Handbook", shared=True
    )
    return c, srv, ops, staff, staff_id, base


async def test_routes_are_hidden_elsewhere(env):
    c, _srv, auth = env
    assert (await c.get("/api/enterprise/knowledge", headers=auth)).status_code == 404


async def test_managers_grant_editors_and_switch_to_cite_only(company):
    c, srv, ops, staff, staff_id, base = company
    listed = (await c.get("/api/enterprise/knowledge", headers=ops)).json()
    assert [b["id"] for b in listed] == [base.id]
    assert (await c.get("/api/enterprise/knowledge", headers=staff)).status_code == 403

    mine = {b["id"]: b for b in (await c.get("/api/knowledge-bases", headers=staff)).json()}
    assert mine[base.id]["my_access"] == "read"

    # Reading staff may open the original until the base turns cite-only.
    file_url = f"/api/knowledge-bases/{base.id}/documents/nope/file"
    assert (await c.get(file_url, headers=staff)).status_code == 404
    r = await c.put(
        f"/api/enterprise/knowledge/{base.id}/file-access",
        headers=ops,
        json={"member_file_access": "cite_only"},
    )
    assert r.status_code == 200 and r.json()["member_file_access"] == "cite_only"
    refused = await c.get(file_url, headers=staff)
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "KNOWLEDGE_CITE_ONLY"

    # An editor is not held to cite-only, and sees its access in the base list.
    r = await c.put(
        f"/api/enterprise/knowledge/{base.id}/grants",
        headers=ops,
        json={
            "grants": [{"subject_type": "user", "subject_id": str(staff_id), "permission": "edit"}]
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["grants"][0]["permission"] == "edit"
    mine = {b["id"]: b for b in (await c.get("/api/knowledge-bases", headers=staff)).json()}
    assert mine[base.id]["my_access"] == "edit"
    assert (await c.get(file_url, headers=staff)).status_code == 404

    # Editing documents is not managing the base.
    r = await c.patch(f"/api/knowledge-bases/{base.id}", headers=staff, json={"name": "Mine"})
    assert r.status_code == 403
    actions = {row.action for row in srv.services.audit_repo.query(limit=20)}
    assert {"enterprise.knowledge.grants", "enterprise.knowledge.file_access"} <= actions


async def test_private_bases_are_not_the_companys(company):
    c, srv, ops, _staff, staff_id, _base = company
    private = srv.services.knowledge_repo.create_base(owner_user_id=staff_id, name="Notes")
    r = await c.put(
        f"/api/enterprise/knowledge/{private.id}/file-access",
        headers=ops,
        json={"member_file_access": "cite_only"},
    )
    assert r.status_code == 404
    r = await c.put(
        f"/api/enterprise/knowledge/{private.id}/grants",
        headers=ops,
        json={"grants": [{"subject_type": "org", "subject_id": "", "permission": "manage"}]},
    )
    assert r.status_code == 404

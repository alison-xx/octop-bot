"""Invites that need approval: the waiting account they create, on SQLite and PostgreSQL."""

from __future__ import annotations

from octop.infra.db.repos.invites import PENDING, invite_status_payload
from octop.infra.db.repos.org_departments import OrgDepartmentRow
from octop.infra.db.services import RepoBundle


def test_an_approval_invite_creates_a_waiting_account(repos: RepoBundle) -> None:
    repos.org_department_repo.replace_all(
        [
            OrgDepartmentRow(
                department_id="d_sales",
                parent_id=None,
                name="Sales",
                path="/d_sales/",
                external_id="1",
            )
        ]
    )
    admin = repos.user_repo.create(username="ops", password_hash="x", role="admin")
    waiting = repos.invite_repo.create(
        code="wait1",
        created_by=admin,
        expires_at=2**40,
        max_uses=5,
        require_approval=True,
        department_id="d_sales",
    )
    open_link = repos.invite_repo.create(code="open1", created_by=admin, expires_at=2**40)
    assert waiting.require_approval and waiting.department_id == "d_sales"
    assert not open_link.require_approval and open_link.department_id is None
    payload = invite_status_payload(repos.invite_repo.get(waiting.id))
    assert payload["require_approval"] is True and payload["department_id"] == "d_sales"

    uid, _ = repos.invite_repo.redeem_creating_user(
        code="wait1", username="newbie", password_hash="x", display_name=None, locale="zh"
    )
    row = repos.user_repo.get(uid)
    assert row.disabled and row.employment_status == PENDING
    assert row.department_id == "d_sales"

    uid, _ = repos.invite_repo.redeem_creating_user(
        code="open1", username="walkin", password_hash="x", display_name=None, locale="zh"
    )
    row = repos.user_repo.get(uid)
    assert not row.disabled and row.employment_status == "active"

"""Company connectors: who sees them, what joins a turn, and handing them over.

Runs on SQLite and, with ``OCTOP_TEST_DATABASE_URL``, on PostgreSQL (``repos`` fixture).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from octop.config import OctopConfig
from octop.infra.connectors.service import ConnectorService
from octop.infra.db.repos._base import now_ts
from octop.infra.db.services import RepoBundle
from octop.infra.enterprise import connectors as company
from octop.infra.enterprise.directory import department_rows
from octop.infra.errors import OctopError
from octop.infra.users.identity import User


def _member(repos: RepoBundle, name: str, department_id: str | None = None) -> int:
    user_id = repos.user_repo.create(username=name, role="user")
    if department_id is not None:
        repos.user_repo.set_directory_fields(
            user_id, department_id=department_id, employment_status="active"
        )
    return user_id


def _departments(repos: RepoBundle) -> dict[str, str]:
    rows = department_rows(
        [{"id": "sales", "name": "Sales"}, {"id": "east", "name": "East", "parentId": "sales"}],
        {},
    )
    repos.org_department_repo.replace_all(rows)
    return {str(row.external_id): row.department_id for row in rows}


def _connector(repos: RepoBundle, owner: int, name: str, *, shared: bool = False) -> Any:
    instance_id = f"inst_{name}"
    repos.connector_repo.create(
        instance_id=instance_id,
        user_id=owner,
        kind="tencent-docs",
        display_name=name,
        mcp_server_name=f"tencent-docs__{name}",
        shared=shared,
    )
    repos.connector_repo.upsert_credentials(instance_id=instance_id, blob=b"sealed")
    return repos.connector_repo.get(instance_id)


def _rule(repos: RepoBundle, key: str, subject_type: str, subject_id: str, mode: str) -> None:
    with repos.db.transaction() as conn:
        conn.execute(
            "INSERT INTO org_assignments(resource_type, resource_key, subject_type, subject_id,"
            " mode, include_children, created_by, created_at)"
            " VALUES ('connector', ?, ?, ?, ?, 1, 1, ?)",
            (key, subject_type, subject_id, mode, now_ts()),
        )


def _user(repos: RepoBundle, user_id: int) -> User:
    row = repos.user_repo.get(user_id)
    assert row is not None
    return User(
        id=row.id,
        username=row.username,
        role=str(row.role),
        display_name=row.display_name,
        permissions=list(row.permissions),
    )


def _services(repos: RepoBundle) -> Any:
    return SimpleNamespace(repos=repos, audit_repo=repos.audit_repo)


def _svc(repos: RepoBundle) -> ConnectorService:
    return ConnectorService(
        repo=repos.connector_repo,
        secret_repo=repos.secret_repo,
        settings_repo=repos.settings_repo,
        config=OctopConfig(),
    )


def _visible(repos: RepoBundle, user_id: int) -> set[str]:
    return {row.instance_id for row in repos.connector_repo.list_visible(user_id)}


def test_company_connector_is_hidden_until_a_rule_gives_it(repos: RepoBundle) -> None:
    depts = _departments(repos)
    ops = _member(repos, "ops")
    east = _member(repos, "east_staff", depts["east"])
    other = _member(repos, "other")
    row = _connector(repos, ops, "docs")
    company.adopt(_services(repos), _user(repos, ops), row.instance_id)

    # No positive rule: only the maintainer sees it (a member's shared one would be open).
    assert row.instance_id in _visible(repos, ops)
    assert row.instance_id not in _visible(repos, east)
    assert row.instance_id not in _visible(repos, other)

    # Only denied rows: still hidden, never opened up.
    _rule(repos, row.instance_id, "user", str(other), "denied")
    assert row.instance_id not in _visible(repos, other)
    assert row.instance_id not in _visible(repos, east)

    # A department rule reaches its sub-departments; denied still wins for one member.
    _rule(repos, row.instance_id, "department", depts["sales"], "available")
    assert row.instance_id in _visible(repos, east)
    assert row.instance_id not in _visible(repos, other)
    _rule(repos, row.instance_id, "user", str(east), "denied")
    assert row.instance_id not in _visible(repos, east)


def test_default_and_required_join_turns(repos: RepoBundle) -> None:
    ops = _member(repos, "ops")
    staff = _member(repos, "staff")
    svc = _svc(repos)
    default = _connector(repos, ops, "wiki")
    required = _connector(repos, ops, "crm")
    available = _connector(repos, ops, "mail")
    for row in (default, required, available):
        company.adopt(_services(repos), _user(repos, ops), row.instance_id)
    _rule(repos, default.instance_id, "org", "", "default")
    _rule(repos, required.instance_id, "user", str(staff), "required")
    _rule(repos, available.instance_id, "org", "", "available")

    assert svc.company_turn_modes(staff) == {
        default.mcp_server_name: "default",
        required.mcp_server_name: "required",
    }
    # No pick of their own: both attach. Their own picks: only the required one is added.
    assert set(svc.merge_turn_mcp_servers(staff, None) or []) == {
        default.mcp_server_name,
        required.mcp_server_name,
    }
    assert svc.merge_turn_mcp_servers(staff, [available.mcp_server_name], apply_defaults=False) == [
        available.mcp_server_name,
        required.mcp_server_name,
    ]
    # Octop Bot turns: every Bot of theirs carries what the company attaches.
    names = svc.list_agent_mcp_server_names(staff, "agent_x")
    assert set(names) == {default.mcp_server_name, required.mcp_server_name}

    # Paused for everyone: nothing joins.
    company.set_enabled(_services(repos), _user(repos, ops), required.instance_id, False)
    assert required.mcp_server_name not in (svc.merge_turn_mcp_servers(staff, None) or [])


def test_rules_never_push_a_members_own_connector(repos: RepoBundle) -> None:
    owner = _member(repos, "owner")
    staff = _member(repos, "staff")
    shared = _connector(repos, owner, "personal", shared=True)
    _rule(repos, shared.instance_id, "org", "", "required")
    svc = _svc(repos)
    # Visible as before (an org rule matches everyone), but nothing attaches it to turns.
    assert shared.instance_id in _visible(repos, staff)
    assert svc.company_turn_modes(staff) == {}
    assert svc.merge_turn_mcp_servers(staff, None) is None


def test_only_your_own_connector_can_be_handed_over(repos: RepoBundle) -> None:
    ops = _member(repos, "ops")
    staff = _member(repos, "staff")
    theirs = _connector(repos, staff, "theirs")
    with pytest.raises(OctopError):
        company.adopt(_services(repos), _user(repos, ops), theirs.instance_id)
    assert repos.connector_repo.get(theirs.instance_id).org_owned is False  # type: ignore[union-attr]


def test_release_gives_it_back_and_drops_rules(repos: RepoBundle) -> None:
    ops = _member(repos, "ops")
    staff = _member(repos, "staff")
    row = _connector(repos, ops, "docs")
    company.adopt(_services(repos), _user(repos, ops), row.instance_id)
    _rule(repos, row.instance_id, "org", "", "required")
    assert row.instance_id in _visible(repos, staff)

    released = company.release(_services(repos), _user(repos, ops), row.instance_id)
    assert released.org_owned is False and released.shared is False
    assert repos.org_assignment_repo.for_resource("connector", row.instance_id) == []
    assert row.instance_id not in _visible(repos, staff)
    assert row.instance_id in _visible(repos, ops)
    actions = [r.action for r in repos.audit_repo.query(limit=10)]
    assert "connector.enterprise.adopt" in actions and "connector.enterprise.release" in actions


def test_maintainer_must_hold_org_connectors(repos: RepoBundle) -> None:
    ops = _member(repos, "ops")
    staff = _member(repos, "staff")
    ops2 = repos.user_repo.create(username="ops2", role="user", permissions=["org.connectors"])
    row = _connector(repos, ops, "docs")
    services = _services(repos)
    company.adopt(services, _user(repos, ops), row.instance_id)
    with pytest.raises(OctopError):
        company.set_maintainer(services, _user(repos, ops), row.instance_id, staff)
    moved = company.set_maintainer(services, _user(repos, ops), row.instance_id, ops2)
    assert moved.user_id == ops2 and moved.org_owned is True
    # A member's private connector is not the company's to reassign.
    private = _connector(repos, staff, "private")
    with pytest.raises(OctopError):
        company.set_maintainer(services, _user(repos, ops), private.instance_id, ops2)


def test_member_preview_lists_company_connectors(repos: RepoBundle) -> None:
    from octop.infra.enterprise.preview import preview  # noqa: PLC0415

    depts = _departments(repos)
    ops = _member(repos, "ops")
    east = _member(repos, "east_staff", depts["east"])
    other = _member(repos, "other")
    given = _connector(repos, ops, "wiki")
    idle = _connector(repos, ops, "crm")
    _connector(repos, ops, "private")
    for row in (given, idle):
        company.adopt(_services(repos), _user(repos, ops), row.instance_id)
    _rule(repos, given.instance_id, "department", depts["sales"], "default")

    seen = {i.key: i for i in preview(repos, east).connectors}
    assert set(seen) == {given.instance_id, idle.instance_id}
    assert (seen[given.instance_id].visible, seen[given.instance_id].mode) == (True, "default")
    assert (seen[idle.instance_id].visible, seen[idle.instance_id].source) == (False, "unassigned")
    assert {i.key: i.source for i in preview(repos, other).connectors}[given.instance_id] == (
        "not_named"
    )

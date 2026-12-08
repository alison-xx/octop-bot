"""``org_assignments`` resolver: Python and SQL agree for every resource type."""

from __future__ import annotations

from pathlib import Path

import pytest

from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.repos._base import now_ts
from octop.infra.db.services import RepoBundle
from octop.infra.enterprise.assignments import (
    MODE_AVAILABLE,
    MODE_DEFAULT,
    MODE_DENIED,
    MODE_REQUIRED,
    SUBJECT_GROUP,
    SUBJECT_ORG,
    SUBJECT_ROLE,
    SUBJECT_USER,
    Viewer,
    effective_mode,
    viewer_for,
)
from octop.infra.users.groups import RESOURCE_TYPES, GroupAccess, group_visibility_sql

KEY = "res-1"
OTHER = "res-2"


@pytest.fixture
def repos(tmp_path: Path) -> RepoBundle:
    pool = SqlitePool(tmp_path / "octop.db")
    run_migrations(pool)
    return RepoBundle.from_pool(pool)


def _user(repos: RepoBundle, name: str, role: str = "user") -> int:
    return repos.user_repo.create(username=name, role=role)


def _assign(
    repos: RepoBundle, rtype: str, key: str, subject_type: str, subject_id: str, mode: str
) -> None:
    with repos.db.transaction() as conn:
        conn.execute(
            "INSERT INTO org_assignments(resource_type, resource_key, subject_type,"
            " subject_id, mode, include_children, created_at) VALUES (?, ?, ?, ?, ?, 1, ?)",
            (rtype, key, subject_type, subject_id, mode, now_ts()),
        )


def _sql_sees(repos: RepoBundle, rtype: str, key: str, user_id: int) -> bool:
    # ``key`` is a fixed test literal, never request data.
    clause = group_visibility_sql(rtype, f"'{key}'")
    with repos.db.connect() as conn:
        return conn.execute(f"SELECT 1 WHERE {clause}", (user_id,)).fetchone() is not None


def _sees(repos: RepoBundle, rtype: str, key: str, user_id: int) -> bool:
    """Ask every path the routers use, and require that they agree."""
    access = GroupAccess(repos)
    one = access.allows(
        user_id=user_id, is_admin=False, resource_type=rtype, resource_key=key, is_owner=False
    )
    kept = access.filter_rows(
        [key],
        user_id=user_id,
        is_admin=False,
        resource_type=rtype,
        key_of=lambda k: k,
        is_owner=lambda _k: False,
    )
    sql = _sql_sees(repos, rtype, key, user_id)
    assert one == bool(kept) == sql, (rtype, key, one, kept, sql)
    return one


@pytest.mark.parametrize("rtype", sorted(RESOURCE_TYPES))
def test_every_resource_type_keeps_the_group_rules(repos: RepoBundle, rtype: str) -> None:
    member = _user(repos, "member")
    outsider = _user(repos, "outsider")
    group = repos.user_group_repo.create(name="design", description=None)
    repos.user_group_member_repo.add(group.user_group_id, member)

    # No rows: everyone keeps today's audience.
    assert _sees(repos, rtype, KEY, member)
    assert _sees(repos, rtype, KEY, outsider)

    # A group row narrows the resource to its members, and only that resource.
    GroupAccess(repos).set_visibility(rtype, KEY, "groups", [group.user_group_id])
    assert _sees(repos, rtype, KEY, member)
    assert not _sees(repos, rtype, KEY, outsider)
    assert _sees(repos, rtype, OTHER, outsider)

    # Owners and admins bypass it.
    access = GroupAccess(repos)
    assert access.allows(
        user_id=outsider, is_admin=False, resource_type=rtype, resource_key=KEY, is_owner=True
    )
    assert access.allows(
        user_id=outsider, is_admin=True, resource_type=rtype, resource_key=KEY, is_owner=False
    )
    assert access.filter_rows(
        [KEY],
        user_id=outsider,
        is_admin=False,
        resource_type=rtype,
        key_of=lambda k: k,
        is_owner=lambda _k: True,
    ) == [KEY]

    # A disabled group grants nothing, and the resource stays narrowed.
    repos.user_group_repo.update(group.user_group_id, enabled=False)
    assert not _sees(repos, rtype, KEY, member)
    repos.user_group_repo.update(group.user_group_id, enabled=True)

    # Back to "all" removes the narrowing.
    GroupAccess(repos).set_visibility(rtype, KEY, "all", [])
    assert _sees(repos, rtype, KEY, outsider)


@pytest.mark.parametrize("rtype", sorted(RESOURCE_TYPES))
def test_denied_beats_every_grant(repos: RepoBundle, rtype: str) -> None:
    member = _user(repos, "member")
    other = _user(repos, "other")
    group = repos.user_group_repo.create(name="design", description=None)
    repos.user_group_member_repo.add(group.user_group_id, member)
    _assign(repos, rtype, KEY, SUBJECT_ORG, "", MODE_REQUIRED)
    _assign(repos, rtype, KEY, SUBJECT_GROUP, group.user_group_id, MODE_AVAILABLE)
    assert _sees(repos, rtype, KEY, member)
    assert _sees(repos, rtype, KEY, other)

    _assign(repos, rtype, KEY, SUBJECT_USER, str(member), MODE_DENIED)
    assert not _sees(repos, rtype, KEY, member)
    assert _sees(repos, rtype, KEY, other)

    _assign(repos, rtype, KEY, SUBJECT_ROLE, "user", MODE_DENIED)
    assert not _sees(repos, rtype, KEY, other)


@pytest.mark.parametrize("rtype", sorted(RESOURCE_TYPES))
def test_only_denied_rows_leave_the_rest_open(repos: RepoBundle, rtype: str) -> None:
    denied = _user(repos, "denied")
    others = _user(repos, "others")
    _assign(repos, rtype, KEY, SUBJECT_USER, str(denied), MODE_DENIED)
    assert not _sees(repos, rtype, KEY, denied)
    assert _sees(repos, rtype, KEY, others)


@pytest.mark.parametrize("rtype", sorted(RESOURCE_TYPES))
def test_role_and_user_rows_grant(repos: RepoBundle, rtype: str) -> None:
    named = _user(repos, "named")
    staff = _user(repos, "staff", role="staff")
    nobody = _user(repos, "nobody")
    _assign(repos, rtype, KEY, SUBJECT_USER, str(named), MODE_DEFAULT)
    _assign(repos, rtype, KEY, SUBJECT_ROLE, "staff", MODE_AVAILABLE)
    assert _sees(repos, rtype, KEY, named)
    assert _sees(repos, rtype, KEY, staff)
    assert not _sees(repos, rtype, KEY, nobody)


def test_unknown_user_sees_nothing_in_sql(repos: RepoBundle) -> None:
    assert not _sql_sees(repos, "model", KEY, 999_999)


def test_highest_grant_wins() -> None:
    class Row:
        def __init__(self, subject_type: str, subject_id: str, mode: str) -> None:
            self.subject_type, self.subject_id, self.mode = subject_type, subject_id, mode

    viewer = Viewer(user_id=7, role="user", group_ids=frozenset({"g1"}))
    rows = [
        Row(SUBJECT_ORG, "", MODE_AVAILABLE),
        Row(SUBJECT_GROUP, "g1", MODE_REQUIRED),
        Row(SUBJECT_ROLE, "user", MODE_DEFAULT),
    ]
    assert effective_mode(rows, viewer) == MODE_REQUIRED
    assert effective_mode(rows[:1] + rows[2:], viewer) == MODE_DEFAULT
    assert effective_mode([Row(SUBJECT_GROUP, "g2", MODE_REQUIRED)], viewer) is None
    assert effective_mode([*rows, Row(SUBJECT_USER, "7", MODE_DENIED)], viewer) == MODE_DENIED


def test_viewer_only_lists_enabled_groups(repos: RepoBundle) -> None:
    user = _user(repos, "ada")
    on = repos.user_group_repo.create(name="on", description=None)
    off = repos.user_group_repo.create(name="off", description=None)
    repos.user_group_member_repo.add(on.user_group_id, user)
    repos.user_group_member_repo.add(off.user_group_id, user)
    repos.user_group_repo.update(off.user_group_id, enabled=False)
    viewer = viewer_for(repos, user)
    assert viewer.group_ids == frozenset({on.user_group_id})
    assert viewer.role == "user"


def test_deleting_a_group_drops_its_assignments(repos: RepoBundle) -> None:
    group = repos.user_group_repo.create(name="design", description=None)
    GroupAccess(repos).set_visibility("model", "openai/gpt", "groups", [group.user_group_id])
    _assign(repos, "model", "openai/gpt", SUBJECT_ORG, "", MODE_DENIED)
    assert repos.user_group_repo.delete(group.user_group_id)
    rows = repos.org_assignment_repo.for_resource("model", "openai/gpt")
    assert [(r.subject_type, r.mode) for r in rows] == [(SUBJECT_ORG, MODE_DENIED)]


def test_group_picker_leaves_other_subjects_alone(repos: RepoBundle) -> None:
    user = _user(repos, "ada")
    group = repos.user_group_repo.create(name="design", description=None)
    _assign(repos, "model", KEY, SUBJECT_USER, str(user), MODE_DENIED)
    access = GroupAccess(repos)
    access.set_visibility("model", KEY, "groups", [group.user_group_id])
    access.set_visibility("model", KEY, "all", [])
    rows = repos.org_assignment_repo.for_resource("model", KEY)
    assert [(r.subject_type, r.mode) for r in rows] == [(SUBJECT_USER, MODE_DENIED)]
    assert access.visibility("model", KEY, shared=None)["visibility"] == "all"


def test_migration_copies_legacy_group_grants(repos: RepoBundle) -> None:
    group = repos.user_group_repo.create(name="design", description=None)
    with repos.db.transaction() as conn:
        conn.execute("DELETE FROM org_assignments")
        conn.execute(
            "INSERT INTO resource_group_grant(user_group_id, resource_type, resource_key)"
            " VALUES (?, 'skill_package', 'pkg')",
            (group.user_group_id,),
        )
    script = (
        Path(__file__).resolve().parents[3]
        / "src/octop/infra/db/migrations/036_org_assignments.sql"
    ).read_text(encoding="utf-8")
    with repos.db.connect() as conn:
        conn.executescript(script)
        conn.executescript(script)  # running it twice copies nothing twice
    rows = repos.org_assignment_repo.for_resource("skill_package", "pkg")
    assert [(r.subject_type, r.subject_id, r.mode) for r in rows] == [
        (SUBJECT_GROUP, group.user_group_id, MODE_AVAILABLE)
    ]

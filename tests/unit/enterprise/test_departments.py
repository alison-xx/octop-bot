"""Departments: tree paths, and department assignments in Python and SQL alike."""

from __future__ import annotations

from octop.infra.db.repos._base import now_ts
from octop.infra.db.repos.org_departments import OrgDepartmentRow
from octop.infra.db.services import RepoBundle
from octop.infra.enterprise.directory import department_rows, parse_directory
from octop.infra.users.groups import GroupAccess, group_visibility_sql

KEY = "openai/gpt"


def _tree(repos: RepoBundle) -> dict[str, str]:
    rows = department_rows(
        [
            {"id": "root", "name": "HQ"},
            {"id": "sales", "name": "Sales", "parentId": "root"},
            {"id": "east", "name": "East", "parentId": "sales"},
            {"id": "ops", "name": "Ops", "parentId": "root"},
        ],
        {},
    )
    repos.org_department_repo.replace_all(rows)
    return {str(row.external_id): row.department_id for row in rows}


def _assign(repos: RepoBundle, department_id: str, *, children: bool = True) -> None:
    with repos.db.transaction() as conn:
        conn.execute(
            "INSERT INTO org_assignments(resource_type, resource_key, subject_type,"
            " subject_id, mode, include_children, created_at)"
            " VALUES ('model', ?, 'department', ?, 'available', ?, ?)",
            (KEY, department_id, int(children), now_ts()),
        )


def _member_of(repos: RepoBundle, name: str, department_id: str | None) -> int:
    user_id = repos.user_repo.create(username=name, role="user")
    repos.user_repo.set_directory_fields(
        user_id, department_id=department_id, employment_status="active"
    )
    return user_id


def _sees(repos: RepoBundle, user_id: int) -> bool:
    access = GroupAccess(repos)
    one = access.allows(
        user_id=user_id, is_admin=False, resource_type="model", resource_key=KEY, is_owner=False
    )
    clause = group_visibility_sql("model", f"'{KEY}'")
    with repos.db.connect() as conn:
        sql = conn.execute(f"SELECT 1 WHERE {clause}", (user_id,)).fetchone() is not None
    assert one == sql, (one, sql)
    return one


def test_paths_follow_parents_and_ids_stay_stable() -> None:
    first = {
        r.external_id: r for r in department_rows([{"id": "a"}, {"id": "b", "parentId": "a"}], {})
    }
    assert first["b"].parent_id == first["a"].department_id
    assert first["b"].ancestors_and_self() == [first["a"].department_id, first["b"].department_id]
    known = {"a": first["a"].department_id, "b": first["b"].department_id}
    again = {
        r.external_id: r
        for r in department_rows([{"id": "a"}, {"id": "b", "parentId": "a"}], known)
    }
    assert again["b"].department_id == first["b"].department_id


def test_a_cycle_or_missing_parent_makes_a_root() -> None:
    rows = {
        r.external_id: r
        for r in department_rows(
            [
                {"id": "x", "parentId": "y"},
                {"id": "y", "parentId": "x"},
                {"id": "z", "parentId": "gone"},
            ],
            {},
        )
    }
    for key in ("x", "y", "z"):
        assert rows[key].parent_id is None
        assert rows[key].ancestors_and_self() == [rows[key].department_id]


def test_department_rows_reach_children_unless_told_not_to(repos: RepoBundle) -> None:
    ids = _tree(repos)
    east = _member_of(repos, "east", ids["east"])
    sales = _member_of(repos, "sales", ids["sales"])
    ops = _member_of(repos, "ops", ids["ops"])
    nowhere = _member_of(repos, "nowhere", None)

    _assign(repos, ids["sales"])
    assert _sees(repos, sales)
    assert _sees(repos, east)
    assert not _sees(repos, ops)
    assert not _sees(repos, nowhere)

    with repos.db.transaction() as conn:
        conn.execute("UPDATE org_assignments SET include_children = 0")
    assert _sees(repos, sales)
    assert not _sees(repos, east)


def test_removed_department_leaves_its_members(repos: RepoBundle) -> None:
    ids = _tree(repos)
    member = _member_of(repos, "east", ids["east"])
    kept = [row for row in repos.org_department_repo.list_all() if row.external_id != "east"]
    removed = repos.org_department_repo.replace_all(kept)
    assert removed == [ids["east"]]
    row = repos.user_repo.get(member)
    assert row is not None and row.department_id is None


def test_group_picker_keeps_a_group_mode(repos: RepoBundle) -> None:
    group = repos.user_group_repo.create(name="design", description=None)
    access = GroupAccess(repos)
    access.set_visibility("model", KEY, "groups", [group.user_group_id])
    with repos.db.transaction() as conn:
        conn.execute("UPDATE org_assignments SET mode = 'required'")
    access.set_visibility("model", KEY, "groups", [group.user_group_id])
    rows = repos.org_assignment_repo.for_resource("model", KEY)
    assert [(r.subject_id, r.mode) for r in rows] == [(group.user_group_id, "required")]


def test_parse_directory_ignores_other_shapes() -> None:
    assert parse_directory({"isEnterprise": False}, []) is None
    assert parse_directory({"isEnterprise": True, "organization": {}}, []) is None
    parsed = parse_directory(
        {
            "isEnterprise": True,
            "organization": {
                "id": "o1",
                "members": [{"userId": "u1", "status": "disabled"}, {"role": "owner"}],
            },
        },
        "not a list",
    )
    assert parsed is not None
    assert list(parsed.members) == ["u1"]
    assert parsed.members["u1"].status == "suspended"
    assert parsed.departments == []


def test_department_row_round_trips(repos: RepoBundle) -> None:
    row = OrgDepartmentRow(department_id="D1", parent_id=None, name="HQ", path="/D1/")
    repos.org_department_repo.replace_all([row])
    assert repos.org_department_repo.get("D1") == row


def test_a_concurrent_rebuild_keeps_the_stored_department_ids(repos: RepoBundle) -> None:
    ids = _tree(repos)
    # A second sign-in built the same tree before it saw the first one's rows.
    fresh = department_rows(
        [
            {"id": "root", "name": "HQ"},
            {"id": "sales", "name": "Sales", "parentId": "root"},
            {"id": "east", "name": "East", "parentId": "sales"},
            {"id": "ops", "name": "Ops", "parentId": "root"},
        ],
        {},
    )
    assert {r.department_id for r in fresh}.isdisjoint(ids.values())
    assert repos.org_department_repo.replace_all(fresh) == []
    stored = {r.external_id: r for r in repos.org_department_repo.list_all()}
    assert {k: r.department_id for k, r in stored.items()} == ids
    assert stored["east"].ancestors_and_self() == [ids["root"], ids["sales"], ids["east"]]
    assert stored["east"].parent_id == ids["sales"]


def test_rules_on_a_removed_department_keep_the_resource_narrowed(repos: RepoBundle) -> None:
    ids = _tree(repos)
    seller = _member_of(repos, "seller", ids["east"])
    other = _member_of(repos, "other", ids["ops"])
    _assign(repos, ids["sales"])
    assert _sees(repos, seller) and not _sees(repos, other)
    kept = [r for r in repos.org_department_repo.list_all() if r.external_id in ("root", "ops")]
    repos.org_department_repo.replace_all(kept)
    # The rule names a department that is gone: it matches nobody, nobody gains access.
    assert len(repos.org_assignment_repo.for_resource("model", KEY)) == 1
    assert not _sees(repos, seller)
    assert not _sees(repos, other)


def test_group_picker_never_drops_company_rules(repos: RepoBundle) -> None:
    mine, theirs, blocked = (
        repos.user_group_repo.create(name=n, description=None).user_group_id
        for n in ("mine", "theirs", "blocked")
    )
    access = GroupAccess(repos)
    access.set_visibility("model", KEY, "groups", [mine])
    repos.org_assignment_repo.replace_resource(
        "model",
        KEY,
        [
            ("group", mine, "available", True),
            ("group", theirs, "available", True),
            ("group", blocked, "denied", True),
        ],
        created_by=1,
    )
    picked = repos.user_group_repo.create(name="picked", description=None).user_group_id
    access.set_visibility("model", KEY, "groups", [picked])
    rows = {(r.subject_id, r.mode) for r in repos.org_assignment_repo.for_resource("model", KEY)}
    assert rows == {
        (mine, "available"),
        (theirs, "available"),
        (blocked, "denied"),
        (picked, "available"),
    }
    access.set_visibility("model", KEY, "all", [])
    rows = {(r.subject_id, r.mode) for r in repos.org_assignment_repo.for_resource("model", KEY)}
    assert rows == {(mine, "available"), (theirs, "available"), (blocked, "denied")}


def test_delete_prefix_takes_the_prefix_literally(repos: RepoBundle) -> None:
    for key in ("a_b", "a_b/x", "aXb/y", "a_bc/z"):
        repos.org_assignment_repo.replace_resource("model", key, [("org", "", "available", True)])
    repos.org_assignment_repo.delete_prefix("model", "a_b")
    left = {r.resource_key for r in repos.org_assignment_repo.list_all()}
    assert left == {"aXb/y", "a_bc/z"}

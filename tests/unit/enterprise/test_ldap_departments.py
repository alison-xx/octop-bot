"""LDAP departments: the tree from OUs or groups, and keeping it across syncs (SQLite + PG)."""

from __future__ import annotations

from octop.infra.auth.ldap.client import (
    LdapDepartmentEntry,
    LdapDirectorySnapshot,
    normalize_dn,
)
from octop.infra.db.repos.org_departments import DepartmentNode
from octop.infra.db.services import RepoBundle
from octop.infra.enterprise.ldap_directory import department_nodes, person_department

COMPANY = "ou=Company,dc=example,dc=org"
GROUPS = "ou=departments,dc=example,dc=org"


def _ous(*names: str) -> LdapDirectorySnapshot:
    """``"Engineering/Backend"`` is ``ou=Backend,ou=Engineering,<company>``."""
    entries = []
    for name in names:
        parts = name.split("/")
        dn = ",".join(f"ou={part}" for part in reversed(parts)) + f",{COMPANY}"
        entries.append(LdapDepartmentEntry(dn=dn, name=parts[-1]))
    return LdapDirectorySnapshot(people=(), departments=tuple(entries))


def _group(name: str, *members: str) -> LdapDepartmentEntry:
    return LdapDepartmentEntry(dn=f"cn={name},{GROUPS}", name=name, members=members)


def _key(dn: str) -> str:
    return normalize_dn(dn)


def test_ou_tree_and_main_department() -> None:
    nodes = department_nodes(_ous("Engineering", "Engineering/Backend", "Sales"), "ou")
    parents = {n.name: n.parent_external_id for n in nodes}
    assert parents == {
        "Engineering": None,
        "Backend": _key(f"ou=Engineering,{COMPANY}"),
        "Sales": None,
    }
    alice = f"uid=alice,ou=Backend,ou=Engineering,{COMPANY}"
    assert person_department(alice, "alice", None, {}, nodes, "ou") == _key(
        f"ou=Backend,ou=Engineering,{COMPANY}"
    )
    # Directly under the company: no department. Outside it: none either.
    assert person_department(f"uid=ceo,{COMPANY}", "ceo", None, {}, nodes, "ou") is None
    assert person_department("uid=x,dc=other", "x", None, {}, nodes, "ou") is None


def test_group_tree_main_department_is_the_deepest_group() -> None:
    backend_dn = f"cn=Backend,{GROUPS}"
    alice = "uid=alice,ou=people,dc=example,dc=org"
    snapshot = LdapDirectorySnapshot(
        people=(),
        departments=(
            _group("Engineering", backend_dn, alice),
            _group("Backend", alice),
            _group("Sales", "bob"),  # memberUid: a bare username
        ),
    )
    nodes = department_nodes(snapshot, "group")
    parents = {n.name: n.parent_external_id for n in nodes}
    assert parents == {
        "Backend": _key(f"cn=Engineering,{GROUPS}"),
        "Engineering": None,
        "Sales": None,
    }
    members = {_key(d.dn): d.members for d in snapshot.departments}
    # Alice is in Engineering and in Backend under it: Backend, the deeper one.
    assert person_department(alice, "alice", None, members, nodes, "group") == _key(backend_dn)
    assert person_department("uid=bob,ou=people", "BOB", None, members, nodes, "group") == _key(
        f"cn=Sales,{GROUPS}"
    )
    # At sign-in, the identity's own memberOf names the groups.
    assert person_department(
        "uid=carol,ou=people", "carol", (f"CN=Sales, {GROUPS}",), {}, nodes, "group"
    ) == _key(f"cn=Sales,{GROUPS}")
    assert person_department("uid=dave,ou=people", "dave", None, members, nodes, "group") is None


def test_group_cycle_does_not_hang() -> None:
    a, b = f"cn=A,{GROUPS}", f"cn=B,{GROUPS}"
    nodes = department_nodes(
        LdapDirectorySnapshot(people=(), departments=(_group("A", b), _group("B", a))), "group"
    )
    assert len(nodes) == 2
    assert person_department("uid=x", "x", (a, b), {}, nodes, "group") is not None


def _tree(repos: RepoBundle) -> dict[str, tuple[str | None, str | None, bool]]:
    rows = repos.org_department_repo.list_all()
    names = {r.department_id: r.name for r in rows}
    return {
        r.name: (names.get(r.parent_id) if r.parent_id else None, r.path, r.disabled_at is not None)
        for r in rows
    }


def test_sync_tree_keeps_ids_and_disables_what_is_gone(repos: RepoBundle) -> None:
    repo = repos.org_department_repo
    eng, backend, sales = (
        DepartmentNode("ou=eng", "Engineering"),
        DepartmentNode("ou=backend", "Backend", "ou=eng"),
        DepartmentNode("ou=sales", "Sales"),
    )
    enabled, disabled = repo.sync_tree([eng, backend, sales])
    assert len(enabled) == 3 and disabled == []
    ids = {r.name: r.department_id for r in repo.list_all()}
    backend_row = repo.get(ids["Backend"])
    assert backend_row is not None
    assert backend_row.parent_id == ids["Engineering"]
    assert backend_row.path == f"/{ids['Engineering']}/{ids['Backend']}/"

    uid = repos.user_repo.create(username="bob", role="user")
    repos.user_repo.set_directory_fields(
        uid, department_id=ids["Sales"], employment_status="active"
    )

    # Switching sources: Engineering and Backend come back as groups with the same names,
    # Sales is gone, Support is new.
    _, disabled = repo.sync_tree(
        [
            DepartmentNode("cn=engineering", "Engineering"),
            DepartmentNode("cn=backend", "Backend", "cn=engineering"),
            DepartmentNode("cn=support", "Support"),
        ]
    )
    after = {r.name: r for r in repo.list_all()}
    assert after["Engineering"].department_id == ids["Engineering"]
    assert after["Backend"].department_id == ids["Backend"]
    assert after["Engineering"].external_id == "cn=engineering"
    assert disabled == [ids["Sales"]]
    assert after["Sales"].disabled_at is not None  # kept, so rules naming it stay
    assert after["Support"].disabled_at is None
    user = repos.user_repo.get(uid)
    assert user is not None and user.department_id is None  # members leave a disabled one

    # Listed again: enabled with its old id.
    repo.sync_tree([DepartmentNode("cn=sales", "Sales")])
    again = {r.name: r for r in repo.list_all()}
    assert again["Sales"].department_id == ids["Sales"]
    assert again["Sales"].disabled_at is None
    assert again["Engineering"].disabled_at is not None


def test_sync_tree_cycle_makes_roots(repos: RepoBundle) -> None:
    repos.org_department_repo.sync_tree(
        [DepartmentNode("a", "A", "b"), DepartmentNode("b", "B", "a")]
    )
    tree = _tree(repos)
    assert tree["A"][0] is None and tree["B"][0] is None

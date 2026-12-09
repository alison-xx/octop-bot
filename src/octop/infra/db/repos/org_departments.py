"""Enterprise departments (``org_departments``), as the company directory last reported them."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos._base import DbRow, map_rows, now_ts
from octop.infra.utils.ulid import new_ulid


@dataclass(frozen=True)
class OrgDepartmentRow:
    department_id: str
    parent_id: str | None
    name: str
    path: str
    """Department ids from the root down, ``/root/child/``; ends with this department's id."""
    external_id: str | None = None
    sort_order: int = 0
    disabled_at: int | None = None
    """Set when a directory sync stopped finding it (§13.15); such a department has no members."""

    @classmethod
    def from_row(cls, row: DbRow) -> OrgDepartmentRow:
        return cls(
            department_id=str(row["department_id"]),
            parent_id=row["parent_id"] or None,
            name=str(row["name"]),
            path=str(row["path"]),
            external_id=row["external_id"] or None,
            sort_order=int(row["sort_order"] or 0),
            disabled_at=int(row["disabled_at"]) if row["disabled_at"] is not None else None,
        )

    def ancestors_and_self(self) -> list[str]:
        return [part for part in self.path.split("/") if part]


class OrgDepartmentRepo:
    def __init__(self, db: DatabasePool) -> None:
        self._db = db

    def list_all(self) -> list[OrgDepartmentRow]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM org_departments ORDER BY path, sort_order, id"
            ).fetchall()
        return map_rows(rows, OrgDepartmentRow)

    def get(self, department_id: str) -> OrgDepartmentRow | None:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM org_departments WHERE department_id = ?", (department_id,)
            ).fetchone()
        return OrgDepartmentRow.from_row(row) if row is not None else None

    def replace_all(self, departments: Sequence[OrgDepartmentRow]) -> list[str]:
        """Make *departments* the whole tree. Returns the ids that were removed.

        A department whose ``external_id`` is already stored keeps the id it has here, even if
        *departments* gave it another one: two sign-ins may build the tree at the same time.
        Members of a removed department lose it as their main department.
        """
        now = now_ts()
        with self._db.transaction() as conn:
            if self._db.dialect == "postgresql":
                # Serializes concurrent rebuilds; SQLite's BEGIN IMMEDIATE already does.
                conn.execute("LOCK TABLE org_departments IN SHARE ROW EXCLUSIVE MODE")
            stored = conn.execute(
                "SELECT department_id, external_id FROM org_departments"
            ).fetchall()
            existing = {str(r["department_id"]) for r in stored}
            by_external = {
                str(r["external_id"]): str(r["department_id"]) for r in stored if r["external_id"]
            }
            departments = _keep_stored_ids(departments, by_external)
            keep = {d.department_id for d in departments}
            removed = sorted(existing - keep)
            for department_id in removed:
                conn.execute(
                    "DELETE FROM org_departments WHERE department_id = ?", (department_id,)
                )
                conn.execute(
                    "UPDATE users SET department_id = NULL WHERE department_id = ?",
                    (department_id,),
                )
            for d in departments:
                if d.department_id in existing:
                    conn.execute(
                        "UPDATE org_departments SET parent_id = ?, name = ?, path = ?,"
                        " external_id = ?, sort_order = ?, updated_at = ?"
                        " WHERE department_id = ?",
                        (
                            d.parent_id,
                            d.name,
                            d.path,
                            d.external_id,
                            d.sort_order,
                            now,
                            d.department_id,
                        ),
                    )
                else:
                    conn.execute(
                        "INSERT INTO org_departments(department_id, parent_id, name, path,"
                        " external_id, sort_order, created_at, updated_at)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            d.department_id,
                            d.parent_id,
                            d.name,
                            d.path,
                            d.external_id,
                            d.sort_order,
                            now,
                            now,
                        ),
                    )
        return removed

    def sync_tree(self, nodes: Sequence[DepartmentNode]) -> tuple[list[str], list[str]]:
        """Make *nodes* the enabled departments, disabling (never deleting) the rest.

        A node keeps the department with its ``external_id``; failing that, a department of
        the same name that no node claims (so switching a directory between two layouts keeps
        departments and the rules naming them). Departments the directory no longer lists get
        ``disabled_at`` and lose their members; one listed again is enabled with its old id.
        Returns ``(enabled ids, ids disabled by this call)``.
        """
        with self._db.transaction() as conn:
            if self._db.dialect == "postgresql":
                conn.execute("LOCK TABLE org_departments IN SHARE ROW EXCLUSIVE MODE")
            return _sync_tree(conn, nodes, now_ts())


@dataclass(frozen=True)
class DepartmentNode:
    """A department as a directory lists it: its own key, name and parent's key."""

    external_id: str
    name: str
    parent_external_id: str | None = None
    sort_order: int = 0


def _sync_tree(
    conn: object, nodes: Sequence[DepartmentNode], now: int
) -> tuple[list[str], list[str]]:
    stored = [
        dict(r)
        for r in conn.execute(  # type: ignore[attr-defined]
            "SELECT department_id, external_id, name, disabled_at FROM org_departments ORDER BY id"
        ).fetchall()
    ]
    by_external = {str(r["external_id"]): r for r in stored if r["external_id"]}
    claimed: set[str] = set()
    ids: dict[str, str] = {}
    listed = {node.external_id: node for node in nodes}
    for node in listed.values():
        row = by_external.get(node.external_id)
        if row is not None:
            ids[node.external_id] = str(row["department_id"])
            claimed.add(str(row["department_id"]))
    for node in listed.values():
        if node.external_id in ids:
            continue
        # Another source names the same department differently (an OU instead of a group):
        # keep the department, and the rules that name it, when the name matches.
        same_name = next(
            (
                r
                for r in stored
                if str(r["name"]) == node.name
                and str(r["department_id"]) not in claimed
                and (r["external_id"] is None or str(r["external_id"]) not in listed)
            ),
            None,
        )
        if same_name is not None:
            ids[node.external_id] = str(same_name["department_id"])
            claimed.add(str(same_name["department_id"]))
        else:
            ids[node.external_id] = new_ulid()

    def chain(external_id: str) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        current: str | None = external_id
        while current is not None and current in listed and current not in seen:
            seen.add(current)
            out.append(ids[current])
            current = listed[current].parent_external_id
        if current is not None and current in seen:
            return [ids[external_id]]  # its parents loop back: treat it as a root
        return list(reversed(out))

    existing = {str(r["department_id"]) for r in stored}
    # A department whose external id moves to another row is freed first: UNIQUE(external_id).
    for node in listed.values():
        conn.execute(  # type: ignore[attr-defined]
            "UPDATE org_departments SET external_id = NULL"
            " WHERE external_id = ? AND department_id <> ?",
            (node.external_id, ids[node.external_id]),
        )
    for node in listed.values():
        path = chain(node.external_id)
        department_id = ids[node.external_id]
        values = (
            path[-2] if len(path) > 1 else None,
            node.name,
            "/" + "/".join(path) + "/",
            node.external_id,
            node.sort_order,
            now,
        )
        if department_id in existing:
            conn.execute(  # type: ignore[attr-defined]
                "UPDATE org_departments SET parent_id = ?, name = ?, path = ?, external_id = ?,"
                " sort_order = ?, updated_at = ?, disabled_at = NULL WHERE department_id = ?",
                (*values, department_id),
            )
        else:
            conn.execute(  # type: ignore[attr-defined]
                "INSERT INTO org_departments(parent_id, name, path, external_id, sort_order,"
                " updated_at, department_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (*values, department_id, now),
            )
    kept = set(ids.values())
    disabled = sorted(
        str(r["department_id"])
        for r in stored
        if str(r["department_id"]) not in kept and r["disabled_at"] is None
    )
    for department_id in disabled:
        conn.execute(  # type: ignore[attr-defined]
            "UPDATE org_departments SET disabled_at = ?, updated_at = ? WHERE department_id = ?",
            (now, now, department_id),
        )
        conn.execute(  # type: ignore[attr-defined]
            "UPDATE users SET department_id = NULL WHERE department_id = ?", (department_id,)
        )
    return sorted(kept), disabled


def _keep_stored_ids(
    departments: Sequence[OrgDepartmentRow], by_external: dict[str, str]
) -> list[OrgDepartmentRow]:
    remap = {
        d.department_id: by_external[d.external_id]
        for d in departments
        if d.external_id in by_external and by_external[d.external_id] != d.department_id
    }
    if not remap:
        return list(departments)

    def ids(value: str) -> str:
        return remap.get(value, value)

    return [
        replace(
            d,
            department_id=ids(d.department_id),
            parent_id=ids(d.parent_id) if d.parent_id else None,
            path="/" + "/".join(ids(part) for part in d.ancestors_and_self()) + "/",
        )
        for d in departments
    ]

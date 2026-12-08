"""Enterprise departments (``org_departments``), as the company directory last reported them."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos._base import DbRow, map_rows, now_ts


@dataclass(frozen=True)
class OrgDepartmentRow:
    department_id: str
    parent_id: str | None
    name: str
    path: str
    """Department ids from the root down, ``/root/child/``; ends with this department's id."""
    external_id: str | None = None
    sort_order: int = 0

    @classmethod
    def from_row(cls, row: DbRow) -> OrgDepartmentRow:
        return cls(
            department_id=str(row["department_id"]),
            parent_id=row["parent_id"] or None,
            name=str(row["name"]),
            path=str(row["path"]),
            external_id=row["external_id"] or None,
            sort_order=int(row["sort_order"] or 0),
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

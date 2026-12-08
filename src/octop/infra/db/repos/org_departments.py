"""Enterprise departments (``org_departments``), as the company directory last reported them."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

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

        Members of a removed department lose it as their main department.
        """
        now = now_ts()
        keep = {d.department_id for d in departments}
        with self._db.transaction() as conn:
            existing = {
                str(r["department_id"])
                for r in conn.execute("SELECT department_id FROM org_departments").fetchall()
            }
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

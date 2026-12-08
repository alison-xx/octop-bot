"""How each subject gets each resource (``org_assignments``).

A row ties one resource (``resource_type`` + ``resource_key``) to one subject
(``subject_type`` + ``subject_id``) with a ``mode``. The rules that read these rows live in
``octop.infra.enterprise.assignments``; this repo only stores them.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos._base import DbRow, map_rows, now_ts


@dataclass(frozen=True)
class OrgAssignmentRow:
    resource_type: str
    resource_key: str
    subject_type: str
    subject_id: str
    mode: str
    include_children: bool
    created_by: int | None
    created_at: int

    @classmethod
    def from_row(cls, row: DbRow) -> OrgAssignmentRow:
        created_by = row["created_by"]
        return cls(
            resource_type=str(row["resource_type"]),
            resource_key=str(row["resource_key"]),
            subject_type=str(row["subject_type"]),
            subject_id=str(row["subject_id"] or ""),
            mode=str(row["mode"]),
            include_children=bool(int(row["include_children"])),
            created_by=int(created_by) if created_by is not None else None,
            created_at=int(row["created_at"]),
        )


class OrgAssignmentRepo:
    def __init__(self, db: DatabasePool) -> None:
        self._db = db

    def list_all(self) -> list[OrgAssignmentRow]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM org_assignments ORDER BY resource_type, resource_key, id"
            ).fetchall()
        return map_rows(rows, OrgAssignmentRow)

    def for_resource(self, resource_type: str, resource_key: str) -> list[OrgAssignmentRow]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM org_assignments WHERE resource_type = ? AND resource_key = ?"
                " ORDER BY id",
                (resource_type, resource_key),
            ).fetchall()
        return map_rows(rows, OrgAssignmentRow)

    def by_resource(self, resource_type: str) -> dict[str, list[OrgAssignmentRow]]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM org_assignments WHERE resource_type = ? ORDER BY id",
                (resource_type,),
            ).fetchall()
        out: dict[str, list[OrgAssignmentRow]] = {}
        for row in map_rows(rows, OrgAssignmentRow):
            out.setdefault(row.resource_key, []).append(row)
        return out

    def replace_subjects(
        self,
        resource_type: str,
        resource_key: str,
        subject_type: str,
        subject_ids: Iterable[str],
        *,
        mode: str,
        created_by: int | None = None,
    ) -> None:
        """Make *subject_ids* the owner-picked ``subject_type`` rows of one resource.

        The owner's picker (the user-group visibility control) only owns rows it could have
        written itself: *mode* and no ``created_by``. A rule the enterprise console saved
        (``created_by`` set) or any other mode (``denied``, ``default``, ``required``) stays as
        it is, so re-saving the picker, or choosing "everyone", never drops a company rule.
        """
        now = now_ts()
        with self._db.transaction() as conn:
            company = {
                str(r["subject_id"])
                for r in conn.execute(
                    "SELECT subject_id FROM org_assignments"
                    " WHERE resource_type = ? AND resource_key = ? AND subject_type = ?"
                    " AND (mode <> ? OR created_by IS NOT NULL)",
                    (resource_type, resource_key, subject_type, mode),
                ).fetchall()
            }
            conn.execute(
                "DELETE FROM org_assignments"
                " WHERE resource_type = ? AND resource_key = ? AND subject_type = ?"
                " AND mode = ? AND created_by IS NULL",
                (resource_type, resource_key, subject_type, mode),
            )
            for subject_id in dict.fromkeys(subject_ids):
                if subject_id in company:
                    continue
                conn.execute(
                    "INSERT INTO org_assignments(resource_type, resource_key, subject_type,"
                    " subject_id, mode, include_children, created_by, created_at)"
                    " VALUES (?, ?, ?, ?, ?, 1, ?, ?)",
                    (
                        resource_type,
                        resource_key,
                        subject_type,
                        subject_id,
                        mode,
                        created_by,
                        now,
                    ),
                )

    def replace_resource(
        self,
        resource_type: str,
        resource_key: str,
        rows: Iterable[tuple[str, str, str, bool]],
        *,
        created_by: int | None = None,
    ) -> None:
        """Make *rows* (``subject_type, subject_id, mode, include_children``) all of one
        resource's rows."""
        now = now_ts()
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM org_assignments WHERE resource_type = ? AND resource_key = ?",
                (resource_type, resource_key),
            )
            for subject_type, subject_id, mode, include_children in rows:
                conn.execute(
                    "INSERT INTO org_assignments(resource_type, resource_key, subject_type,"
                    " subject_id, mode, include_children, created_by, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        resource_type,
                        resource_key,
                        subject_type,
                        subject_id,
                        mode,
                        int(include_children),
                        created_by,
                        now,
                    ),
                )

    def delete_resource(self, resource_type: str, resource_key: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM org_assignments WHERE resource_type = ? AND resource_key = ?",
                (resource_type, resource_key),
            )

    def delete_subject(self, subject_type: str, subject_id: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM org_assignments WHERE subject_type = ? AND subject_id = ?",
                (subject_type, subject_id),
            )

    def rename_key(self, resource_type: str, old: str, new: str) -> None:
        if old == new:
            return
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE org_assignments SET resource_key = ?"
                " WHERE resource_type = ? AND resource_key = ?",
                (new, resource_type, old),
            )

    def rewrite_prefix(self, resource_type: str, old_prefix: str, new_prefix: str) -> None:
        """Rewrite ``old_prefix/...`` keys, including an exact ``old_prefix`` key."""
        if old_prefix == new_prefix:
            return
        needle = f"{old_prefix}/"
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT DISTINCT resource_key FROM org_assignments WHERE resource_type = ?",
                (resource_type,),
            ).fetchall()
        updates: list[tuple[str, str]] = []
        for row in rows:
            key = str(row["resource_key"])
            if key == old_prefix:
                updates.append((new_prefix, key))
            elif key.startswith(needle):
                updates.append((new_prefix + key[len(old_prefix) :], key))
        if not updates:
            return
        with self._db.transaction() as conn:
            for new_key, old_key in updates:
                conn.execute(
                    "UPDATE org_assignments SET resource_key = ?"
                    " WHERE resource_type = ? AND resource_key = ?",
                    (new_key, resource_type, old_key),
                )

    def delete_prefix(self, resource_type: str, prefix: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM org_assignments WHERE resource_type = ?"
                " AND (resource_key = ? OR SUBSTR(resource_key, 1, ?) = ?)",
                (resource_type, prefix, len(prefix) + 1, f"{prefix}/"),
            )

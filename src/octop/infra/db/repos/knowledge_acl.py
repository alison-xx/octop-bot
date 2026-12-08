"""``knowledge_base_acl``: who may edit or manage a knowledge base besides its owner."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos._base import DbRow, map_rows, now_ts

PERMISSION_EDIT = "edit"
PERMISSION_MANAGE = "manage"
PERMISSIONS = frozenset({PERMISSION_EDIT, PERMISSION_MANAGE})


@dataclass(frozen=True)
class KnowledgeAclRow:
    kb_id: str
    subject_type: str
    subject_id: str
    permission: str

    @classmethod
    def from_row(cls, r: DbRow) -> KnowledgeAclRow:
        return cls(
            kb_id=str(r["kb_id"]),
            subject_type=str(r["subject_type"]),
            subject_id=str(r["subject_id"]),
            permission=str(r["permission"]),
        )


_COLUMNS = "kb_id, subject_type, subject_id, permission"


class KnowledgeAclRepo:
    def __init__(self, db: DatabasePool) -> None:
        self._db = db

    def for_base(self, kb_id: str) -> list[KnowledgeAclRow]:
        with self._db.connect() as conn:
            rows = conn.execute(
                f"SELECT {_COLUMNS} FROM knowledge_base_acl WHERE kb_id = ?"
                " ORDER BY subject_type, subject_id",
                (kb_id,),
            ).fetchall()
        return map_rows(rows, KnowledgeAclRow)

    def list_all(self) -> list[KnowledgeAclRow]:
        with self._db.connect() as conn:
            rows = conn.execute(
                f"SELECT {_COLUMNS} FROM knowledge_base_acl ORDER BY kb_id, subject_type"
            ).fetchall()
        return map_rows(rows, KnowledgeAclRow)

    def replace(
        self, kb_id: str, grants: Sequence[tuple[str, str, str]], *, created_by: int | None
    ) -> None:
        """Replace the base's grants with ``(subject_type, subject_id, permission)`` rows."""
        ts = now_ts()
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM knowledge_base_acl WHERE kb_id = ?", (kb_id,))
            for subject_type, subject_id, permission in grants:
                conn.execute(
                    "INSERT INTO knowledge_base_acl(kb_id, subject_type, subject_id, permission,"
                    " created_by, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (kb_id, subject_type, subject_id, permission, created_by, ts),
                )

    def delete_subject(self, subject_type: str, subject_id: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM knowledge_base_acl WHERE subject_type = ? AND subject_id = ?",
                (subject_type, subject_id),
            )

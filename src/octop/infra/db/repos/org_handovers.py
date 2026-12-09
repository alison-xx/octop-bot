"""Offboarding handover records (``org_handovers``): who left, who received what, when the
leaver's archive is deleted."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos._base import DbRow, map_rows


@dataclass(frozen=True)
class OrgHandoverRow:
    handover_id: str
    from_user_id: int
    from_username: str
    to_user_id: int | None
    summary: dict[str, Any]
    created_by: str
    created_at: int
    purge_after: int
    purged_at: int | None
    cancelled_at: int | None

    @classmethod
    def from_row(cls, r: DbRow) -> OrgHandoverRow:
        return cls(
            handover_id=str(r["handover_id"]),
            from_user_id=int(r["from_user_id"]),
            from_username=str(r["from_username"]),
            to_user_id=int(r["to_user_id"]) if r["to_user_id"] is not None else None,
            summary=json.loads(r["summary_json"] or "{}"),
            created_by=str(r["created_by"]),
            created_at=int(r["created_at"]),
            purge_after=int(r["purge_after"]),
            purged_at=int(r["purged_at"]) if r["purged_at"] is not None else None,
            cancelled_at=int(r["cancelled_at"]) if r["cancelled_at"] is not None else None,
        )


class OrgHandoverRepo:
    def __init__(self, db: DatabasePool) -> None:
        self._db = db

    def create(
        self,
        *,
        handover_id: str,
        from_user_id: int,
        from_username: str,
        to_user_id: int | None,
        summary: dict[str, Any],
        created_by: str,
        created_at: int,
        purge_after: int,
    ) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO org_handovers(handover_id, from_user_id, from_username, to_user_id,"
                " summary_json, created_by, created_at, purge_after)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    handover_id,
                    from_user_id,
                    from_username,
                    to_user_id,
                    json.dumps(summary, ensure_ascii=False),
                    created_by,
                    created_at,
                    purge_after,
                ),
            )

    def for_user(self, from_user_id: int) -> OrgHandoverRow | None:
        """This member's open handover: neither purged nor cancelled (at most one)."""
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT * FROM org_handovers WHERE from_user_id = ?"
                " AND purged_at IS NULL AND cancelled_at IS NULL ORDER BY id DESC LIMIT 1",
                (from_user_id,),
            ).fetchone()
        return OrgHandoverRow.from_row(r) if r else None

    def count_for_user(self, from_user_id: int) -> int:
        """How many handovers this member has had, open or closed."""
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT COUNT(*) FROM org_handovers WHERE from_user_id = ?", (from_user_id,)
            ).fetchone()
        return int(r[0])

    def recent(self, limit: int = 200) -> list[OrgHandoverRow]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM org_handovers ORDER BY created_at DESC, id DESC LIMIT ?", (limit,)
            ).fetchall()
        return map_rows(rows, OrgHandoverRow)

    def due(self, now: int) -> list[OrgHandoverRow]:
        """Archives whose 90 days are over and that were neither purged nor cancelled."""
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM org_handovers WHERE purge_after <= ?"
                " AND purged_at IS NULL AND cancelled_at IS NULL ORDER BY purge_after",
                (now,),
            ).fetchall()
        return map_rows(rows, OrgHandoverRow)

    def mark_purged(self, handover_id: str, at: int) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE org_handovers SET purged_at = ? WHERE handover_id = ?", (at, handover_id)
            )

    def mark_cancelled(self, handover_id: str, at: int) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE org_handovers SET cancelled_at = ? WHERE handover_id = ?",
                (at, handover_id),
            )

    def cancel_open(self, from_user_id: int, at: int) -> bool:
        """Cancel this member's open handover, if any; True when one was cancelled."""
        with self._db.transaction() as conn:
            cur = conn.execute(
                "UPDATE org_handovers SET cancelled_at = ? WHERE from_user_id = ?"
                " AND purged_at IS NULL AND cancelled_at IS NULL",
                (at, from_user_id),
            )
            return bool(cur.rowcount)

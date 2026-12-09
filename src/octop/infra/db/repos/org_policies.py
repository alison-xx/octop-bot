"""Company policies (``org_policies``): one JSON value per scope and policy key.

The rules that read these rows (which scopes reach an account, ceilings, locks) live in
``octop.infra.enterprise.policies``; this repo only stores them.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos._base import DbRow, map_rows, now_ts


@dataclass(frozen=True)
class OrgPolicyRow:
    scope_type: str
    scope_id: str
    key: str
    value: Any
    locked: bool
    updated_by: int | None
    updated_at: int

    @classmethod
    def from_row(cls, row: DbRow) -> OrgPolicyRow:
        updated_by = row["updated_by"]
        try:
            value = json.loads(str(row["value_json"]))
        except ValueError:
            value = None
        return cls(
            scope_type=str(row["scope_type"]),
            scope_id=str(row["scope_id"] or ""),
            key=str(row["policy_key"]),
            value=value,
            locked=bool(int(row["locked"])),
            updated_by=int(updated_by) if updated_by is not None else None,
            updated_at=int(row["updated_at"]),
        )


class OrgPolicyRepo:
    def __init__(self, db: DatabasePool) -> None:
        self._db = db

    def list_all(self) -> list[OrgPolicyRow]:
        with self._db.connect() as conn:
            rows = conn.execute("SELECT * FROM org_policies ORDER BY policy_key, id").fetchall()
        return map_rows(rows, OrgPolicyRow)

    def for_key(self, key: str) -> list[OrgPolicyRow]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM org_policies WHERE policy_key = ? ORDER BY id", (key,)
            ).fetchall()
        return map_rows(rows, OrgPolicyRow)

    def for_scope(self, scope_type: str, scope_id: str) -> list[OrgPolicyRow]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM org_policies WHERE scope_type = ? AND scope_id = ?"
                " ORDER BY policy_key",
                (scope_type, scope_id),
            ).fetchall()
        return map_rows(rows, OrgPolicyRow)

    def scopes(self) -> list[tuple[str, str, int]]:
        """Every scope that sets at least one key, with how many keys it sets."""
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT scope_type, scope_id, COUNT(*) AS n FROM org_policies"
                " GROUP BY scope_type, scope_id ORDER BY scope_type, scope_id"
            ).fetchall()
        return [(str(r["scope_type"]), str(r["scope_id"] or ""), int(r["n"])) for r in rows]

    def set_value(
        self,
        scope_type: str,
        scope_id: str,
        key: str,
        value: Any,
        *,
        locked: bool = False,
        updated_by: int | None = None,
    ) -> None:
        """Upsert one row, so two writers of the same key never collide."""
        with self._db.transaction() as conn:
            _upsert(conn, scope_type, scope_id, key, value, locked, updated_by, now_ts())

    def replace_scope(
        self,
        scope_type: str,
        scope_id: str,
        rows: Iterable[tuple[str, Any, bool]],
        *,
        updated_by: int | None = None,
    ) -> None:
        """Make *rows* (``key, value, locked``) all of one scope's rows."""
        now = now_ts()
        items = list(rows)
        with self._db.transaction() as conn:
            keys = [key for key, _value, _locked in items]
            existing = conn.execute(
                "SELECT policy_key FROM org_policies WHERE scope_type = ? AND scope_id = ?",
                (scope_type, scope_id),
            ).fetchall()
            for row in existing:
                if str(row["policy_key"]) not in keys:
                    conn.execute(
                        "DELETE FROM org_policies"
                        " WHERE scope_type = ? AND scope_id = ? AND policy_key = ?",
                        (scope_type, scope_id, str(row["policy_key"])),
                    )
            for key, value, locked in items:
                _upsert(conn, scope_type, scope_id, key, value, locked, updated_by, now)

    def delete_scope(self, scope_type: str, scope_id: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM org_policies WHERE scope_type = ? AND scope_id = ?",
                (scope_type, scope_id),
            )


def _upsert(
    conn: Any,
    scope_type: str,
    scope_id: str,
    key: str,
    value: Any,
    locked: bool,
    updated_by: int | None,
    now: int,
) -> None:
    conn.execute(
        "INSERT INTO org_policies(scope_type, scope_id, policy_key, value_json, locked,"
        " updated_by, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT (scope_type, scope_id, policy_key) DO UPDATE SET"
        " value_json = excluded.value_json, locked = excluded.locked,"
        " updated_by = excluded.updated_by, updated_at = excluded.updated_at",
        (
            scope_type,
            scope_id,
            key,
            json.dumps(value, ensure_ascii=False, sort_keys=True),
            1 if locked else 0,
            updated_by,
            now,
        ),
    )

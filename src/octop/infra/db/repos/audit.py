"""Audit log table access."""

from __future__ import annotations

from dataclasses import dataclass

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos._base import DbRow, map_rows, now_ts
from octop.infra.utils.audit_categories import category_for

ACTOR_SYSTEM = "_system"
ACTOR_ADMIN = "_admin"

# The users row an actor names: its username, or ``user:<id>`` as API-token events write it.
_ACTOR_USER = (
    "SELECT u.department_id FROM users u "
    "WHERE u.username = ? OR 'user:' || CAST(u.id AS TEXT) = ? LIMIT 1"
)


@dataclass(frozen=True)
class AuditRow:
    id: int
    ts: int
    actor: str | None
    action: str
    target: str | None
    payload: str | None
    category: str | None = None
    department_id: str | None = None

    @classmethod
    def from_row(cls, r: DbRow) -> AuditRow:
        return cls(
            id=r["id"],
            ts=r["ts"],
            actor=r["actor"],
            action=r["action"],
            target=r["target"],
            payload=r["payload"],
            category=r["category"],
            department_id=r["department_id"],
        )


class AuditRepo:
    def __init__(self, db: DatabasePool) -> None:
        self._db = db

    def write(
        self,
        *,
        actor: str | None,
        action: str,
        target: str | None = None,
        payload: str | None = None,
        category: str | None = None,
    ) -> None:
        """Append a row. ``category`` defaults to :func:`category_for` of ``action``; the
        actor's main department is recorded as it is now."""
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO audit_log(ts, actor, action, target, payload, category, department_id) "
                f"VALUES (?, ?, ?, ?, ?, ?, ({_ACTOR_USER}))",
                (
                    now_ts(),
                    actor,
                    action,
                    target,
                    payload or None,
                    category or category_for(action),
                    actor,
                    actor,
                ),
            )

    def write_many(self, rows: list[dict[str, str | None]]) -> None:
        """Append several rows in one transaction; each dict holds ``write``'s arguments."""
        if not rows:
            return
        ts = now_ts()
        with self._db.transaction() as conn:
            for row in rows:
                action = str(row["action"])
                conn.execute(
                    "INSERT INTO audit_log(ts, actor, action, target, payload, category, "
                    f"department_id) VALUES (?, ?, ?, ?, ?, ?, ({_ACTOR_USER}))",
                    (
                        ts,
                        row.get("actor"),
                        action,
                        row.get("target"),
                        row.get("payload") or None,
                        row.get("category") or category_for(action),
                        row.get("actor"),
                        row.get("actor"),
                    ),
                )

    def system_event(
        self,
        action: str,
        target: str | None = None,
        payload: str | None = None,
    ) -> None:
        """Write an audit event with actor = ``_system``."""
        self.write(actor=ACTOR_SYSTEM, action=action, target=target, payload=payload)

    def admin_event(
        self,
        action: str,
        target: str | None = None,
        payload: str | None = None,
    ) -> None:
        """Write an audit event with actor = ``_admin``."""
        self.write(actor=ACTOR_ADMIN, action=action, target=target, payload=payload)

    def user_event(
        self,
        username: str,
        action: str,
        target: str | None = None,
        payload: str | None = None,
    ) -> None:
        """Write an audit event with actor = username."""
        self.write(actor=username, action=action, target=target, payload=payload)

    def query(
        self,
        *,
        since: int | None = None,
        until: int | None = None,
        actor: str | None = None,
        action: str | None = None,
        categories: list[str] | None = None,
        department_path: str | None = None,
        before_id: int | None = None,
        limit: int = 100,
    ) -> list[AuditRow]:
        """Newest first, in write order (``id``), so ``before_id`` pages without gaps even when
        clocks disagree. ``department_path`` is an ``org_departments.path`` ("/a/b/"): rows of
        that department and every department under it."""
        conditions: list[str] = []
        params: list[object] = []
        if since is not None:
            conditions.append("a.ts >= ?")
            params.append(since)
        if until is not None:
            conditions.append("a.ts < ?")
            params.append(until)
        if actor is not None:
            # A member's rows: by username, and the ``user:<id>`` API-token events write.
            conditions.append(
                "(a.actor = ? OR a.actor IN (SELECT 'user:' || CAST(u.id AS TEXT) "
                "FROM users u WHERE u.username = ?))"
            )
            params.extend([actor, actor])
        if action is not None:
            conditions.append("a.action = ?")
            params.append(action)
        if categories:
            conditions.append(f"a.category IN ({', '.join('?' for _ in categories)})")
            params.extend(categories)
        if department_path is not None:
            conditions.append(
                "a.department_id IN (SELECT d.department_id FROM org_departments d "
                "WHERE d.path LIKE ? ESCAPE '!')"
            )
            params.append(_like_prefix(department_path))
        if before_id is not None:
            conditions.append("a.id < ?")
            params.append(before_id)
        sql = "SELECT a.* FROM audit_log a"
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " ORDER BY a.id DESC LIMIT ?"
        params.append(limit)
        with self._db.connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return map_rows(rows, AuditRow)

    def rename_party(self, name: str, replacement: str) -> int:
        """Replace ``name`` where it is the actor or the target. Returns rows changed."""
        with self._db.transaction() as conn:
            changed = conn.execute(
                "UPDATE audit_log SET actor = ? WHERE actor = ?", (replacement, name)
            ).rowcount
            changed += conn.execute(
                "UPDATE audit_log SET target = ? WHERE target = ?", (replacement, name)
            ).rowcount
        return int(changed or 0)

    def delete_category_before(self, category: str, cutoff_ts: int) -> int:
        """Delete rows of one category older than ``cutoff_ts``. Returns deleted count."""
        with self._db.transaction() as conn:
            cursor = conn.execute(
                "DELETE FROM audit_log WHERE category = ? AND ts < ?", (category, cutoff_ts)
            )
        return int(cursor.rowcount or 0)

    def delete_before(self, cutoff_ts: int) -> int:
        """Delete audit rows older than ``cutoff_ts``. Returns deleted count."""
        with self._db.transaction() as conn:
            cursor = conn.execute("DELETE FROM audit_log WHERE ts < ?", (cutoff_ts,))
        return int(cursor.rowcount or 0)


def _like_prefix(prefix: str) -> str:
    escaped = prefix.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    return escaped + "%"

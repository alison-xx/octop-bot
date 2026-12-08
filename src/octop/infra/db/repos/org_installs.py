"""Which member got which distributed resource, and the Bot it became (``org_installs``)."""

from __future__ import annotations

from dataclasses import dataclass

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos._base import DbRow, map_rows, now_ts


@dataclass(frozen=True)
class OrgInstallRow:
    resource_type: str
    resource_key: str
    user_id: int
    agent_id: str | None
    version: int
    removed: bool

    @classmethod
    def from_row(cls, r: DbRow) -> OrgInstallRow:
        return cls(
            resource_type=str(r["resource_type"]),
            resource_key=str(r["resource_key"]),
            user_id=int(r["user_id"]),
            agent_id=r["agent_id"],
            version=int(r["version"]),
            removed=bool(r["removed"]),
        )


class OrgInstallRepo:
    def __init__(self, db: DatabasePool) -> None:
        self._db = db

    def get(self, resource_type: str, resource_key: str, user_id: int) -> OrgInstallRow | None:
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT * FROM org_installs"
                " WHERE resource_type = ? AND resource_key = ? AND user_id = ?",
                (resource_type, resource_key, user_id),
            ).fetchone()
        return OrgInstallRow.from_row(r) if r else None

    def for_agent(self, agent_id: str) -> OrgInstallRow | None:
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT * FROM org_installs WHERE agent_id = ? AND removed = 0", (agent_id,)
            ).fetchone()
        return OrgInstallRow.from_row(r) if r else None

    def for_resource(self, resource_type: str, resource_key: str) -> list[OrgInstallRow]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM org_installs WHERE resource_type = ? AND resource_key = ?"
                " ORDER BY id",
                (resource_type, resource_key),
            ).fetchall()
        return map_rows(rows, OrgInstallRow)

    def record(
        self, resource_type: str, resource_key: str, user_id: int, agent_id: str, version: int
    ) -> None:
        """The member now holds *agent_id* for this resource (installed or reinstalled)."""
        ts = now_ts()
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM org_installs"
                " WHERE resource_type = ? AND resource_key = ? AND user_id = ?",
                (resource_type, resource_key, user_id),
            )
            conn.execute(
                "INSERT INTO org_installs(resource_type, resource_key, user_id, agent_id,"
                " version, removed, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 0, ?, ?)",
                (resource_type, resource_key, user_id, agent_id, version, ts, ts),
            )

    def set_version(self, agent_id: str, version: int) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE org_installs SET version = ?, updated_at = ? WHERE agent_id = ?",
                (version, now_ts(), agent_id),
            )

    def mark_removed(self, agent_id: str) -> None:
        """The member deleted the Bot: keep the row so a "default" is not installed again."""
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE org_installs SET removed = 1, agent_id = NULL, updated_at = ?"
                " WHERE agent_id = ?",
                (now_ts(), agent_id),
            )

    def delete_resource(self, resource_type: str, resource_key: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM org_installs WHERE resource_type = ? AND resource_key = ?",
                (resource_type, resource_key),
            )

"""Secrets table access."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos._base import now_ts


def put_secret(conn: Any, k: str, value: bytes) -> None:
    """Upsert a secret using the caller's transaction."""
    now = now_ts()
    conn.execute(
        """
        INSERT INTO secrets(k, v, created_at) VALUES (?, ?, ?)
        ON CONFLICT(k) DO UPDATE SET v = excluded.v, rotated_at = ?
        """,
        (k, value, now, now),
    )


class SecretRepo:
    def __init__(self, db: DatabasePool):
        self._db = db

    def get(self, k: str) -> bytes | None:
        with self._db.connect() as conn:
            r = conn.execute("SELECT v FROM secrets WHERE k = ?", (k,)).fetchone()
        return bytes(r["v"]) if r else None

    def get_or_create(self, k: str, factory: Callable[[], bytes]) -> bytes:
        existing = self.get(k)
        if existing is not None:
            return existing
        value = factory()
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO secrets(k, v, created_at) VALUES (?, ?, ?) ON CONFLICT(k) DO NOTHING",
                (k, value, now_ts()),
            )
            row = conn.execute("SELECT v FROM secrets WHERE k = ?", (k,)).fetchone()
            assert row is not None
            return bytes(row["v"])

    def put(self, k: str, value: bytes) -> None:
        with self._db.transaction() as conn:
            put_secret(conn, k, value)

    def put_if_absent(self, k: str, value: bytes) -> bool:
        """Insert ``value`` when ``k`` is missing. Return whether this call inserted it."""
        with self._db.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO secrets(k, v, created_at) VALUES (?, ?, ?)
                ON CONFLICT(k) DO NOTHING
                """,
                (k, value, now_ts()),
            )
        return int(getattr(cursor, "rowcount", 0) or 0) == 1

    def replace_if_current(self, k: str, expected: bytes, value: bytes | None) -> bool:
        """Change only the exact ciphertext read before an external credential rotation."""
        with self._db.transaction() as conn:
            if value is None:
                cursor = conn.execute("DELETE FROM secrets WHERE k = ? AND v = ?", (k, expected))
            else:
                cursor = conn.execute(
                    "UPDATE secrets SET v = ?, rotated_at = ? WHERE k = ? AND v = ?",
                    (value, now_ts(), k, expected),
                )
            return bool(cursor.rowcount)

    def list_prefix(self, prefix: str) -> list[tuple[str, int]]:
        """Keys starting with ``prefix`` (compared exactly, no LIKE) and when each was last set."""
        with self._db.connect() as conn:
            rows = conn.execute(
                """
                SELECT k, COALESCE(rotated_at, created_at) AS updated_at FROM secrets
                WHERE substr(k, 1, ?) = ? ORDER BY k
                """,
                (len(prefix), prefix),
            ).fetchall()
        return [(str(r["k"]), int(r["updated_at"] or 0)) for r in rows]

    def delete(self, k: str) -> bool:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT 1 FROM secrets WHERE k = ?", (k,)).fetchone()
            if row is None:
                return False
            conn.execute("DELETE FROM secrets WHERE k = ?", (k,))
        return True

    def rotate(self, k: str, new_value: bytes) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE secrets SET v = ?, rotated_at = ? WHERE k = ?",
                (new_value, now_ts(), k),
            )

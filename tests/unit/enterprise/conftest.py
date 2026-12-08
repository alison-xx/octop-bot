"""Shared fixtures: enterprise repos on SQLite and, when configured, on PostgreSQL."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import DatabasePool, PostgresPool, SqlitePool
from octop.infra.db.services import RepoBundle
from tests.support.postgresql import requires_postgresql


@pytest.fixture(
    params=[
        "sqlite",
        pytest.param("postgresql", marks=[requires_postgresql, pytest.mark.postgresql]),
    ]
)
def repos(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[RepoBundle]:
    """Each test runs on SQLite and, with ``OCTOP_TEST_DATABASE_URL``, on PostgreSQL:
    SQLite resolves a shadowed alias that PostgreSQL rejects."""
    if request.param == "sqlite":
        pool: DatabasePool = SqlitePool(tmp_path / "octop.db")
        run_migrations(pool)
        yield RepoBundle.from_pool(pool)
        return
    import psycopg
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    url = os.environ["OCTOP_TEST_DATABASE_URL"]
    schema = "departments_" + uuid.uuid4().hex[:12]
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA "{schema}"')
    info = conninfo_to_dict(url)
    info["options"] = f"-c search_path={schema}"
    pool = PostgresPool(make_conninfo(**info))
    try:
        run_migrations(pool)
        yield RepoBundle.from_pool(pool)
    finally:
        pool.close()
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')

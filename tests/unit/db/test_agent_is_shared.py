# tests/unit/db/test_agent_is_shared.py
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from tests.support.postgresql import requires_postgresql

from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import DatabasePool, PostgresPool, SqlitePool
from octop.infra.db.repos.agents import AgentRepo
from octop.infra.db.repos.users import UserRepo


@pytest.fixture
def db(tmp_path: Path) -> SqlitePool:
    pool = SqlitePool(tmp_path / "octop.db")
    run_migrations(pool)
    return pool


def test_is_shared_default_zero_and_list_shared(db):
    run_migrations(db)  # or use fixture that already migrated
    UserRepo(db).create(username="u1", password_hash="h", role="user")
    UserRepo(db).create(username="u2", password_hash="h", role="user")
    repo = AgentRepo(db)
    repo.create(agent_id="a1", user_id=1, name="mine")
    repo.create(agent_id="a2", user_id=2, name="theirs")
    repo.set_shared("a2", True)
    rows = repo.list_shared(exclude_user_id=1)
    assert [r.agent_id for r in rows] == ["a2"]
    assert rows[0].is_shared == 1


def _assert_list_shared_respects_assignments(db: DatabasePool) -> None:
    """The visibility fragment must not shadow ``a`` (the agents table) in list_shared.

    SQLite falls back to the outer ``a`` when the inner alias lacks the column;
    PostgreSQL does not, so only the PostgreSQL run catches a shadowing alias.
    """
    users = UserRepo(db)
    viewer = users.create(username="viewer", password_hash="h", role="user")
    owner = users.create(username="owner", password_hash="h", role="user")
    repo = AgentRepo(db)
    repo.create(agent_id="shown", user_id=owner, name="shown")
    repo.create(agent_id="denied", user_id=owner, name="denied")
    repo.set_shared("shown", True)
    repo.set_shared("denied", True)
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO org_assignments (resource_type, resource_key, subject_type, "
            "subject_id, mode, created_at) VALUES ('expert', 'denied', 'org', '', 'denied', 0)"
        )
    rows = repo.list_shared(exclude_user_id=viewer, viewer_user_id=viewer)
    assert [r.agent_id for r in rows] == ["shown"]


def test_sqlite_list_shared_applies_assignments(db: SqlitePool) -> None:
    _assert_list_shared_respects_assignments(db)


@requires_postgresql
@pytest.mark.postgresql
def test_postgresql_list_shared_applies_assignments() -> None:
    import psycopg
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    url = os.environ["OCTOP_TEST_DATABASE_URL"]
    schema = "list_shared_" + uuid.uuid4().hex[:12]
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA "{schema}"')
    info = conninfo_to_dict(url)
    info["options"] = f"-c search_path={schema}"
    db = PostgresPool(make_conninfo(**info))
    try:
        run_migrations(db)
        _assert_list_shared_respects_assignments(db)
    finally:
        db.close()
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')

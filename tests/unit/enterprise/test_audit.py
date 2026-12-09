"""Audit categories, the department snapshot, filters, and the 039 backfill."""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path

from octop.api.routers.enterprise_audit import AuditCategory
from octop.infra.db.migrate import _discover
from octop.infra.db.repos.audit import AuditRow
from octop.infra.db.repos.org_departments import OrgDepartmentRow
from octop.infra.db.services import RepoBundle
from octop.infra.enterprise.audit import csv_lines, json_lines
from octop.infra.utils.audit_categories import BOT_ACTION, CATEGORIES, category_for

_SQL = next(p for v, p in _discover("sqlite") if v == 39).read_text(encoding="utf-8")


def _sql_category(action: str) -> str:
    """Evaluate the migration's CASE for one action, in Python."""
    for line in _SQL.splitlines():
        line = line.strip()
        exact = re.match(r"WHEN action IN \(([^)]*)\) THEN '(\w+)'", line)
        if exact and action in re.findall(r"'([^']*)'", exact.group(1)):
            return exact.group(2)
        single = re.match(r"WHEN action = '([^']*)' THEN '(\w+)'", line)
        if single and action == single.group(1):
            return single.group(2)
        prefix = re.match(r"WHEN substr\(action, 1, (\d+)\) = '([^']*)' THEN '(\w+)'", line)
        if prefix:
            assert int(prefix.group(1)) == len(prefix.group(2)), line
            if action.startswith(prefix.group(2)):
                return prefix.group(3)
    return "other"


ACTIONS = [
    "auth.login",
    "auth.failed",
    "user.create",
    "user.set_role",
    "user.set_permissions",
    "user_role.update",
    "invite.redeem",
    "api_token.create",
    "admin.mfa_reset",
    "enterprise.directory.sync",
    "enterprise.assignments.update",
    "provider.update",
    "agent.create",
    "cron.delete",
    "skill_package.copied",
    "knowledge.upload",
    "connector.instance.create",
    "security.policy.update",
    "sso.ldap_config",
    "backup.restore",
    "bot.tool",
    "message.send",
]


def test_migration_backfill_matches_the_runtime_rules() -> None:
    for action in ACTIONS:
        assert _sql_category(action) == category_for(action), action
    pg = next(p for v, p in _discover("postgresql") if v == 39).read_text(encoding="utf-8")
    case = _SQL[_SQL.index("UPDATE audit_log SET category") : _SQL.index("WHERE category")]
    assert case in pg


def test_request_literal_lists_every_category() -> None:
    assert set(AuditCategory.__args__) == set(CATEGORIES)


def test_write_records_category_and_department(repos: RepoBundle) -> None:
    repos.org_department_repo.replace_all(
        [
            OrgDepartmentRow(
                department_id="d_sales",
                parent_id=None,
                name="Sales",
                path="/d_sales/",
                external_id="1",
            ),
            OrgDepartmentRow(
                department_id="d_east",
                parent_id="d_sales",
                name="East",
                path="/d_sales/d_east/",
                external_id="2",
            ),
            OrgDepartmentRow(
                department_id="d_dev",
                parent_id=None,
                name="Dev",
                path="/d_dev/",
                external_id="3",
            ),
        ]
    )
    for name, dept in (("amy", "d_east"), ("bob", "d_dev")):
        uid = repos.user_repo.create(username=name, password_hash="x", role="user")
        repos.user_repo.set_directory_fields(uid, department_id=dept, employment_status="active")
    audit = repos.audit_repo
    audit.write(actor="amy", action="auth.login")
    audit.write(actor="bob", action="user.set_role", target="amy")
    audit.write(actor="amy", action="bot.tool", target="read_file")
    audit.write(actor="_system", action="backup.auto_ok")
    audit.write(actor="amy", action="whatever", category=BOT_ACTION)

    rows = audit.query(limit=10)
    assert [r.category for r in rows][::-1] == [
        "auth",
        "permissions",
        "bot_action",
        "system",
        "bot_action",
    ]
    assert rows[-1].department_id == "d_east"
    assert next(r for r in rows if r.actor == "_system").department_id is None

    # A department filter includes the departments under it.
    sales = audit.query(department_path="/d_sales/", limit=10)
    assert {r.actor for r in sales} == {"amy"}
    assert len(audit.query(categories=["auth", "permissions"], limit=10)) == 2
    assert [r.actor for r in audit.query(actor="bob", limit=10)] == ["bob"]

    # Moving department later does not rewrite history.
    uid = repos.user_repo.get_by_username("amy").id
    repos.user_repo.set_directory_fields(uid, department_id="d_dev", employment_status="active")
    assert {r.actor for r in audit.query(department_path="/d_sales/", limit=10)} == {"amy"}

    # Paging backwards by id.
    first = audit.query(limit=2)
    rest = audit.query(before_id=first[-1].id, limit=10)
    assert len(first) + len(rest) == 5
    assert not {r.id for r in first} & {r.id for r in rest}

    assert audit.delete_category_before(BOT_ACTION, 2**40) == 2
    assert all(r.category != BOT_ACTION for r in audit.query(limit=10))


def test_department_filter_is_literal(repos: RepoBundle) -> None:
    repos.org_department_repo.replace_all(
        [
            OrgDepartmentRow(
                department_id="a_b",
                parent_id=None,
                name="A",
                path="/a_b/",
                external_id="1",
            ),
            OrgDepartmentRow(
                department_id="axb",
                parent_id=None,
                name="X",
                path="/axb/",
                external_id="2",
            ),
        ]
    )
    uid = repos.user_repo.create(username="cat", password_hash="x", role="user")
    repos.user_repo.set_directory_fields(uid, department_id="axb", employment_status="active")
    repos.audit_repo.write(actor="cat", action="auth.login")
    assert repos.audit_repo.query(department_path="/a_b/", limit=5) == []


def _row(**kw: object) -> AuditRow:
    base: dict[str, object] = {
        "id": 1,
        "ts": 0,
        "actor": "amy",
        "action": "auth.login",
        "target": None,
        "payload": None,
        "category": "auth",
        "department_id": None,
    }
    base.update(kw)
    return AuditRow(**base)  # type: ignore[arg-type]


def test_csv_quotes_formulas_and_has_bom() -> None:
    text = "".join(csv_lines([_row(target="=HYPERLINK(1)"), _row(id=2, actor="-x")]))
    assert text.startswith("﻿")
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    assert rows[0][0] == "id" and rows[1][1] == "1970-01-01T00:00:00Z"
    assert rows[1][6] == "'=HYPERLINK(1)"
    assert rows[2][3] == "'-x"


def test_json_export_is_an_array() -> None:
    data = json.loads("".join(json_lines([_row(), _row(id=2)])))
    assert [item["id"] for item in data] == [1, 2]
    assert json.loads("".join(json_lines([]))) == []


def test_old_sqlite_database_gains_the_columns(tmp_path: Path) -> None:
    from octop.infra.db.migrate import run_migrations
    from octop.infra.db.pool import SqlitePool

    pool = SqlitePool(tmp_path / "o.db")
    run_migrations(pool)
    with pool.connect() as conn:
        conn.execute("UPDATE _schema_version SET version = 38")
    run_migrations(pool)  # 039 again on a database that already has the columns
    with pool.connect() as conn:
        assert conn.execute("SELECT version FROM _schema_version").fetchone()[0] == 46


def test_paging_follows_write_order_when_clocks_disagree(repos: RepoBundle) -> None:
    for _ in range(3):
        repos.audit_repo.write(actor="amy", action="auth.login")
    ids = sorted(r.id for r in repos.audit_repo.query(limit=10))
    with repos.db.transaction() as conn:
        for row_id, ts in zip(ids, (200, 100, 300), strict=True):
            conn.execute("UPDATE audit_log SET ts = ? WHERE id = ?", (ts, row_id))
    first = repos.audit_repo.query(limit=2)
    rest = repos.audit_repo.query(before_id=first[-1].id, limit=2)
    assert [r.id for r in first + rest] == ids[::-1]


def test_api_token_actor_is_the_member(repos: RepoBundle) -> None:
    repos.org_department_repo.replace_all(
        [
            OrgDepartmentRow(
                department_id="d_sales",
                parent_id=None,
                name="Sales",
                path="/d_sales/",
                external_id="1",
            )
        ]
    )
    uid = repos.user_repo.create(username="amy", password_hash="x", role="user")
    repos.user_repo.set_directory_fields(uid, department_id="d_sales", employment_status="active")
    repos.audit_repo.write(actor=f"user:{uid}", action="api_token.create", target="t1")
    row = repos.audit_repo.query(limit=1)[0]
    assert row.category == "members" and row.department_id == "d_sales"
    assert [r.id for r in repos.audit_repo.query(actor="amy", limit=5)] == [row.id]
    assert [r.id for r in repos.audit_repo.query(department_path="/d_sales/", limit=5)] == [row.id]


def test_a_skipped_039_is_repaired(repos: RepoBundle) -> None:
    """A database whose recorded version already passed 039 still gets its columns."""
    from octop.infra.db.migrate import _max_discovered_version, _table_columns, run_migrations

    db = repos.db
    uid = repos.user_repo.create(username="amy", password_hash="x", role="user")
    repos.user_repo.set_directory_fields(uid, department_id="d_sales", employment_status="active")
    with db.transaction() as conn:
        conn.execute("DROP INDEX IF EXISTS idx_audit_category")
        conn.execute("ALTER TABLE audit_log DROP COLUMN category")
        conn.execute("ALTER TABLE audit_log DROP COLUMN department_id")
        conn.execute(
            "INSERT INTO audit_log(ts, actor, action) VALUES (1, ?, 'api_token.create')",
            (f"user:{uid}",),
        )
        conn.execute("UPDATE _schema_version SET version = 999")
    run_migrations(db)
    assert {"category", "department_id"} <= _table_columns(db, "audit_log")
    row = repos.audit_repo.query(limit=1)[0]
    assert row.category == "members" and row.department_id == "d_sales"
    with db.connect() as conn:
        version = conn.execute("SELECT version FROM _schema_version").fetchone()
    assert (version["version"] if hasattr(version, "keys") else version[0]) == (
        _max_discovered_version(db.dialect)
    )

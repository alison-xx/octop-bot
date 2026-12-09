"""The company policy engine on SQLite and PostgreSQL: scopes, ceilings, locks, failing closed."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from octop.infra.db.repos.org_departments import OrgDepartmentRow
from octop.infra.db.services import RepoBundle
from octop.infra.enterprise import policies
from octop.infra.enterprise.policies import Entry, PolicySpec
from octop.infra.errors import ErrorCode, OctopError


@pytest.fixture
def company(repos: RepoBundle, monkeypatch: pytest.MonkeyPatch) -> tuple[RepoBundle, int, str]:
    """``ann`` in Sales › East, in the enabled group ``design``."""
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    repos.org_department_repo.replace_all(
        [
            OrgDepartmentRow("d_sales", None, "Sales", "/d_sales/", "1"),
            OrgDepartmentRow("d_east", "d_sales", "East", "/d_sales/d_east/", "2"),
        ]
    )
    ann = repos.user_repo.create(username="ann", role="user")
    repos.user_repo.set_directory_fields(ann, department_id="d_east", employment_status="active")
    group = repos.user_group_repo.create(name="design", description=None)
    repos.user_group_member_repo.add(group.user_group_id, ann)
    return repos, ann, group.user_group_id


def _set(repos: RepoBundle, scope: str, sid: str, key: str, value, locked: bool = False) -> None:
    repos.org_policy_repo.set_value(scope, sid, key, value, locked=locked)


def test_defaults_when_nothing_is_set(company) -> None:
    repos, ann, _ = company
    values = policies.member_values(repos, ann)
    assert values["bots.self_create"] is True
    assert values["bots.max"] is None
    assert values["personal.own_keys_allowed"] is False
    assert values["data.watermark"] is False


def test_narrower_scopes_override_in_order(company) -> None:
    repos, ann, group = company
    key = policies.BOTS_SELF_CREATE.key
    _set(repos, "org", "", key, True)
    _set(repos, "department", "d_sales", key, True)
    got = policies.effective(repos, ann)[key]
    assert (got.value, got.source_type, got.source_id) == (True, "org", "")

    _set(repos, "group", group, key, False)
    got = policies.effective(repos, ann)[key]
    assert (got.value, got.source_type, got.source_id) == (False, "group", group)

    # A ceiling cannot be loosened further down, even by the member's own row.
    _set(repos, "user", str(ann), key, True)
    assert policies.effective(repos, ann)[key].value is False


def test_ceiling_only_gets_stricter_and_an_override_key_replaces(company) -> None:
    repos, ann, _ = company
    _set(repos, "org", "", "bots.max", 3)
    _set(repos, "department", "d_east", "bots.max", 10)
    assert policies.effective(repos, ann)["bots.max"].value == 3
    _set(repos, "role", "user", "bots.max", 1)
    got = policies.effective(repos, ann)["bots.max"]
    assert (got.value, got.source_type) == (1, "role")

    # An override (non-ceiling) key: the narrower scope wins either way.
    spec = PolicySpec("test.override", "enum", "b", "c", options=("a", "b", "c"))
    rows = [
        _row("org", "", "test.override", "a"),
        _row("user", str(ann), "test.override", "c"),
    ]
    assert policies.resolve(spec, rows, policies.subject_for(repos, ann)).value == "c"


def test_a_parent_department_reaches_its_children(company) -> None:
    repos, ann, _ = company
    _set(repos, "department", "d_sales", "personal.own_keys_allowed", True)
    got = policies.effective(repos, ann)["personal.own_keys_allowed"]
    assert (got.value, got.source_type, got.source_id) == (True, "department", "d_sales")


def test_locked_rows_stop_narrower_scopes(company) -> None:
    repos, ann, _ = company
    spec = PolicySpec("test.override", "enum", "b", "c", options=("a", "b", "c"))
    rows = [
        _row("org", "", "test.override", "b", locked=True),
        _row("department", "d_east", "test.override", "c"),
        _row("user", str(ann), "test.override", "a"),
    ]
    got = policies.resolve(spec, rows, policies.subject_for(repos, ann))
    assert (got.value, got.source_type, got.locked_by) == ("b", "org", ("org", ""))


def test_several_groups_take_the_stricter_value(repos: RepoBundle, monkeypatch) -> None:
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    bob = repos.user_repo.create(username="bob", role="user")
    for name, limit in (("a", 5), ("b", 2)):
        group = repos.user_group_repo.create(name=name, description=None)
        repos.user_group_member_repo.add(group.user_group_id, bob)
        _set(repos, "group", group.user_group_id, "bots.max", limit)
    assert policies.effective(repos, bob)["bots.max"].value == 2


def test_a_bad_stored_value_counts_as_the_strictest(company) -> None:
    repos, ann, _ = company
    _set(repos, "org", "", "bots.self_create", "yes please")
    _set(repos, "org", "", "bots.max", -5)
    assert policies.effective(repos, ann)["bots.self_create"].value is False
    assert policies.effective(repos, ann)["bots.max"].value == 0


def test_org_only_keys_ignore_narrower_rows(company) -> None:
    repos, ann, _ = company
    _set(repos, "org", "", "data.watermark", True)
    _set(repos, "user", str(ann), "data.watermark", False)
    assert policies.effective(repos, ann)["data.watermark"].value is True
    assert policies.company_value(repos, policies.DATA_WATERMARK) is True


def test_policies_bind_members_of_an_enterprise_only(company, monkeypatch) -> None:
    repos, ann, _ = company
    root = repos.user_repo.create(username="root", role="admin")
    _set(repos, "org", "", "bots.self_create", False)
    spec = policies.BOTS_SELF_CREATE
    assert policies.enforced(repos, ann, spec) is False
    assert policies.enforced(repos, root, spec) is True  # the operator's admin
    assert policies.enforced(repos, None, spec) is True
    monkeypatch.delenv("OCTOP_BOT_ENTERPRISE")
    assert policies.enforced(repos, ann, spec) is True
    assert policies.enforced(repos, ann, policies.PERSONAL_OWN_KEYS) is True


def test_a_failed_read_enforces_the_strictest_value(company, monkeypatch) -> None:
    repos, ann, _ = company

    def boom(*_a, **_k):
        raise RuntimeError("database gone")

    monkeypatch.setattr(repos.org_policy_repo, "for_key", boom)
    assert policies.enforced(repos, ann, policies.PERSONAL_OWN_KEYS) is False
    assert policies.enforced(repos, ann, policies.BOTS_MAX) == 0


def test_save_scope_validates_replaces_and_audits(company) -> None:
    repos, ann, _ = company
    saved = policies.save_scope(
        repos,
        "department",
        "d_east",
        [Entry("bots.max", 4), Entry("bots.self_create", False, locked=True)],
        by=ann,
        actor="ops",
    )
    assert [(e.key, e.value, e.locked) for e in saved] == [
        ("bots.max", 4, False),
        ("bots.self_create", False, True),
    ]
    policies.save_scope(repos, "department", "d_east", [Entry("bots.max", 2)], by=ann, actor="ops")
    rows = repos.org_policy_repo.for_scope("department", "d_east")
    assert [(r.key, r.value) for r in rows] == [("bots.max", 2)]

    audit = repos.audit_repo.query(action="enterprise.policies.update", limit=5)
    assert len(audit) == 2 and audit[0].category == "security"
    assert audit[0].target == "department:d_east"
    assert json.loads(audit[0].payload or "{}") == {"bots.max": {"locked": False, "value": 2}}

    for scope, sid, entries in (
        ("department", "nope", []),
        ("group", "nope", []),
        ("role", "ghost", []),
        ("user", "x", []),
        ("team", "", []),
        ("org", "", [Entry("no.such.key", 1)]),
        ("org", "", [Entry("bots.max", "many")]),
        ("org", "", [Entry("bots.max", True)]),
        ("org", "", [Entry("bots.max", 1), Entry("bots.max", 2)]),
        ("user", str(ann), [Entry("data.watermark", True)]),
    ):
        with pytest.raises(OctopError):
            policies.save_scope(repos, scope, sid, entries, by=ann, actor="ops")


def test_bot_creation_limits(company) -> None:
    repos, ann, _ = company
    policies.assert_may_create_bot(repos, ann)
    _set(repos, "org", "", "bots.max", 1)
    repos.agent_repo.create(agent_id="b1", user_id=ann, name="One")
    with pytest.raises(OctopError) as exc:
        policies.assert_may_create_bot(repos, ann)
    assert exc.value.code == ErrorCode.AGENT_QUOTA_EXCEEDED

    _set(repos, "org", "", "bots.max", None)
    _set(repos, "org", "", "bots.self_create", False)
    with pytest.raises(OctopError) as exc:
        policies.assert_may_create_bot(repos, ann)
    assert exc.value.code == ErrorCode.ENTERPRISE_POLICY_DENIED
    with policies.company_action():
        policies.assert_may_create_bot(repos, ann)  # the company's own installs go through


def test_the_chief_and_company_bots_do_not_count(company) -> None:
    repos, ann, _ = company
    _set(repos, "org", "", "bots.max", 1)
    repos.agent_repo.create(agent_id="chief1", user_id=ann, name="Chief")
    repos.settings_repo.set(f"octop_bot:chief:{ann}", "chief1")
    repos.agent_repo.create(agent_id="hr", user_id=ann, name="HR helper")
    repos.org_install_repo.record("expert_template", "tpl", ann, "hr", 1)
    policies.assert_may_create_bot(repos, ann)
    repos.agent_repo.create(agent_id="mine", user_id=ann, name="Mine")
    with pytest.raises(OctopError):
        policies.assert_may_create_bot(repos, ann)


def test_legacy_switches_read_and_write_the_org_policy(company) -> None:
    from octop.infra.enterprise import action_recording, settings, watermark

    repos, _ann, _ = company
    watermark.set_watermark(repos, True)
    action_recording.set_action_recording(repos, True)
    assert settings.read(repos) == {"action_recording": True, "watermark": True}
    rows = {r.key: r.value for r in repos.org_policy_repo.for_scope("org", "")}
    assert rows == {"data.action_recording": True, "data.watermark": True}


def test_migration_moves_the_settings_switches(tmp_path: Path, monkeypatch) -> None:
    from octop.infra.db.migrate import run_migrations
    from octop.infra.db.pool import SqlitePool

    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    pool = SqlitePool(tmp_path / "o.db")
    run_migrations(pool)
    with pool.connect() as conn:
        conn.execute("DROP TABLE org_policies")
        conn.execute("UPDATE _schema_version SET version = 42")
        conn.execute("INSERT INTO settings(key, value) VALUES ('enterprise.watermark', '1')")
        conn.execute("INSERT INTO settings(key, value) VALUES ('enterprise.action_recording', '0')")
    run_migrations(pool)
    repos = RepoBundle.from_pool(pool)
    assert policies.company_value(repos, policies.DATA_WATERMARK) is True
    assert policies.company_value(repos, policies.DATA_ACTION_RECORDING) is False
    with pool.connect() as conn:
        assert conn.execute("SELECT version FROM _schema_version").fetchone()[0] == 43


def test_list_policies_narrow_to_entries_inside_both(company) -> None:
    def within(a: str, b: str) -> bool:
        return a == b or a.startswith(b.rstrip("/") + "/")

    spec = PolicySpec("test.dirs", "list", None, None, ceiling=True, narrower_item=within)
    assert policies.stricter(spec, None, ["/w"]) == ["/w"]
    assert policies.stricter(spec, ["/w"], ["/w/a", "/x"]) == ["/w/a"]
    assert policies.stricter(spec, ["/w/a", "/y"], ["/w"]) == ["/w/a"]


def _row(scope: str, sid: str, key: str, value, locked: bool = False):
    from octop.infra.db.repos.org_policies import OrgPolicyRow

    return OrgPolicyRow(scope, sid, key, value, locked, None, 0)

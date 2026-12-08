"""Enterprise role templates are plain role templates, seeded only on an enterprise instance."""

from __future__ import annotations

from pathlib import Path

import pytest

from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.repos.user_roles import (
    BUILTIN_USER_ROLE_IDS,
    ORG_ADMIN_ROLE_ID,
    ORG_OWNER_ROLE_ID,
    UserRoleRepo,
)
from octop.infra.enterprise.roles import seed_enterprise_roles
from octop.infra.users.permissions import (
    ORG_PERMISSION_KEYS,
    PERMISSIONS,
    validate_permission_keys,
)


@pytest.fixture
def pool(tmp_path: Path) -> SqlitePool:
    db = SqlitePool(tmp_path / "octop.db")
    run_migrations(db)
    return db


def test_org_keys_are_admin_keys_with_both_labels() -> None:
    assert {
        f"org.{name}"
        for name in [
            "overview",
            "members",
            "models",
            "bots",
            "knowledge",
            "skills",
            "connectors",
            "computers",
            "policies",
            "usage",
            "quota",
            "audit",
            "handover",
        ]
    } == ORG_PERMISSION_KEYS
    for key in ORG_PERMISSION_KEYS:
        perm = PERMISSIONS[key]
        assert perm.category == "admin" and perm.assignable
        assert perm.label_zh and perm.label_en and perm.page == "enterprise"
    assert validate_permission_keys(sorted(ORG_PERMISSION_KEYS)) == sorted(ORG_PERMISSION_KEYS)


def test_not_seeded_outside_an_enterprise_instance(
    pool: SqlitePool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OCTOP_BOT_ENTERPRISE", raising=False)
    assert seed_enterprise_roles(pool) == []
    assert UserRoleRepo(pool).get(ORG_OWNER_ROLE_ID) is None


def test_seeded_once_and_never_admin(pool: SqlitePool, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    assert seed_enterprise_roles(pool) == [ORG_OWNER_ROLE_ID, ORG_ADMIN_ROLE_ID]
    assert seed_enterprise_roles(pool) == []
    repo = UserRoleRepo(pool)
    owner = repo.get(ORG_OWNER_ROLE_ID)
    admin = repo.get(ORG_ADMIN_ROLE_ID)
    assert owner is not None and admin is not None
    assert not owner.is_admin and not admin.is_admin
    assert owner.user_role_name == "企业所有者"
    assert admin.user_role_name == "企业管理员"
    assert set(owner.permissions) >= ORG_PERMISSION_KEYS
    assert set(admin.permissions) >= ORG_PERMISSION_KEYS
    assert "user_roles" in owner.permissions
    assert "user_roles" not in admin.permissions
    # Host-level keys stay with the operator account.
    for key in ("envs", "backup", "tls", "update", "storage_backends", "plugins", "terminal"):
        assert key not in owner.permissions
    assert {ORG_OWNER_ROLE_ID, ORG_ADMIN_ROLE_ID} <= BUILTIN_USER_ROLE_IDS


def test_a_taken_name_skips_that_template(
    pool: SqlitePool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    UserRoleRepo(pool).create(user_role_name="企业管理员", permissions=["browser"], policies=[])
    assert seed_enterprise_roles(pool) == [ORG_OWNER_ROLE_ID]
    assert UserRoleRepo(pool).get(ORG_ADMIN_ROLE_ID) is None

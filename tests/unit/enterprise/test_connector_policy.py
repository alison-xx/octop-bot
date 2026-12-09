"""Company policies on members' own connectors (E2d): ``connectors.personal_oauth``,
``connectors.allowlist`` and ``connectors.custom_mcp``.

Runs on SQLite and, with ``OCTOP_TEST_DATABASE_URL``, on PostgreSQL (``repos`` fixture).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from octop.config import OctopConfig
from octop.infra.connectors.policy import ConnectorPolicy
from octop.infra.connectors.service import ConnectorService
from octop.infra.db.repos._base import now_ts
from octop.infra.db.services import RepoBundle
from octop.infra.enterprise import connectors as company
from octop.infra.enterprise import policies
from octop.infra.errors import OctopError
from octop.infra.users.identity import User

LINEAR = {"transport": "streamable_http", "url": "https://mcp.linear.app/mcp", "shared": True}


@pytest.fixture
def setup(repos: RepoBundle, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    repos.connector_repo.set_usage_policy(ConnectorPolicy(repos))
    svc = ConnectorService(
        repo=repos.connector_repo,
        secret_repo=repos.secret_repo,
        settings_repo=repos.settings_repo,
        config=OctopConfig(),
    )
    ids = {name: repos.user_repo.create(username=name, role="user") for name in ("ann", "bob")}
    ids["ops"] = repos.user_repo.create(username="ops", role="admin")
    return repos, svc, ids


def _connector(repos: RepoBundle, owner: int, kind: str, *, shared: bool = False) -> str:
    instance_id = f"inst_{kind}_{owner}"
    repos.connector_repo.create(
        instance_id=instance_id,
        user_id=owner,
        kind=kind,
        display_name=f"{kind} {owner}",
        mcp_server_name=f"{kind}__{owner}",
        shared=shared,
    )
    repos.connector_repo.upsert_credentials(instance_id=instance_id, blob=b"sealed")
    return instance_id


def _set(repos: RepoBundle, scope: str, sid: str, key: str, value: Any) -> None:
    repos.org_policy_repo.set_value(scope, sid, key, value, locked=False)


def _visible(repos: RepoBundle, user_id: int) -> set[str]:
    return {row.instance_id for row in repos.connector_repo.list_visible(user_id)}


def test_allowlist_keeps_other_connectors_out_of_turns_but_listed(setup) -> None:
    repos, svc, ids = setup
    github = _connector(repos, ids["ann"], "github")
    notion = _connector(repos, ids["ann"], "notion")
    assert _visible(repos, ids["ann"]) == {github, notion}

    _set(repos, "org", "", "connectors.allowlist", ["github"])
    assert _visible(repos, ids["ann"]) == {github}
    assert "notion__" + str(ids["ann"]) not in svc.list_active_mcp_server_names(ids["ann"])
    # Still listed, marked, so its owner can remove it.
    listed = {row["instance_id"]: row["usable"] for row in svc.list_instances_for_api(ids["ann"])}
    assert listed == {github: True, notion: False}

    # Adding one outside the list is refused; one inside is fine.
    with pytest.raises(OctopError) as err:
        repos.connector_repo.usage_policy.check_add(ids["ann"], "notion")
    assert err.value.code == "ENTERPRISE_POLICY_DENIED"
    repos.connector_repo.usage_policy.check_add(ids["ann"], "github")


def test_a_narrower_scope_cannot_widen_the_allowlist(setup) -> None:
    repos, _svc, ids = setup
    github = _connector(repos, ids["ann"], "github")
    notion = _connector(repos, ids["ann"], "notion")
    _set(repos, "org", "", "connectors.allowlist", ["github"])
    _set(repos, "user", str(ids["ann"]), "connectors.allowlist", ["github", "notion"])
    assert _visible(repos, ids["ann"]) == {github}
    _set(repos, "user", str(ids["ann"]), "connectors.allowlist", None)
    assert notion not in _visible(repos, ids["ann"])


def test_personal_off_blocks_own_and_shared_but_not_company_connectors(setup) -> None:
    repos, svc, ids = setup
    own = _connector(repos, ids["ann"], "github")
    shared = _connector(repos, ids["bob"], "notion", shared=True)
    company_row = _connector(repos, ids["ops"], "tencent-docs")
    ops = repos.user_repo.get(ids["ops"])
    assert ops is not None
    company.adopt(
        SimpleNamespace(repos=repos, audit_repo=repos.audit_repo),
        User(id=ops.id, username=ops.username, role="admin", display_name=None, permissions=[]),
        company_row,
    )
    with repos.db.transaction() as conn:
        conn.execute(
            "INSERT INTO org_assignments(resource_type, resource_key, subject_type, subject_id,"
            " mode, include_children, created_by, created_at)"
            " VALUES ('connector', ?, 'org', '', 'available', 1, 1, ?)",
            (company_row, now_ts()),
        )
    assert _visible(repos, ids["ann"]) == {own, shared, company_row}

    _set(repos, "user", str(ids["ann"]), "connectors.personal_oauth", False)
    assert _visible(repos, ids["ann"]) == {company_row}
    # Bob's policy is unchanged: his shared connector still works for him.
    assert shared in _visible(repos, ids["bob"])

    # A colleague's connector needs both policies: blocking Bob hides his share from Ann too.
    _set(repos, "user", str(ids["ann"]), "connectors.personal_oauth", True)
    _set(repos, "user", str(ids["bob"]), "connectors.allowlist", ["github"])
    assert _visible(repos, ids["ann"]) == {own, company_row}


def test_custom_mcp_off_drops_own_and_shared_servers(setup) -> None:
    repos, svc, ids = setup
    svc.put_custom_servers(ids["bob"], {"linear": LINEAR})
    svc.put_custom_servers(ids["ann"], {"mine": {**LINEAR, "shared": False}})
    assert svc.custom_harness_configs(ids["ann"])
    assert "mine" in svc.list_active_mcp_server_names(ids["ann"])

    _set(repos, "user", str(ids["ann"]), "connectors.custom_mcp", False)
    assert svc.custom_harness_configs(ids["ann"]) == {}
    assert svc.list_active_mcp_server_names(ids["ann"]) == []
    assert all(not row["usable"] for row in svc.list_instances_for_api(ids["ann"]))
    with pytest.raises(OctopError):
        svc.put_custom_servers(ids["ann"], {"mine": {**LINEAR, "shared": False}, "new": LINEAR})
    # Removing servers stays possible.
    assert svc.put_custom_servers(ids["ann"], {}) == {}

    # Bob's shared server also needs Bob's policy.
    _set(repos, "user", str(ids["ann"]), "connectors.custom_mcp", True)
    assert svc.custom_harness_configs(ids["ann"])
    _set(repos, "user", str(ids["bob"]), "connectors.custom_mcp", False)
    assert svc.custom_harness_configs(ids["ann"]) == {}


def test_operator_admin_and_other_editions_are_not_bound(
    setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    repos, svc, ids = setup
    _set(repos, "org", "", "connectors.personal_oauth", False)
    _set(repos, "org", "", "connectors.custom_mcp", False)
    admin_own = _connector(repos, ids["ops"], "github")
    ann_own = _connector(repos, ids["ann"], "github")
    assert admin_own in _visible(repos, ids["ops"])
    assert ann_own not in _visible(repos, ids["ann"])

    monkeypatch.delenv("OCTOP_BOT_ENTERPRISE")
    assert ann_own in _visible(repos, ids["ann"])
    svc.put_custom_servers(ids["ann"], {"mine": LINEAR})


def test_a_failed_policy_read_narrows(setup, monkeypatch: pytest.MonkeyPatch) -> None:
    repos, _svc, ids = setup
    own = _connector(repos, ids["ann"], "github")

    def boom(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("db down")

    monkeypatch.setattr(repos.org_policy_repo, "for_key", boom)
    assert own not in _visible(repos, ids["ann"])


def test_allowlist_entries_must_be_catalog_connectors() -> None:
    spec = policies.CONNECTORS_ALLOWLIST
    assert policies._norm(spec, ["GitHub", "github"]) == ["github"]
    with pytest.raises(ValueError):
        policies._norm(spec, ["no-such-connector"])
    with pytest.raises(ValueError):
        policies._norm(spec, ["custom-mcp"])

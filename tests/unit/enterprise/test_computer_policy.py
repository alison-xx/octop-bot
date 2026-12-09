"""Company limits on members' cloud computers (E2c): start, reaper, and the admin console."""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest

from octop.infra.cloud.computers import manager as computers
from octop.infra.cloud.computers.backend import CloudComputer
from octop.infra.db.services import RepoBundle
from octop.infra.enterprise import computer_policy, policies
from octop.infra.enterprise.policies import Entry
from octop.infra.errors import ErrorCode, OctopError
from tests.unit.cloud.test_cloud_computers import Billing, Clock, Driver, Settings


class Bots:
    def __init__(self) -> None:
        self.rows: dict[str, Any] = {}

    def add(self, agent_id: str, user_id: int) -> None:
        self.rows[agent_id] = SimpleNamespace(agent_id=agent_id, user_id=user_id, name=agent_id)

    def get(self, agent_id: str) -> Any:
        return self.rows.get(agent_id)

    def list_shadows(self, user_id: int | None = None) -> list[Any]:
        return []


@pytest.fixture
def company(repos: RepoBundle, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    monkeypatch.setattr(computers.ComputerManager, "_start_reaper", lambda self: None)
    sam = repos.user_repo.create(username="sam", role="user")
    root = repos.user_repo.create(username="root", role="admin")
    bots = Bots()
    for agent_id, owner in [("a1", sam), ("a2", sam), ("r1", root)]:
        bots.add(agent_id, owner)
    repos = dataclasses.replace(repos, agent_repo=bots)  # type: ignore[arg-type]
    services = SimpleNamespace(settings_repo=Settings(), agent_repo=bots, repos=repos)
    driver, clock = Driver(), Clock()
    manager = computers.ComputerManager(services, driver, billing=Billing(), clock=clock)  # type: ignore[arg-type]
    return SimpleNamespace(
        repos=repos, manager=manager, driver=driver, clock=clock, sam=sam, root=root
    )


def _org(repos: RepoBundle, **values: Any) -> None:
    entries = [Entry(key, value) for key, value in values.items()]
    policies.save_scope(repos, "org", "", entries, by=1, actor="ops")


def _use(c: Any, agent_id: str, user_id: int) -> None:
    CloudComputer(c.manager, user_id=user_id, agent_id=agent_id).execute("ls")


def _denied(call: Any) -> OctopError:
    with pytest.raises(OctopError) as caught:
        call()
    assert caught.value.code == ErrorCode.ENTERPRISE_POLICY_DENIED
    return caught.value


def test_members_get_one_standard_computer_by_default(company: Any) -> None:
    c = company
    _use(c, "a1", c.sam)
    error = _denied(lambda: _use(c, "a2", c.sam))
    assert error.details == {"limit": 1, "running": 1}
    assert c.driver.calls == [("start", "a1")]
    # The operator's admin keeps the server's own limit of two.
    _use(c, "r1", c.root)


def test_a_forbidden_computer_never_starts(company: Any) -> None:
    c = company
    _org(c.repos, **{"computer.allowed": False})
    _denied(lambda: _use(c, "a1", c.sam))
    assert c.driver.calls == []


def test_a_larger_spec_than_allowed_is_refused(company: Any) -> None:
    c = company
    record = c.manager.record("a1", c.sam)
    record.spec = "pro"
    c.manager._save(record)
    _denied(lambda: _use(c, "a1", c.sam))
    _org(c.repos, **{"computer.max_spec": "pro"})
    _use(c, "a1", c.sam)


def test_the_reaper_pauses_what_policy_no_longer_allows(company: Any) -> None:
    c = company
    _org(c.repos, **{"computer.max_running": 2})
    _use(c, "a1", c.sam)
    _use(c, "a2", c.sam)
    _org(c.repos, **{"computer.max_running": 2, "computer.allowed": False})
    c.manager.tick()
    assert not c.manager.is_running("a1", c.sam) and not c.manager.is_running("a2", c.sam)
    assert ("pause", "ins-1") in c.driver.calls


def test_a_shorter_idle_pause(company: Any) -> None:
    c = company
    _org(c.repos, **{"computer.idle_pause_minutes": 3})
    _use(c, "a1", c.sam)
    c.clock.now += 2 * 60
    c.manager.tick()
    assert c.manager.is_running("a1", c.sam)
    c.clock.now += 61
    c.manager.tick()
    assert not c.manager.is_running("a1", c.sam)


def test_an_unreadable_policy_refuses(company: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    c = company
    monkeypatch.setattr(c.repos.org_policy_repo, "for_key", Mock(side_effect=RuntimeError("db")))
    _denied(lambda: _use(c, "a1", c.sam))


def test_other_editions_are_not_limited(company: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    c = company
    _org(c.repos, **{"computer.allowed": False})
    monkeypatch.delenv("OCTOP_BOT_ENTERPRISE")
    _use(c, "a1", c.sam)
    _use(c, "a2", c.sam)


def test_admins_list_pause_and_delete_members_computers(company: Any) -> None:
    c = company
    _org(c.repos, **{"computer.max_running": 2})
    _use(c, "a1", c.sam)
    _use(c, "a2", c.sam)
    _use(c, "r1", c.root)
    listed = computer_policy.member_computers(c.repos, c.manager)
    assert [(m.agent_id, m.username, m.state) for m in listed] == [
        ("a1", "sam", "running"),
        ("a2", "sam", "running"),
    ]

    done, failed = computer_policy.bulk(
        c.repos, c.manager, "pause", ["a1", "r1", "nope"], actor="ops"
    )
    assert done == ["a1"] and failed == ["r1", "nope"]
    assert not c.manager.is_running("a1", c.sam) and c.manager.is_running("r1", c.root)

    done, failed = computer_policy.bulk(c.repos, c.manager, "delete", ["a2"], actor="ops")
    assert done == ["a2"] and failed == []
    assert ("stop", "ins-2") in c.driver.calls
    states = {m.agent_id: m.state for m in computer_policy.member_computers(c.repos, c.manager)}
    assert states == {"a1": "paused"}

    audit = c.repos.audit_repo.query(action="enterprise.computers.pause", limit=5)
    assert len(audit) == 1 and audit[0].category == "security"
    assert c.repos.audit_repo.query(action="enterprise.computers.delete", limit=5)

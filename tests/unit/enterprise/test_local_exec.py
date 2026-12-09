"""Company limits on members' own computers (E2b): resolution, the pairing check, every call."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest

from octop.infra.cloud.devices.hub import DeviceHub, LocalRequest
from octop.infra.enterprise import local_exec, policies
from octop.infra.enterprise.policies import EXEC_LOCAL_CEILING, EXEC_LOCAL_DIRS, Entry
from octop.infra.errors import ErrorCode, OctopError

HOME = "/Users/sam"


@pytest.fixture
def member(repos, monkeypatch):
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    return repos.user_repo.create(username="sam", role="user")


def _org(repos, *entries: Entry) -> None:
    policies.save_scope(repos, "org", "", list(entries), by=1, actor="ops")


def test_members_may_use_any_folder_by_default(repos, member) -> None:
    assert local_exec.local_allowed(repos, member)
    assert local_exec.refusal(repos, member, "/Users/sam/Anything", HOME) is None


def test_never_refuses_connecting_and_every_call(repos, member) -> None:
    _org(repos, Entry(EXEC_LOCAL_CEILING.key, "never", False))
    assert not local_exec.local_allowed(repos, member)
    assert "does not allow" in (local_exec.refusal(repos, member, "/Users/sam", HOME) or "")
    with pytest.raises(OctopError) as caught:
        local_exec.assert_may_connect(repos, member, "/Users/sam", HOME)
    assert caught.value.code == ErrorCode.ENTERPRISE_POLICY_DENIED


def test_a_member_scope_cannot_loosen_the_company_ceiling(repos, member) -> None:
    _org(repos, Entry(EXEC_LOCAL_CEILING.key, "never", False))
    policies.save_scope(
        repos,
        "user",
        str(member),
        [Entry(EXEC_LOCAL_CEILING.key, "always", False)],
        by=1,
        actor="ops",
    )
    assert policies.enforced(repos, member, EXEC_LOCAL_CEILING) == "never"


def test_folders_limit_the_connected_folder(repos, member) -> None:
    _org(repos, Entry(EXEC_LOCAL_DIRS.key, ["~/Documents/Work", "D:\\Shared"], False))
    assert local_exec.refusal(repos, member, "/Users/sam/Documents/Work", HOME) is None
    assert local_exec.refusal(repos, member, "/Users/sam/Documents/Work/q3", HOME) is None
    assert local_exec.refusal(repos, member, "d:/shared/team", "C:\\Users\\sam") is None
    for root, home in [
        ("/Users/sam/Documents", HOME),
        ("/Users/sam/Documents/WorkPrivate", HOME),
        ("/Users/sam/Documents/Work/../Private", HOME),
        ("", HOME),
        ("~/Documents/Work", HOME),
        ("/Users/sam/Documents/Work", ""),
    ]:
        assert local_exec.refusal(repos, member, root, home), (root, home)


def test_folder_entries_must_be_absolute() -> None:
    with pytest.raises(OctopError):
        policies.check_entries("org", [Entry(EXEC_LOCAL_DIRS.key, ["Documents"], False)])
    with pytest.raises(OctopError):
        policies.check_entries("org", [Entry(EXEC_LOCAL_DIRS.key, ["/a/../b"], False)])
    [entry] = policies.check_entries(
        "org", [Entry(EXEC_LOCAL_DIRS.key, ["~/Work/", "c:\\x"], False)]
    )
    assert entry.value == ["~/Work", "C:/x"]


def test_narrower_scopes_only_narrow_folders(repos, member) -> None:
    _org(repos, Entry(EXEC_LOCAL_DIRS.key, ["~/Work"], False))
    policies.save_scope(
        repos,
        "user",
        str(member),
        [Entry(EXEC_LOCAL_DIRS.key, ["~/Work/a", "~/Other"], False)],
        by=1,
        actor="ops",
    )
    assert policies.enforced(repos, member, EXEC_LOCAL_DIRS) == ["~/Work/a"]


def test_admins_and_other_editions_are_not_limited(repos, member, monkeypatch) -> None:
    _org(repos, Entry(EXEC_LOCAL_CEILING.key, "never", False))
    admin = repos.user_repo.create(username="root", role="admin")
    assert local_exec.refusal(repos, admin, "/", HOME) is None
    monkeypatch.delenv("OCTOP_BOT_ENTERPRISE")
    assert local_exec.refusal(repos, member, "/", HOME) is None


def test_an_unreadable_policy_refuses(repos, member, monkeypatch) -> None:
    monkeypatch.setattr(repos.org_policy_repo, "for_key", Mock(side_effect=RuntimeError("down")))
    assert local_exec.refusal(repos, member, "/Users/sam", HOME)


async def test_the_hub_refuses_before_the_desktop_sees_the_call() -> None:
    refusals: list[tuple[int, str, str]] = []

    def guard(owner: int, root: str, home: str) -> str | None:
        refusals.append((owner, root, home))
        return "Company policy does not allow it."

    hub = DeviceHub(guard=guard)
    session = hub.connect(7, "a" * 32, "Office", root="/Users/sam/Work", home=HOME)
    result = await hub.request(
        7, "a" * 32, "Editor", LocalRequest(action="list", reason="List the folder")
    )
    assert result.message == "Company policy does not allow it."
    assert session.outgoing.empty() and session.pending is None
    assert refusals == [(7, "/Users/sam/Work", HOME)]


async def test_a_guard_that_fails_refuses() -> None:
    hub = DeviceHub(guard=Mock(side_effect=RuntimeError("db down")))
    session = hub.connect(7, "a" * 32, "Office")
    result = await hub.request(7, "a" * 32, "Editor", LocalRequest(action="list", reason="List"))
    assert "could not be checked" in result.message and session.outgoing.empty()


def test_local_tools_leave_the_turn_when_policy_forbids_them(monkeypatch: Any) -> None:
    from octop.infra.cloud.devices import tools

    allowed = {"value": True}
    row = SimpleNamespace(user_id=7, agent_id="editor", channel_type="dashboard")
    middleware = tools.LocalDesktopTools(
        DeviceHub(),
        7,
        "Editor",
        "editor",
        Mock(get=lambda _: row),
        lambda: None,
        Mock(),
        local_allowed=lambda: allowed["value"],
    )
    monkeypatch.setattr(tools, "placement_for_turn", lambda _state, _owner: "local")
    assert middleware._mode({}, "chat") == "local"
    allowed["value"] = False
    assert middleware._mode({}, "chat") == "cloud"
    assert middleware._blocked(
        SimpleNamespace(state={}, tool_call={"name": "local_computer", "id": "1"}), "chat"
    )

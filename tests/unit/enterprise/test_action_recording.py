"""Bot action recording: what a turn's tool calls become, and what never leaves the turn."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from octop.infra.db.services import RepoBundle
from octop.infra.enterprise import action_recording
from octop.infra.enterprise.action_recording import ActionTracker, mask, target_of
from octop.infra.utils.audit_categories import BOT_ACTION


def test_target_is_one_short_thing_never_the_arguments() -> None:
    assert target_of({"file_path": "notes/plan.md", "content": "secret text"}) == "notes/plan.md"
    assert target_of('{"url": "https://api.example.com/v1/x?token=abc"}') == "api.example.com"
    assert target_of({"command": "FOO=1 sudo /usr/bin/curl -H 'x' https://a"}) == "curl"
    assert target_of({"command": ["git", "push"]}) == "git"
    assert target_of({"query": "salaries 2026"}) is None
    assert target_of("not json") is None
    assert target_of({"path": "/tmp/" + "a" * 300}).endswith("…")


def test_secrets_are_masked() -> None:
    assert "sk-" not in mask("key sk-abcdefghijklmnop end")
    assert mask("dir/token=abc123/x") == "dir/***/x"
    assert "ghp_" not in target_of({"path": "/ghp_abcdefghijklmnopqrstu/x"})
    assert mask("/srv/a/" + "Ab3x9" * 8) == "/srv/a/***"
    long_name = "src/octop/infra/enterprise/action_recording_for_bots.py"
    assert mask(long_name) == long_name


def test_tracker_joins_streamed_calls_and_results() -> None:
    tracker = ActionTracker()
    tracker.observe(
        {
            "type": "tool_call_chunk",
            "id": "c1",
            "name": "read_file",
            "index": 0,
            "args": '{"file_pa',
        }
    )
    tracker.observe(
        {"type": "tool_call_chunk", "id": "", "name": "", "index": 0, "args": 'th": "a.md"}'}
    )
    tracker.observe(
        {
            "type": "tool_call_chunk",
            "id": "c2",
            "name": "shell",
            "index": 1,
            "args": {"command": "ls -la"},
        }
    )
    tracker.observe({"type": "token", "content": "hello"})
    tracker.observe(
        {
            "type": "tool_result",
            "messages": [
                SimpleNamespace(tool_call_id="c1", name="read_file", status="success"),
                {"tool_call_id": "c2", "name": "shell", "status": "error"},
            ],
        }
    )
    # The whole thread handed back again (media offload, patched calls): history from earlier
    # turns and this turn's calls a second time are not new actions.
    tracker.observe(
        {
            "type": "tool_result",
            "messages": [
                {"tool_call_id": "zz", "name": "x"},
                {"tool_call_id": "c1", "name": "read_file"},
                {"tool_call_id": "c2", "name": "shell"},
            ],
        }
    )
    got = [(a.tool, a.target, a.status) for a in tracker.actions]
    assert got == [("read_file", "a.md", "ok"), ("shell", "ls", "error")]
    assert tracker.actions[0].duration_ms is not None


def test_a_bad_url_or_chunk_never_breaks_the_turn() -> None:
    assert target_of({"url": "https://[invalid"}) is None
    tracker = ActionTracker()
    tracker.observe(
        {
            "type": "tool_call_chunk",
            "id": "c1",
            "name": "fetch",
            "index": 0,
            "args": {"url": "https://[invalid"},
        }
    )
    tracker.observe({"type": "tool_result", "messages": [{"tool_call_id": "c1"}]})
    tracker.observe({"type": "tool_call_chunk", "id": "c2", "index": 1, "args": 7})
    tracker.observe({"type": "tool_result", "messages": "not a list"})
    assert [(a.tool, a.target) for a in tracker.actions] == [("fetch", None)]


def test_record_writes_bot_action_rows(repos: RepoBundle, monkeypatch, tmp_path) -> None:
    services = repos
    uid = repos.user_repo.create(username="amy", password_hash="x", role="user")
    repos.agent_repo.create(agent_id="b1", user_id=uid, name="Helper")
    tracker = ActionTracker()
    tracker.observe(
        {
            "type": "tool_call_chunk",
            "id": "c1",
            "name": "read_file",
            "index": 0,
            "args": {"path": "a.md", "content": "private"},
        }
    )
    tracker.observe({"type": "tool_result", "messages": [{"tool_call_id": "c1"}]})
    action_recording.record(
        services, user_id=uid, agent_id="b1", thread_id="t1", actions=tracker.actions
    )
    rows = repos.audit_repo.query(categories=[BOT_ACTION], limit=5)
    assert len(rows) == 1 and rows[0].actor == "amy" and rows[0].action == "bot.tool"
    payload = json.loads(rows[0].payload or "{}")
    assert payload["bot_name"] == "Helper" and payload["target"] == "a.md"
    assert "private" not in (rows[0].payload or "")


@pytest.mark.parametrize(
    ("enterprise", "value", "expected"), [("1", "1", True), ("1", None, False), ("", "1", False)]
)
def test_off_unless_an_enterprise_turned_it_on(repos, monkeypatch, enterprise, value, expected):
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", enterprise)
    services = repos
    if value is not None:
        repos.settings_repo.set(action_recording.SETTING_KEY, value)
    assert action_recording.action_recording_enabled(services) is expected

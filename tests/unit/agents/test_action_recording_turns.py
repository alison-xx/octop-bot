"""A turn's tool calls reach the audit log only when the company turned recording on."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from octop.config import OctopConfig
from octop.infra.agents.manager import AgentManager
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import build_shared_services
from octop.infra.enterprise.action_recording import SETTING_KEY
from octop.infra.utils.audit_categories import BOT_ACTION
from octop.infra.utils.paths import PathLayout

CHUNKS: list[dict[str, Any]] = [
    {
        "type": "tool_call_chunk",
        "id": "c1",
        "name": "write_file",
        "index": 0,
        "args": '{"file_path": "report.md", "content": "q3 numbers"}',
    },
    {"type": "tool_result", "messages": [{"tool_call_id": "c1", "name": "write_file"}]},
    {"type": "token", "content": "done"},
]


@pytest.fixture
def manager(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AgentManager:
    from octop_harness.plugins.registry import PluginRegistry

    monkeypatch.setattr(PluginRegistry, "_instance", None)
    paths = PathLayout(tmp_path / ".octop")
    paths.ensure_root()
    db = SqlitePool(paths.db)
    run_migrations(db)
    services = build_shared_services(db=db, paths=paths, config=OctopConfig())
    manager = AgentManager(repos=services.repos, paths=services.paths)
    harness = MagicMock()

    async def fake_stream(*_args: Any, **_kwargs: Any) -> AsyncIterator[dict[str, Any]]:
        for chunk in CHUNKS:
            yield chunk

    harness.stream = fake_stream
    harness.resume_hitl = fake_stream
    manager._harness_manager = harness
    uid = services.repos.user_repo.create(username="amy", password_hash="x", role="user")
    services.repos.agent_repo.create(agent_id="AGT", user_id=uid, name="Helper")
    return manager


def _bot_actions(manager: AgentManager) -> list[Any]:
    return manager._repos.audit_repo.query(categories=[BOT_ACTION], limit=10)


@pytest.mark.asyncio
async def test_off_by_default(manager: AgentManager, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    chunks = [c async for c in manager.stream("AGT", {"thread_id": "t1", "user": 1})]
    assert chunks == CHUNKS
    assert _bot_actions(manager) == []


@pytest.mark.asyncio
async def test_records_tool_metadata_only(
    manager: AgentManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    manager._repos.settings_repo.set(SETTING_KEY, "1")
    uid = manager._repos.user_repo.get_by_username("amy").id
    chunks = [c async for c in manager.stream("AGT", {"thread_id": "t1", "user": uid})]
    assert chunks == CHUNKS
    [row] = _bot_actions(manager)
    assert row.actor == "amy" and row.target == "write_file"
    payload = json.loads(row.payload or "{}")
    assert payload["target"] == "report.md" and payload["bot_name"] == "Helper"
    assert "q3 numbers" not in (row.payload or "") and "done" not in (row.payload or "")

    # A turn resumed after an approval is recorded too.
    [c async for c in manager.resume_hitl("AGT", "t1", [{"type": "approve"}])]
    assert len(_bot_actions(manager)) == 2


@pytest.mark.asyncio
async def test_not_on_a_personal_instance(
    manager: AgentManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OCTOP_BOT_ENTERPRISE", raising=False)
    manager._repos.settings_repo.set(SETTING_KEY, "1")
    [c async for c in manager.stream("AGT", {"thread_id": "t1", "user": 1})]
    assert _bot_actions(manager) == []

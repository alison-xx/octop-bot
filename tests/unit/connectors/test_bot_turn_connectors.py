"""Octop Bot turns carry every connector a Bot may use; "which Bots" is enforced everywhere."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from octop_gateway.models import ChannelSubject, InboundMessage, TextContent

from octop.config import OctopConfig
from octop.infra.agents.manager import AgentManager
from octop.infra.agents.turn_resources import resolve_turn_mcp
from octop.infra.connectors.builder import inject_missing_gateway_tools, mcp_server_name
from octop.infra.connectors.crypto import encrypt_credentials
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import build_shared_services
from octop.infra.gateway.process.message_keys import is_owner_turn
from octop.infra.utils.paths import PathLayout
from octop.infra.utils.ulid import new_ulid

ALLOWED = "BOTALLOWED"
BLOCKED = "BOTBLOCKED"


@pytest.fixture
def manager(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AgentManager:
    from octop_harness.plugins.registry import PluginRegistry

    monkeypatch.setattr(PluginRegistry, "_instance", None)
    for key in ("OCTOP_DESKTOP_SHELL", "OCTOP_DESKTOP_PRODUCT", "OCTOP_BOT_WEB", "OCTOP_BOT_CLOUD"):
        monkeypatch.delenv(key, raising=False)
    paths = PathLayout(tmp_path / ".octop")
    paths.ensure_root()
    db = SqlitePool(paths.db)
    run_migrations(db)
    services = build_shared_services(db=db, paths=paths, config=OctopConfig())
    mgr = AgentManager(repos=services.repos, paths=services.paths)
    mgr.prepare_chat_mcp = AsyncMock(return_value=[])  # type: ignore[method-assign]
    return mgr


@pytest.fixture
def bot_edition(manager: AgentManager, monkeypatch: pytest.MonkeyPatch) -> None:
    # Depends on ``manager`` so it runs after that fixture clears the edition env.
    monkeypatch.setenv("OCTOP_DESKTOP_SHELL", "1")
    monkeypatch.setenv("OCTOP_DESKTOP_PRODUCT", "bot")


def _owner(manager: AgentManager) -> int:
    with manager._repos.db.transaction() as conn:
        conn.execute(
            "INSERT INTO users(username, password_hash, role, created_at) VALUES (?, ?, ?, 0)",
            ("owner", "h", "user"),
        )
        uid = int(conn.execute("SELECT id FROM users WHERE username = 'owner'").fetchone()["id"])
    for agent_id in (ALLOWED, BLOCKED):
        manager._repos.agent_repo.create(agent_id=agent_id, user_id=uid, name=agent_id)
    return uid


def _connector(
    manager: AgentManager,
    uid: int,
    *,
    off_for: list[str] | None = None,
    default_open: bool = False,
) -> str:
    """An active Tencent News (in-process gateway) connector with a key."""
    iid = new_ulid()
    name = mcp_server_name("tencent-news", iid)
    config: dict[str, Any] = {}
    if off_for:
        config["off_for_agents"] = off_for
    if default_open:
        config["default_open"] = True
    manager._repos.connector_repo.create(
        instance_id=iid,
        user_id=uid,
        kind="tencent-news",
        display_name=f"news-{iid[-4:]}",
        mcp_server_name=name,
        config_json=json.dumps(config) if config else None,
    )
    blob = encrypt_credentials(
        manager._repos.secret_repo, {"api_key": "dummy", "internal_token": "tok"}
    )
    manager._repos.connector_repo.upsert_credentials(instance_id=iid, blob=blob, expires_at=None)
    return name


async def _resolve(
    manager: AgentManager,
    agent_id: str,
    uid: int,
    explicit: list[str] | None,
    *,
    apply_defaults: bool | None = False,
    owner_turn: bool = True,
) -> Any:
    return await resolve_turn_mcp(
        manager,
        agent_id=agent_id,
        user_id=uid,
        explicit=explicit,
        apply_defaults=apply_defaults,
        owner_turn=owner_turn,
    )


@pytest.mark.asyncio
@pytest.mark.usefixtures("bot_edition")
async def test_bot_turn_carries_allowed_connectors_without_a_pick(manager: AgentManager) -> None:
    uid = _owner(manager)
    news = _connector(manager, uid)

    # Dashboard sends an empty pick list; IM sends none.
    for explicit, apply_defaults in (([], False), (None, True)):
        resolved = await _resolve(manager, ALLOWED, uid, explicit, apply_defaults=apply_defaults)
        assert resolved is not None
        assert resolved.harness == [news]
        assert resolved.requested == [news]
        assert resolved.failed == []
        # Chips on the user's message only show what they picked.
        assert resolved.shown == []
    manager.prepare_chat_mcp.assert_awaited_with(  # type: ignore[attr-defined]
        ALLOWED, [news], connector_user_id=uid
    )


@pytest.mark.asyncio
@pytest.mark.usefixtures("bot_edition")
async def test_bot_turn_unions_picks_with_the_bots_connectors(manager: AgentManager) -> None:
    uid = _owner(manager)
    picked = _connector(manager, uid)
    other = _connector(manager, uid)

    resolved = await _resolve(manager, ALLOWED, uid, [picked])
    assert resolved is not None
    assert resolved.harness == [picked, other]
    assert resolved.shown == [picked]


@pytest.mark.asyncio
@pytest.mark.usefixtures("bot_edition")
async def test_bot_connector_that_fails_to_load_does_not_fail_the_turn(
    manager: AgentManager,
) -> None:
    uid = _owner(manager)
    picked = _connector(manager, uid)
    broken = _connector(manager, uid)
    manager.prepare_chat_mcp = AsyncMock(return_value=[broken])  # type: ignore[method-assign]

    resolved = await _resolve(manager, ALLOWED, uid, [])
    assert resolved is not None
    assert resolved.harness == [picked]
    assert resolved.failed == []
    resolved = await _resolve(manager, ALLOWED, uid, [picked])
    assert resolved is not None
    assert resolved.harness == [picked]
    assert resolved.failed == []

    # A connector the user picked still reports its failure.
    manager.prepare_chat_mcp = AsyncMock(return_value=[picked])  # type: ignore[method-assign]
    resolved = await _resolve(manager, ALLOWED, uid, [picked])
    assert resolved is not None
    assert resolved.failed == [picked]


@pytest.mark.asyncio
@pytest.mark.usefixtures("bot_edition")
async def test_bot_turn_only_for_the_bots_owner(manager: AgentManager) -> None:
    uid = _owner(manager)
    _connector(manager, uid)
    with manager._repos.db.transaction() as conn:
        conn.execute(
            "INSERT INTO users(username, password_hash, role, created_at) VALUES (?, ?, ?, 0)",
            ("guest", "h", "user"),
        )
        guest = int(conn.execute("SELECT id FROM users WHERE username = 'guest'").fetchone()["id"])
    assert manager.bot_turn_mcp_servers(ALLOWED, guest) == []


@pytest.mark.asyncio
@pytest.mark.usefixtures("bot_edition")
async def test_turns_the_owner_did_not_write_keep_pick_and_default_open_rules(
    manager: AgentManager,
) -> None:
    """IM senders and group guests resolve to the owner's id but get no implicit connectors."""
    uid = _owner(manager)
    news = _connector(manager, uid)
    opened = _connector(manager, uid, default_open=True)

    resolved = await _resolve(manager, ALLOWED, uid, None, apply_defaults=True, owner_turn=False)
    assert resolved is not None
    assert resolved.harness == [opened]
    assert await _resolve(manager, ALLOWED, uid, [], owner_turn=False) is None
    resolved = await _resolve(manager, ALLOWED, uid, [news], owner_turn=False)
    assert resolved is not None
    assert resolved.harness == [news]


def _inbound(channel_type: str, subject_id: str) -> InboundMessage:
    return InboundMessage(
        channel_type=channel_type,
        channel_id="c1",
        channel_subject=ChannelSubject(subject_id=subject_id),
        content=[TextContent(text="hi")],
        text="hi",
    )


@pytest.mark.parametrize(
    ("channel_type", "subject_id", "expected"),
    [
        ("dashboard", "7", True),
        ("cli", "7", True),
        ("mcp", "7", True),
        ("octop_bot_group", "7", True),
        # Someone else on the dashboard, a group guest, and IM senders (numeric ids included).
        ("dashboard", "8", False),
        ("octop_bot_group", "8", False),
        ("telegram", "7", False),
        ("wecom", "openid-7", False),
    ],
)
def test_is_owner_turn(channel_type: str, subject_id: str, expected: bool) -> None:
    msg = _inbound(channel_type, subject_id)
    assert is_owner_turn(msg, agent_owner_id=7) is expected
    assert is_owner_turn(msg, agent_owner_id=None) is False


@pytest.mark.asyncio
@pytest.mark.parametrize("edition", ["bot", "octop"])
async def test_switched_off_bot_never_gets_the_connector(
    manager: AgentManager, monkeypatch: pytest.MonkeyPatch, edition: str
) -> None:
    if edition == "bot":
        monkeypatch.setenv("OCTOP_DESKTOP_SHELL", "1")
        monkeypatch.setenv("OCTOP_DESKTOP_PRODUCT", "bot")
    uid = _owner(manager)
    news = _connector(manager, uid, off_for=[BLOCKED], default_open=True)

    # Picked in the composer, default-open on IM, or an expert default.
    assert await _resolve(manager, BLOCKED, uid, [news]) is None
    assert await _resolve(manager, BLOCKED, uid, None, apply_defaults=True) is None
    manager._repos.agent_repo.get = MagicMock(  # type: ignore[method-assign]
        return_value=SimpleNamespace(
            agent_id=BLOCKED, user_id=uid, kind="expert", mcp_servers=json.dumps([news])
        )
    )
    assert await _resolve(manager, BLOCKED, uid, None, apply_defaults=True) is None
    manager.prepare_chat_mcp.assert_not_awaited()  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_upstream_edition_keeps_pick_and_default_open_rules(manager: AgentManager) -> None:
    uid = _owner(manager)
    news = _connector(manager, uid)

    assert manager.bot_turn_mcp_servers(ALLOWED, uid) == []
    assert await _resolve(manager, ALLOWED, uid, []) is None
    assert await _resolve(manager, ALLOWED, uid, None, apply_defaults=True) is None
    resolved = await _resolve(manager, ALLOWED, uid, [news])
    assert resolved is not None
    assert resolved.harness == [news]
    assert resolved.shown == [news]


def test_gateway_injection_skips_a_switched_off_bot(
    manager: AgentManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    import octop.infra.connectors.gateway as gateway

    uid = _owner(manager)
    news = _connector(manager, uid, off_for=[BLOCKED])
    built: list[str] = []

    def fake_tools(**kwargs: Any) -> list[str]:
        built.append(kwargs["mcp_server_name"])
        return [f"{kwargs['mcp_server_name']}_search_news"]

    monkeypatch.setattr(gateway, "build_gateway_langchain_tools", fake_tools)
    for agent_id in (BLOCKED, ALLOWED):
        agent = MagicMock()
        agent._mcp_tools = []
        inject_missing_gateway_tools(
            agent,
            svc=manager._connector_svc,
            connector_repo=manager._repos.connector_repo,
            user_id=uid,
            agent_id=agent_id,
            mcp_server_configs={news: {}},
        )
        if agent_id == BLOCKED:
            agent.inject_mcp_tools.assert_not_called()
        else:
            agent.inject_mcp_tools.assert_called_once()
    assert built == [news]


@pytest.mark.asyncio
async def test_attach_and_prepare_skip_a_switched_off_bot(manager: AgentManager) -> None:
    uid = _owner(manager)
    news = _connector(manager, uid, off_for=[BLOCKED])
    agent = MagicMock()
    agent.config.mcp_server_configs = {}
    agent._mcp_tool_name_set = frozenset()

    await manager._attach_gateway_tools(agent, agent_id=BLOCKED, user_id=uid, server_names=[news])
    assert agent.config.mcp_server_configs == {}
    agent.inject_mcp_tools.assert_not_called()

    del manager.prepare_chat_mcp  # the real one
    manager.get_agent = MagicMock(return_value=agent)  # type: ignore[method-assign]
    attach = AsyncMock()
    manager._attach_gateway_tools = attach  # type: ignore[method-assign]
    assert await manager.prepare_chat_mcp(BLOCKED, [news], connector_user_id=uid) == []
    attach.assert_not_awaited()

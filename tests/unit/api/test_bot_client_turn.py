"""The phone apps' turns to the owner's own Bot are Octop Bot client turns."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from octop.api.routers.chat import turn as turn_mod
from octop.api.routers.chat.models import ChatTurnBody


async def _none(*_args: object, **_kwargs: object) -> None:
    return None


async def _thread(**_kwargs: object) -> tuple[str, str]:
    return "thr-1", "sk-1"


def _prepare(monkeypatch: pytest.MonkeyPatch, *, owner: int, turn: ChatTurnBody) -> Any:
    row = SimpleNamespace(user_id=owner, default_model=None, kind="expert")
    monkeypatch.setattr(turn_mod, "require_agent_row", lambda *a, **k: row)
    monkeypatch.setattr(turn_mod, "validate_chat_mcp_servers", _none)
    monkeypatch.setattr(turn_mod, "validate_chat_skills", _none)
    monkeypatch.setattr(turn_mod, "resolve_thread_id", _thread)
    user = SimpleNamespace(id=7, is_admin=False, locale="zh")
    return turn_mod.prepare_dashboard_turn(MagicMock(), agent_id="chief", user=user, turn=turn)


def _inbound(prepared: Any, turn: ChatTurnBody) -> dict[str, Any]:
    inbound = turn_mod.build_dashboard_inbound(
        agent_id="chief", user_id=7, prepared=prepared, turn=turn, ws_connection_id="ws"
    )
    return dict(inbound.metadata)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("owner", "body", "bot_client"),
    [
        (7, {"text": "组建团队", "device_tools": []}, True),  # phone app, own Bot
        (7, {"text": "组建团队", "device_tools": ["device_health"]}, True),
        (7, {"text": "组建团队", "bot_browser": True}, True),  # Bot web client
        (7, {"text": "组建团队"}, False),  # classic Octop chat
        (8, {"text": "组建团队", "device_tools": []}, False),  # someone else's Bot
    ],
)
async def test_bot_client_turns(
    monkeypatch: pytest.MonkeyPatch, owner: int, body: dict[str, Any], bot_client: bool
) -> None:
    turn = ChatTurnBody(**body)
    prepared = await _prepare(monkeypatch, owner=owner, turn=turn)
    assert prepared.bot_client is bot_client
    assert (_inbound(prepared, turn).get("octop_bot_browser") is True) is bot_client

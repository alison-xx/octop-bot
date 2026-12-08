"""HTTP side of calls: voice list, previews, per-Bot voice, and socket refusals."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from octop.api.deps import current_user, get_server
from octop.api.routers import voice_call as route
from octop.infra.errors import OctopError
from octop.infra.voice_call import service
from octop.infra.voice_call.upstream import CallError
from tests.unit.voice_call.test_call_parts import Settings


class Agents:
    def get(self, agent_id: str) -> Any:
        if agent_id == "mine":
            return SimpleNamespace(user_id=7, kind="bot", name="Bot")
        if agent_id == "theirs":
            return SimpleNamespace(user_id=8, kind="bot", name="Other")
        return None


@pytest.fixture
def server() -> Any:
    return SimpleNamespace(
        app_runtime=None, services=SimpleNamespace(settings_repo=Settings(), agent_repo=Agents())
    )


@pytest.fixture
def client(server: Any, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    async def bearer(services: Any, user_id: int) -> str:
        if services.settings_repo.get("signed-out"):
            raise CallError("LYNXCE_ACCOUNT_REQUIRED")
        return "key"

    monkeypatch.setattr(service, "relay_bearer", bearer)
    app = FastAPI()
    app.include_router(route.router, prefix="/api")
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(id=7, is_admin=False)
    app.dependency_overrides[get_server] = lambda: server
    app.state.octop_server = server
    return TestClient(app)


def test_voices_and_preview(client: TestClient) -> None:
    body = client.get("/api/voice-call/voices", headers={"Accept-Language": "zh"}).json()
    assert body["default"] == "longanqian_v3.1"
    assert body["voices"][0]["name"] == "安倩" and len(body["voices"]) == 12
    clip = client.get("/api/voice-call/voices/longanqian_v3.1/preview")
    assert clip.status_code == 200 and clip.headers["content-type"] == "audio/mp4"
    with pytest.raises(OctopError):
        client.get("/api/voice-call/voices/nope/preview")


def test_bot_voice_settings(client: TestClient, server: Any) -> None:
    assert client.get("/api/agents/mine/voice-call").json() == {
        "voice": "longanqian_v3.1",
        "voice_is_default": True,
        "available": True,
        "unavailable_code": None,
        "credits_per_minute": 10.0,
    }
    client.put("/api/voice-call/default", json={"voice": "libai_v3.1"})
    changed = client.put("/api/agents/mine/voice-call", json={"voice": "Andy_v3.1"}).json()
    assert changed["voice"] == "Andy_v3.1" and changed["voice_is_default"] is False
    back = client.put("/api/agents/mine/voice-call", json={"voice": None}).json()
    assert back["voice"] == "libai_v3.1" and back["voice_is_default"] is True

    server.services.settings_repo.set("signed-out", "1")
    off = client.get("/api/agents/mine/voice-call").json()
    assert off["available"] is False and off["unavailable_code"] == "LYNXCE_ACCOUNT_REQUIRED"

    with pytest.raises(OctopError):
        client.put("/api/agents/mine/voice-call", json={"voice": "nope"})
    with pytest.raises(OctopError):
        client.get("/api/agents/theirs/voice-call")


def test_socket_refusals(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_user(*_: Any, **__: Any) -> Any:
        raise OctopError.localized(route.ErrorCode.AUTH_FAILED)

    def user(*_: Any, **__: Any) -> Any:
        return SimpleNamespace(id=7, is_admin=False)

    monkeypatch.setattr(route, "stream_user", no_user)
    with (
        pytest.raises(WebSocketDisconnect) as exc,
        client.websocket_connect("/api/agents/mine/voice-call/ws"),
    ):
        pass
    assert exc.value.code == 4001

    monkeypatch.setattr(route, "stream_user", user)
    with (
        pytest.raises(WebSocketDisconnect) as exc,
        client.websocket_connect("/api/agents/theirs/voice-call/ws"),
    ):
        pass
    assert exc.value.code == 4003

    with (
        pytest.raises(WebSocketDisconnect) as exc,
        client.websocket_connect("/api/agents/mine/voice-call/ws?call_id=gone&resume=x"),
    ):
        pass
    assert exc.value.code == 4404

    async def refused(**_: Any) -> Any:
        raise CallError("INSUFFICIENT_CREDITS")

    monkeypatch.setattr(route, "start_call", refused)
    with client.websocket_connect("/api/agents/mine/voice-call/ws?locale=zh") as ws:
        error = ws.receive_json()
    assert error["code"] == "INSUFFICIENT_CREDITS" and "积分" in error["message"]

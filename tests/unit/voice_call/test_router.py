"""HTTP side of calls: voice list, previews, per-Bot voice, and socket refusals."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from urllib.parse import urlparse

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from octop.api.deps import current_user, get_server
from octop.api.routers import voice_call as route
from octop.infra.errors import OctopError
from octop.infra.voice_call import own_key, service
from octop.infra.voice_call.upstream import CallError, Route
from tests.unit.voice_call.test_call_parts import Secrets, Settings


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
        app_runtime=None,
        services=SimpleNamespace(
            settings_repo=Settings(), secret_repo=Secrets(), agent_repo=Agents()
        ),
    )


@pytest.fixture
def client(server: Any, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    # A local server; "signed-out" means no Lynxce credential.
    async def resolve(services: Any, user_id: int) -> Route:
        key = await own_key.load(services, user_id)
        if key:
            return Route("own_key", key)
        if services.settings_repo.get("signed-out"):
            raise CallError("VOICE_CALL_KEY_REQUIRED")
        return Route("lynxce", "key")

    async def credits(services: Any, user_id: int) -> float | None:
        return 42.0

    async def try_key(api_key: str) -> CallError | None:
        return None if api_key == "sk-good" else CallError("VOICE_CALL_KEY_INVALID")

    monkeypatch.setattr(service, "resolve_route", resolve)
    monkeypatch.setattr(service, "credits_left", credits)
    monkeypatch.setattr(service, "test_key", try_key)
    monkeypatch.setattr(own_key, "bot_cloud_enabled", lambda: False)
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
    avatar = body["voices"][0]["avatar"]
    assert avatar.startswith("/api/voice-call/avatars/longanqian_v3.1.webp?v=")
    image = client.get(avatar)
    assert image.status_code == 200 and image.headers["content-type"] == "image/webp"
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
        "mode": "lynxce",
        "credits_left": 42.0,
        "greeting": True,
    }
    client.put("/api/voice-call/default", json={"voice": "libai_v3.1"})
    changed = client.put("/api/agents/mine/voice-call", json={"voice": "Andy_v3.1"}).json()
    assert changed["voice"] == "Andy_v3.1" and changed["voice_is_default"] is False
    back = client.put("/api/agents/mine/voice-call", json={"voice": None}).json()
    assert back["voice"] == "libai_v3.1" and back["voice_is_default"] is True

    server.services.settings_repo.set("signed-out", "1")
    off = client.get("/api/agents/mine/voice-call").json()
    assert off["available"] is False and off["unavailable_code"] == "VOICE_CALL_KEY_REQUIRED"
    assert off["mode"] == "none" and off["credits_left"] is None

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


def test_avatars_are_public_paths() -> None:
    from octop.api.deps import is_jwt_exempt_path

    assert is_jwt_exempt_path("/api/voice-call/avatars/longanqian_v3.1.webp")
    assert not is_jwt_exempt_path("/api/voice-call/voices")


def test_preferences_and_own_key(client: TestClient, server: Any) -> None:
    server.services.settings_repo.set("signed-out", "1")
    prefs = client.get("/api/voice-call/preferences").json()
    assert prefs["mode"] == "none" and prefs["greeting"] is True
    assert prefs["own_key"] == {"allowed": True, "configured": False, "key_hint": None}
    assert urlparse(prefs["key_help_url"]).hostname == "bailian.console.aliyun.com"

    changed = client.put(
        "/api/voice-call/preferences", json={"greeting": False, "voice": "Emily_v3.1"}
    ).json()
    assert changed["greeting"] is False and changed["voice"] == "Emily_v3.1"
    assert client.get("/api/agents/mine/voice-call").json()["greeting"] is False

    tested = client.post("/api/voice-call/own-key/test", json={"api_key": "sk-bad"}).json()
    assert tested["ok"] is False and tested["code"] == "VOICE_CALL_KEY_INVALID"
    assert tested["message"]
    nothing = client.post("/api/voice-call/own-key/test", json={}).json()
    assert nothing["code"] == "VOICE_CALL_KEY_REQUIRED"

    assert client.put("/api/voice-call/own-key", json={"api_key": "sk bad"}).status_code == 422
    saved = client.put("/api/voice-call/own-key", json={"api_key": " sk-good\n"}).json()
    assert saved["mode"] == "own_key"
    assert saved["own_key"] == {"allowed": True, "configured": True, "key_hint": "****"}
    assert "sk-good" not in str(server.services.settings_repo.data)
    assert client.post("/api/voice-call/own-key/test", json={}).json() == {
        "ok": True,
        "code": None,
        "message": None,
    }
    call = client.get("/api/agents/mine/voice-call").json()
    assert call["available"] is True and call["mode"] == "own_key"
    assert call["credits_per_minute"] is None and call["credits_left"] is None

    removed = client.delete("/api/voice-call/own-key").json()
    assert removed["mode"] == "none" and removed["own_key"]["configured"] is False


def test_cloud_refuses_own_keys(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(own_key, "bot_cloud_enabled", lambda: True)
    assert client.get("/api/voice-call/preferences").json()["own_key"]["allowed"] is False
    with pytest.raises(OctopError):
        client.put("/api/voice-call/own-key", json={"api_key": "sk-good"})


class FakeCall:
    def __init__(self) -> None:
        self.events: list[str] = []

    async def attach(self, client: Any, *, resumed: bool) -> None:
        self.events.append("attach")

    def detach(self, client: Any) -> None:
        self.events.append("detach")

    async def end(self, reason: str) -> None:
        self.events.append(f"end:{reason}")


@pytest.mark.parametrize(("code", "events"), [(1000, ["end:hangup"]), (1006, ["detach"])])
def test_only_a_dropped_socket_keeps_the_call(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, code: int, events: list[str]
) -> None:
    # An App that leaves on purpose (an error on the phone, say) ends the call at once instead of
    # leaving it open, and billed, through the resume window.
    call = FakeCall()

    async def start(**_: Any) -> FakeCall:
        return call

    monkeypatch.setattr(route, "stream_user", lambda *_, **__: SimpleNamespace(id=7))
    monkeypatch.setattr(route, "require_own_bot", lambda *_: None)
    monkeypatch.setattr(route, "start_call", start)
    with client.websocket_connect("/api/agents/mine/voice-call/ws") as ws:
        ws.close(code)
    assert call.events == ["attach", *events]

"""Voices, call prefs, instructions and the transcript write-back."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from octop.infra.voice_call import prefs
from octop.infra.voice_call.history import call_messages, write_call_history
from octop.infra.voice_call.instructions import (
    ChatLine,
    build_instructions,
    call_instructions,
    recent_lines,
)
from octop.infra.voice_call.voices import DEFAULT_VOICE, VOICES, get_voice, preview_path


class Settings:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    def get(self, key: str) -> str | None:
        return self.data.get(key)

    def set(self, key: str, value: str) -> None:
        self.data[key] = value

    def delete(self, key: str) -> None:
        self.data.pop(key, None)


def test_every_voice_has_a_preview_clip() -> None:
    assert get_voice(DEFAULT_VOICE) is not None
    for voice in VOICES:
        path = preview_path(voice.id)
        assert path is not None and path.stat().st_size > 1000
    assert preview_path("../voices") is None
    assert VOICES[0].public("zh")["name"] == "安倩"
    assert VOICES[0].public("en")["name"] == "Anqian"


def test_bot_voice_falls_back_to_the_account_default() -> None:
    settings = Settings()
    assert prefs.bot_voice(settings, 1, "bot") == (DEFAULT_VOICE, True)
    prefs.set_account_voice(settings, 1, "xunanchuan_v3.1")
    assert prefs.bot_voice(settings, 1, "bot") == ("xunanchuan_v3.1", True)
    prefs.set_bot_voice(settings, "bot", "Emily_v3.1")
    assert prefs.bot_voice(settings, 1, "bot") == ("Emily_v3.1", False)
    prefs.set_bot_voice(settings, "bot", None)
    assert prefs.bot_voice(settings, 1, "bot") == ("xunanchuan_v3.1", True)
    settings.set("voice_call:voice:agent:bot", "retired-voice")
    assert prefs.bot_voice(settings, 1, "bot") == ("xunanchuan_v3.1", True)


def _row(role: str, content: Any) -> SimpleNamespace:
    return SimpleNamespace(role=role, message_json=json.dumps({"data": {"content": content}}))


class Messages:
    def __init__(self, rows: list[SimpleNamespace]) -> None:
        self.rows = rows
        self.appended: list[Any] = []

    def page(self, thread_id: str, *, limit: int) -> tuple[list[SimpleNamespace], bool]:
        return self.rows[-limit:], False

    def append_if_ready(self, thread_id: str, messages: Any) -> int:
        self.appended.append((thread_id, list(messages)))
        return len(messages)


def test_recent_lines_keep_only_visible_chat() -> None:
    repo = Messages(
        [
            _row("human", "早上好"),
            _row("tool", "{}"),
            _row("ai", [{"type": "text", "text": "早！"}, {"type": "tool_use", "id": "x"}]),
            _row("ai", ""),
        ]
    )
    assert recent_lines(repo, "t") == [ChatLine("user", "早上好"), ChatLine("assistant", "早！")]
    assert recent_lines(repo, None) == []


def test_instructions_carry_persona_memory_and_recent_chat() -> None:
    text = build_instructions(
        bot_name="小章",
        locale="zh",
        timezone="Asia/Shanghai",
        persona={"SOUL.md": "说话带点幽默", "MEMORY.md": "用户主玩打野"},
        recent=[ChatLine("user", "今晚开黑"), ChatLine("assistant", "好呀")],
        now=datetime(2026, 12, 8, 12, 0, tzinfo=UTC),
    )
    assert "小章" in text and "2026-12-08 20:00" in text
    assert "说话带点幽默" in text and "用户主玩打野" in text
    assert "对方: 今晚开黑" in text and "你: 好呀" in text
    assert "USER.md" not in text


async def test_call_instructions_read_the_workspace() -> None:
    class Workspace:
        async def aread_text(self, name: str) -> str:
            if name == "USER.md":
                raise FileNotFoundError(name)
            return f"<{name}>"

    text = await call_instructions(
        workspace=Workspace(),
        thread_message_repo=Messages([_row("human", "之前的话")]),
        thread_id="t",
        bot_name="Bot",
        locale="en",
        timezone="UTC",
        extra=[ChatLine("user", "on the call")],
    )
    assert "<SOUL.md>" in text and "<MEMORY.md>" in text
    assert "之前的话" in text and "on the call" in text


def test_call_messages_merge_each_speakers_turn() -> None:
    lines = [
        ChatLine("user", "我在玩王者"),
        ChatLine("user", "李白先出什么？"),
        ChatLine("assistant", "打野刀。"),
    ]
    card = {"mode": "lynxce", "voice": "libai_v3.1", "credits": 15.8}
    messages = call_messages("c1", lines, 95, "zh", card)
    assert messages[0].content == "📞 语音通话 · 1:35" and messages[0].id == "call:c1:0"
    assert messages[0].additional_kwargs["octop_voice_call"] == {
        **card,
        "call_id": "c1",
        "seconds": 95,
        "lines": [
            {"role": "user", "text": "我在玩王者\n李白先出什么？"},
            {"role": "bot", "text": "打野刀。"},
        ],
    }
    assert messages[1] == HumanMessage(
        content="我在玩王者\n李白先出什么？",
        id="call:c1:1",
        additional_kwargs={"octop_voice_call_turn": "c1"},
    )
    assert isinstance(messages[2], AIMessage) and messages[2].content == "打野刀。"
    assert messages[2].additional_kwargs == {"octop_voice_call_turn": "c1"}


async def test_write_back_runs_inside_the_session_lock() -> None:
    events: list[str] = []

    class Harness:
        async def aappend_messages(self, thread_id: str, messages: list[Any]) -> list[Any]:
            events.append(f"append:{thread_id}:{len(messages)}")
            return messages

    class Registry:
        def get_thread(self, thread_id: str) -> Any:
            return SimpleNamespace(session_key="dash:1")

        def get_session(self, key: str) -> Any:
            return object()

        def touch_last_active(self, thread_id: str) -> None:
            events.append("touch")

        def set_title_if_null(self, thread_id: str, title: str) -> None:
            events.append(f"title:{title}")

    class Gateway:
        thread_registry = Registry()

        async def run_in_session(self, agent_id: str, key: str, op: Any) -> None:
            events.append(f"lock:{key}")
            await op()

    repo = Messages([])
    await write_call_history(
        gateway=Gateway(),
        agent_registry=SimpleNamespace(get_agent=lambda _id: Harness()),
        thread_message_repo=repo,
        agent_id="bot",
        thread_id="thr",
        call_id="c1",
        lines=[ChatLine("user", "你好"), ChatLine("assistant", "嗨")],
        seconds=12,
        locale="zh",
    )
    assert events == ["lock:dash:1", "append:thr:3", "touch", "title:你好"]
    assert repo.appended and repo.appended[0][0] == "thr"


async def test_a_stopped_bot_still_gets_the_transcript_in_chat() -> None:
    from octop.infra.errors import ErrorCode, OctopError

    class Registry:
        def get_thread(self, thread_id: str) -> Any:
            return SimpleNamespace(session_key=None)

        def touch_last_active(self, thread_id: str) -> None:
            pass

        def set_title_if_null(self, thread_id: str, title: str) -> None:
            pass

    def not_running(_id: str) -> Any:
        raise OctopError(ErrorCode.AGENT_NOT_RUNNING, "stopped")

    repo = Messages([])
    await write_call_history(
        gateway=SimpleNamespace(thread_registry=Registry()),
        agent_registry=SimpleNamespace(get_agent=not_running),
        thread_message_repo=repo,
        agent_id="bot",
        thread_id="thr",
        call_id="c1",
        lines=[ChatLine("user", "你好"), ChatLine("assistant", "嗨")],
        seconds=12,
        locale="zh",
    )
    assert repo.appended and repo.appended[0][0] == "thr"
    assert len(repo.appended[0][1]) == 3


class Secrets:
    def __init__(self) -> None:
        self.data: dict[str, bytes] = {}

    def get_or_create(self, purpose: str, factory: Any) -> bytes:
        return self.data.setdefault(purpose, factory())


async def test_own_key_is_stored_sealed(monkeypatch: pytest.MonkeyPatch) -> None:
    from octop.infra.voice_call import own_key

    monkeypatch.setattr(own_key, "bot_cloud_enabled", lambda: False)
    services = SimpleNamespace(settings_repo=Settings(), secret_repo=Secrets())
    assert await own_key.load(services, 7) is None  # type: ignore[arg-type]
    await own_key.save(services, 7, "sk-abcdef1234567890")  # type: ignore[arg-type]
    stored = services.settings_repo.data["voice_call:own_key:7"]
    assert "sk-abcdef" not in stored
    assert await own_key.load(services, 7) == "sk-abcdef1234567890"  # type: ignore[arg-type]
    assert await own_key.load(services, 8) is None  # type: ignore[arg-type]
    assert own_key.key_hint("sk-abcdef1234567890") == "****7890"
    assert own_key.clean("  sk-1\n") == "sk-1" and own_key.clean("sk 1") is None
    # Cloud always calls through Lynxce: a key left behind is never used there.
    monkeypatch.setattr(own_key, "bot_cloud_enabled", lambda: True)
    assert await own_key.load(services, 7) is None  # type: ignore[arg-type]
    await own_key.remove(services, 7)  # type: ignore[arg-type]
    assert "voice_call:own_key:7" not in services.settings_repo.data


def test_key_errors_map_to_call_codes() -> None:
    from octop.infra.voice_call.upstream import _status_error, event_error

    assert _status_error(401, "own_key").code == "VOICE_CALL_KEY_INVALID"
    assert _status_error(401).code == "LYNXCE_ACCOUNT_REQUIRED"
    assert event_error({"code": "InvalidApiKey"}, "own_key").code == "VOICE_CALL_KEY_INVALID"
    assert event_error({"code": "Arrearage"}, "own_key").code == "VOICE_CALL_KEY_NO_BALANCE"
    assert event_error({"code": "Arrearage"}, "lynxce").code == "VOICE_CALL_UNAVAILABLE"

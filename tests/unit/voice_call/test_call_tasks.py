"""A call's Bot task as a dashboard chat turn: correlation, progress, approval, cancel, release."""

from __future__ import annotations

from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import pytest

from octop.api.common import voice_call_tasks
from octop.api.routers.chat import routes as chat_routes
from octop.api.routers.chat import turn as chat_turn
from octop.api.routers.chat import ws as chat_ws
from octop.infra.gateway.ws.ws_hub import WebSocketHub
from octop.infra.voice_call.tasks import TaskBusy, TaskEvent


class Pending:
    session_key = "bot1:dashboard:1:dm"
    channel_type = "dashboard"


class Store:
    def __init__(self) -> None:
        self.pending: Pending | None = None

    def resolve_pending_for_thread(self, thread_id: str, **_: Any) -> Pending | None:
        return self.pending


def make_server() -> Any:
    hub = WebSocketHub()
    enqueued: list[Any] = []
    cancelled: list[tuple[str, str]] = []
    steer = SimpleNamespace(
        mark_cancelling=lambda tid: None,
        discard=lambda tid, reason: None,
    )
    gateway = SimpleNamespace(
        ws_hub=hub,
        steer=steer,
        channel_manager=SimpleNamespace(enqueue=lambda ch, inbound: enqueued.append(inbound)),
        processor=SimpleNamespace(hitl_coordinator=SimpleNamespace(store=Store())),
    )
    registry = SimpleNamespace(cancel_stream=lambda a, t: cancelled.append((a, t)))
    return SimpleNamespace(
        app_runtime=SimpleNamespace(gateway=gateway, agent_registry=registry),
        enqueued=enqueued,
        cancelled=cancelled,
    )


@pytest.fixture(autouse=True)
def chat_path(monkeypatch: pytest.MonkeyPatch) -> None:
    async def prepare(server: Any, *, agent_id: str, user: Any, turn: Any) -> Any:
        assert turn.device_tools == []
        return SimpleNamespace(thread_id=turn.thread_id)

    def build(**kwargs: Any) -> Any:
        return kwargs

    monkeypatch.setattr(chat_turn, "prepare_dashboard_turn", prepare)
    monkeypatch.setattr(chat_turn, "build_dashboard_inbound", build)
    monkeypatch.setattr(chat_ws, "_thread_hitl_paused", lambda gw, tid, aid: False)


async def start(server: Any) -> tuple[Any, list[TaskEvent]]:
    events: list[TaskEvent] = []

    async def on_event(event: TaskEvent) -> None:
        events.append(event)

    starter = voice_call_tasks.task_starter(
        server, agent_id="bot1", user=SimpleNamespace(id=1), locale="zh"
    )
    task = await starter("thr1")("查明天上海天气", on_event)
    return task, events


async def push(server: Any, *frames: dict[str, Any]) -> None:
    for frame in frames:
        await server.app_runtime.gateway.ws_hub.push_to_thread("thr1", frame)


async def test_follows_only_its_own_turn_to_the_answer() -> None:
    server = make_server()
    task, events = await start(server)
    inbound = server.enqueued[0]
    assert inbound["ws_connection_id"] == f"voice-task-{task.task_id}"
    message_id = inbound["turn"].messages[0]["id"]
    await push(
        server,
        # Someone else's turn first: ignored.
        {"type": "turn.started", "turn_id": "other"},
        {"type": "user", "message_id": "web-1"},
        {"type": "token", "content": "不是我的", "turn_id": "other"},
        {"type": "turn.started", "turn_id": "mine"},
        {"type": "user", "message_id": message_id},
        {"type": "tool_call_chunk", "name": "web_search", "turn_id": "mine"},
        {"type": "tool_call_chunk", "name": "", "args": "{", "turn_id": "mine"},
        {"type": "token", "content": "我查一下。", "turn_id": "mine"},
        {"type": "tool_result", "turn_id": "mine"},
        {"type": "token", "content": "明天多云，", "turn_id": "mine"},
        {"type": "token", "content": "12 到 18 度。", "turn_id": "mine"},
        {"type": "done", "turn_id": "mine"},
    )
    assert [e.kind for e in events] == ["step", "done"]
    assert events[0].text  # the tool's localized display name
    assert events[1].text == "明天多云，12 到 18 度。"
    # Finished: the call stops following, so the hub has no subscriber left (push may fire).
    assert not server.app_runtime.gateway.ws_hub.has_subscribers("thr1")


async def test_busy_thread_is_refused() -> None:
    server = make_server()
    server.app_runtime.gateway.ws_hub.mark_turn_active("thr1")
    with pytest.raises(TaskBusy):
        await start(server)
    assert server.enqueued == []


async def test_errors_and_cancel_end_the_task_once() -> None:
    server = make_server()
    task, events = await start(server)
    message_id = server.enqueued[0]["turn"].messages[0]["id"]
    await push(
        server,
        {"type": "turn.started", "turn_id": "mine"},
        {"type": "user", "message_id": message_id},
        {"type": "error", "message": "模型超时", "turn_id": "mine"},
        {"type": "done", "turn_id": "mine"},
    )
    assert [(e.kind, e.text) for e in events] == [("failed", "模型超时")]
    await task.cancel()
    assert server.cancelled == [("bot1", "thr1")]
    assert len(events) == 1


async def test_approval_resumes_and_finishes(monkeypatch: pytest.MonkeyPatch) -> None:
    server = make_server()
    task, events = await start(server)
    message_id = server.enqueued[0]["turn"].messages[0]["id"]
    assert await task.decide(True) is False  # nothing waits yet
    request = {"action_requests": [{"name": "send_email", "description": "给张三发邮件"}]}
    await push(
        server,
        {"type": "turn.started", "turn_id": "mine"},
        {"type": "user", "message_id": message_id},
        {"type": "hitl_required", "request": request, "turn_id": "mine"},
        {"type": "done", "turn_id": "mine"},
    )
    assert [(e.kind, e.text) for e in events] == [("confirm", "给张三发邮件")]

    seen: dict[str, Any] = {}

    async def resume(**kwargs: Any) -> AsyncIterator[dict[str, Any]]:
        seen.update(kwargs)
        yield {"type": "token", "content": "已发送。"}
        yield {"type": "done"}

    monkeypatch.setattr(chat_routes, "iter_dashboard_hitl_resume_chunks", resume)
    store = server.app_runtime.gateway.processor.hitl_coordinator.store
    store.pending = Pending()
    assert await task.decide(True) is True
    for job in list(voice_call_tasks._BACKGROUND):
        await job
    assert seen["decisions"] == [{"type": "approve"}]
    assert events[-1] == TaskEvent("done", "已发送。")


async def test_release_on_hang_up_keeps_the_turn_running() -> None:
    server = make_server()
    task, events = await start(server)
    task.release()
    assert not server.app_runtime.gateway.ws_hub.has_subscribers("thr1")
    await push(server, {"type": "turn.started", "turn_id": "mine"})
    assert events == []
    assert server.cancelled == []

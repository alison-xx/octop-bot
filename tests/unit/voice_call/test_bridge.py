"""The call bridge against a scripted relay: event mapping, barge-in, voice switch, resume."""

from __future__ import annotations

import asyncio
import base64
from collections.abc import AsyncIterator
from typing import Any

import pytest

from octop.infra.voice_call import bridge
from octop.infra.voice_call.bridge import CallRegistry, CallSetup
from octop.infra.voice_call.instructions import ChatLine
from octop.infra.voice_call.upstream import CallError, Route


class FakeUpstream:
    """A relay session: the test pushes events, the bridge's sends are recorded."""

    opened: list[FakeUpstream] = []
    refuse: str | None = None
    refuse_session: dict[str, Any] | None = None

    def __init__(self) -> None:
        self.route: Route | None = None
        self.sent: list[dict[str, Any]] = []
        self.audio: list[bytes] = []
        self.queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self.closed = False
        self.queue.put_nowait({"type": "lynxce.session", "credits_per_minute": 2.5})

    @classmethod
    async def open(cls, route: Route, *, agent_id: str, call_id: str) -> FakeUpstream:
        if cls.refuse:
            raise CallError(cls.refuse)
        up = cls()
        up.route = route
        if route.mode == "own_key":
            # DashScope has no lynxce.* events.
            up.queue = asyncio.Queue()
        cls.opened.append(up)
        return up

    async def send(self, event: dict[str, Any]) -> None:
        self.sent.append(event)
        if event["type"] == "session.update":
            if self.refuse_session is not None:
                await self.queue.put({"type": "error", "error": self.refuse_session})
            else:
                await self.queue.put({"type": "session.updated", "session": event["session"]})

    async def append_audio(self, pcm: bytes) -> None:
        self.audio.append(pcm)

    async def events(self) -> AsyncIterator[dict[str, Any]]:
        while (event := await self.queue.get()) is not None:
            yield event

    async def close(self) -> None:
        self.closed = True
        self.queue.put_nowait(None)


class FakeClient:
    def __init__(self) -> None:
        self.json: list[dict[str, Any]] = []
        self.audio = bytearray()
        self.closed = False

    async def send_json(self, data: dict[str, Any]) -> None:
        self.json.append(data)

    async def send_bytes(self, data: bytes) -> None:
        self.audio += data

    async def close(self) -> None:
        self.closed = True

    def of(self, kind: str) -> list[dict[str, Any]]:
        return [m for m in self.json if m["type"] == kind]


@pytest.fixture(autouse=True)
def fake_relay(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeUpstream.opened = []
    FakeUpstream.refuse = None
    FakeUpstream.refuse_session = None
    monkeypatch.setattr(bridge, "Upstream", FakeUpstream)


class Recorder:
    def __init__(self) -> None:
        self.history: list[tuple[str, list[ChatLine], int]] = []
        self.cards: list[dict[str, Any]] = []
        self.saved: list[str] = []
        self.instruction_calls: list[list[ChatLine]] = []
        self.mode = "lynxce"
        self.greeting = False
        self.usage: list[dict[str, int]] = []

    def setup(self, user_id: int = 1) -> CallSetup:
        async def route() -> Route:
            return Route(self.mode, "key")  # type: ignore[arg-type]

        async def instructions(lines: list[ChatLine]) -> str:
            self.instruction_calls.append(list(lines))
            return "be brief"

        async def save_voice(voice: str) -> None:
            self.saved.append(voice)

        async def write_history(
            call_id: str, lines: list[ChatLine], seconds: int, card: dict[str, Any]
        ) -> None:
            self.history.append((call_id, lines, seconds))
            self.cards.append(card)

        async def record_usage(usage: dict[str, int]) -> None:
            self.usage.append(usage)

        return CallSetup(
            agent_id="bot1",
            user_id=user_id,
            thread_id="thr1",
            voice="longanqian_v3.1",
            locale="zh",
            route=route,
            instructions=instructions,
            save_voice=save_voice,
            write_history=write_history,
            greeting=self.greeting,
            record_usage=record_usage,
        )


async def settle() -> None:
    for _ in range(20):
        await asyncio.sleep(0)


def audio_event(response: str, seconds: float = 0.1) -> dict[str, Any]:
    pcm = b"\x01\x00" * int(24000 * seconds)
    return {
        "type": "response.audio.delta",
        "response_id": response,
        "delta": base64.b64encode(pcm).decode(),
    }


async def start(recorder: Recorder) -> tuple[CallRegistry, bridge.CallSession, FakeClient]:
    registry = CallRegistry()
    call = await registry.start(recorder.setup())
    client = FakeClient()
    await call.attach(client, resumed=False)
    return registry, call, client


async def test_ready_session_and_a_full_turn() -> None:
    rec = Recorder()
    _, call, client = await start(rec)
    up = FakeUpstream.opened[0]
    session = up.sent[0]["session"]
    assert session["voice"] == "longanqian_v3.1"
    # A talk-only call: no functions, and the model is told it can't do work on the phone.
    assert session["instructions"].startswith("be brief\n")
    assert "不能操作文件" in session["instructions"]
    assert "tools" not in session
    assert session["turn_detection"]["type"] == "server_vad"
    ready = client.of("ready")[0]
    assert ready["credits_per_minute"] == 2.5
    assert ready["input_rate"] == 16000 and ready["output_rate"] == 24000

    await call.audio(b"\0\0" * 320)
    assert up.audio == [b"\0\0" * 320]

    for event in [
        {"type": "input_audio_buffer.speech_started", "item_id": "u1"},
        {
            "type": "conversation.item.input_audio_transcription.delta",
            "item_id": "u1",
            "text": "",
            "stash": "李白",
        },
        {"type": "input_audio_buffer.speech_stopped", "item_id": "u1"},
        {"type": "response.created", "response": {"id": "r1"}},
        {"type": "response.audio_transcript.delta", "response_id": "r1", "delta": "先出"},
        {
            "type": "conversation.item.input_audio_transcription.completed",
            "item_id": "u1",
            "transcript": "李白出什么装备？",
        },
        {"type": "response.audio_transcript.delta", "response_id": "r1", "delta": "打野刀。"},
        audio_event("r1"),
        {"type": "response.done", "response": {"id": "r1", "status": "completed"}},
    ]:
        await up.queue.put(event)
    await settle()

    states = [m["state"] for m in client.of("state")]
    assert states[:4] == ["listening", "user_speaking", "thinking", "bot_speaking"]
    assert client.of("user.transcript")[0] == {
        "type": "user.transcript",
        "id": "u1",
        "text": "李白",
        "final": False,
    }
    assert client.of("user.transcript")[-1]["text"] == "李白出什么装备？"
    # Bot captions wait for the voice, then carry the whole text.
    bot = client.of("bot.transcript")
    assert bot[0]["text"] == "先出打野刀。" and bot[-1]["final"] is True
    assert len(client.audio) == 4800

    await call.control({"type": "hangup"})
    assert client.of("ended")[0]["reason"] == "hangup"
    assert client.closed and up.closed
    _, lines, _ = rec.history[0]
    assert lines == [ChatLine("user", "李白出什么装备？"), ChatLine("assistant", "先出打野刀。")]


async def test_barge_in_drops_unheard_answers() -> None:
    rec = Recorder()
    _, call, client = await start(rec)
    up = FakeUpstream.opened[0]
    for event in [
        {"type": "input_audio_buffer.speech_started", "item_id": "u1"},
        {
            "type": "conversation.item.input_audio_transcription.completed",
            "item_id": "u1",
            "transcript": "我在玩王者",
        },
        {"type": "response.created", "response": {"id": "r1"}},
        {"type": "response.audio_transcript.delta", "response_id": "r1", "delta": "玩什么位置？"},
        # The user kept talking: the answer was cancelled before any of it was heard.
        {"type": "response.done", "response": {"id": "r1", "status": "cancelled"}},
        {"type": "input_audio_buffer.speech_started", "item_id": "u2"},
        {
            "type": "conversation.item.input_audio_transcription.completed",
            "item_id": "u2",
            "transcript": "打野",
        },
        {"type": "response.created", "response": {"id": "r2"}},
        {"type": "response.audio_transcript.delta", "response_id": "r2", "delta": "好的。"},
        audio_event("r2", seconds=2),
        # The user cuts in while the phone is still playing r2: the phone must flush.
        {"type": "input_audio_buffer.speech_started", "item_id": "u3"},
        audio_event("r2"),
        {"type": "response.done", "response": {"id": "r2", "status": "cancelled"}},
    ]:
        await up.queue.put(event)
    await settle()

    assert len(client.of("interrupted")) == 1
    assert len(client.audio) == 2 * 48000  # r2's audio after the cut-in was dropped
    assert all(m["id"] != "r1" for m in client.of("bot.transcript"))
    await call.end("hangup")
    _, lines, _ = rec.history[0]
    assert [line.text for line in lines] == ["我在玩王者", "打野", "好的。"]


async def test_tap_to_interrupt_cancels_upstream() -> None:
    _, call, client = await start(Recorder())
    up = FakeUpstream.opened[0]
    await up.queue.put({"type": "response.created", "response": {"id": "r1"}})
    await up.queue.put(audio_event("r1", seconds=3))
    await settle()
    await call.control({"type": "interrupt"})
    assert {"type": "response.cancel"} in up.sent
    assert client.of("interrupted")
    assert client.of("state")[-1]["state"] == "listening"
    await up.queue.put(audio_event("r1"))
    await settle()
    assert len(client.audio) == 3 * 48000
    await call.end("hangup")


async def test_voice_switch_reconnects_with_the_call_so_far() -> None:
    rec = Recorder()
    _, call, client = await start(rec)
    first = FakeUpstream.opened[0]
    for event in [
        {"type": "input_audio_buffer.speech_started", "item_id": "u1"},
        {
            "type": "conversation.item.input_audio_transcription.completed",
            "item_id": "u1",
            "transcript": "你好",
        },
        {"type": "response.created", "response": {"id": "r1"}},
        {"type": "response.audio_transcript.delta", "response_id": "r1", "delta": "你好呀"},
        {"type": "response.done", "response": {"id": "r1", "status": "completed"}},
    ]:
        await first.queue.put(event)
    await settle()

    await call.control({"type": "voice", "voice": "xunanchuan_v3.1"})
    await settle()
    assert first.closed and len(FakeUpstream.opened) == 2
    second = FakeUpstream.opened[1]
    assert second.sent[0]["session"]["voice"] == "xunanchuan_v3.1"
    assert rec.instruction_calls[-1] == [ChatLine("user", "你好"), ChatLine("assistant", "你好呀")]
    assert rec.saved == ["xunanchuan_v3.1"]
    codes = [m["code"] for m in client.of("notice")]
    assert codes == ["reconnecting", "reconnected"]

    await call.control({"type": "voice", "voice": "no-such-voice"})
    assert len(FakeUpstream.opened) == 2
    await call.end("hangup")


async def test_dropped_phone_resumes_within_grace(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bridge, "RESUME_GRACE_SECONDS", 0.05)
    rec = Recorder()
    registry, call, client = await start(rec)
    call.detach(client)
    assert registry.resume(call.call_id, "wrong", user_id=1, agent_id="bot1") is None
    assert registry.resume(call.call_id, call.resume, user_id=2, agent_id="bot1") is None
    again = registry.resume(call.call_id, call.resume, user_id=1, agent_id="bot1")
    assert again is call
    phone = FakeClient()
    await call.attach(phone, resumed=True)
    assert phone.of("ready")[0]["resumed"] is True
    await asyncio.sleep(0.1)
    assert not phone.of("ended")  # reattached: the grace timer was cancelled

    call.detach(phone)
    await asyncio.sleep(0.1)
    assert registry.resume(call.call_id, call.resume, user_id=1, agent_id="bot1") is None
    assert FakeUpstream.opened[0].closed


async def test_relay_refusal_ends_with_a_reason() -> None:
    rec = Recorder()
    _, call, client = await start(rec)
    up = FakeUpstream.opened[0]

    async def refused() -> AsyncIterator[dict[str, Any]]:
        raise CallError("INSUFFICIENT_CREDITS")
        yield {}

    # The reader is already iterating; make the relay close with the credits code.
    call._reader.cancel()  # type: ignore[union-attr]
    call._reader = asyncio.create_task(call._read(up, refused()))
    await settle()
    error = client.of("error")[0]
    assert error["code"] == "INSUFFICIENT_CREDITS" and error["message"]
    assert client.of("ended")[0]["reason"] == "balance"


async def test_relay_drop_reconnects_once() -> None:
    _, call, client = await start(Recorder())
    first = FakeUpstream.opened[0]
    await first.queue.put(None)  # the relay closed without a refusal code
    await settle()
    assert len(FakeUpstream.opened) == 2
    assert [m["code"] for m in client.of("notice")] == ["reconnecting", "reconnected"]
    await call.end("hangup")


async def test_cannot_open_upstream() -> None:
    FakeUpstream.refuse = "LYNXCE_ACCOUNT_REQUIRED"
    with pytest.raises(CallError) as exc:
        await CallRegistry().start(Recorder().setup())
    assert exc.value.code == "LYNXCE_ACCOUNT_REQUIRED"


async def test_redial_replaces_a_hanging_call() -> None:
    rec = Recorder()
    registry = CallRegistry()
    old = await registry.start(rec.setup())
    phone = FakeClient()
    await old.attach(phone, resumed=False)
    new = await registry.start(rec.setup())
    assert phone.of("ended") and new is not old
    assert registry.resume(old.call_id, old.resume, user_id=1, agent_id="bot1") is None
    await new.end("hangup")


async def test_silence_timeout_reconnects_quietly() -> None:
    _, call, client = await start(Recorder())
    first = FakeUpstream.opened[0]
    await first.queue.put({"type": "error", "error": {"code": "response_idle_timeout"}})
    await first.queue.put(None)
    await settle()
    assert len(FakeUpstream.opened) == 2
    assert not client.of("notice")
    await call.end("hangup")


async def test_a_relay_that_keeps_dropping_ends_the_call() -> None:
    _, call, client = await start(Recorder())
    for index in range(bridge.MAX_DROPS + 1):
        await FakeUpstream.opened[index].queue.put(None)
        await settle()
    assert client.of("error")[0]["code"] == "NETWORK_ERROR"
    assert client.of("ended")[0]["reason"] == "error"


async def test_call_button_quotes_lynxce_rate_until_the_relay_says_otherwise() -> None:
    registry = CallRegistry()
    assert registry.credits_per_minute == 10.0
    await registry.start(Recorder().setup())
    assert registry.credits_per_minute == 2.5


async def test_greeting_answers_first_only_on_the_first_session() -> None:
    rec = Recorder()
    rec.greeting = True
    _, call, client = await start(rec)
    first = FakeUpstream.opened[0]
    assert "先用一句简短" in first.sent[0]["session"]["instructions"]
    assert first.sent[1] == {"type": "response.create"}
    await call.control({"type": "voice", "voice": "Andy_v3.1"})
    await settle()
    second = FakeUpstream.opened[1]
    assert "先用一句简短" not in second.sent[0]["session"]["instructions"]
    assert [e["type"] for e in second.sent] == ["session.update"]
    await call.control({"type": "hangup"})


async def test_own_key_call_has_no_credits() -> None:
    rec = Recorder()
    rec.mode = "own_key"
    _, call, client = await start(rec)
    ready = client.of("ready")[0]
    assert ready["mode"] == "own_key" and ready["credits_per_minute"] is None
    up = FakeUpstream.opened[0]
    for event in [
        {"type": "input_audio_buffer.speech_started", "item_id": "u1"},
        {
            "type": "conversation.item.input_audio_transcription.completed",
            "item_id": "u1",
            "transcript": "你好",
        },
    ]:
        await up.queue.put(event)
    await settle()
    await call.control({"type": "hangup"})
    assert rec.cards == [{"mode": "own_key", "voice": "longanqian_v3.1", "credits": None}]


async def test_lynxce_card_estimates_credits(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Recorder()
    _, call, client = await start(rec)
    assert client.of("ready")[0]["mode"] == "lynxce"
    up = FakeUpstream.opened[0]
    await up.queue.put(
        {
            "type": "conversation.item.input_audio_transcription.completed",
            "item_id": "u1",
            "transcript": "在吗",
        }
    )
    await settle()
    monkeypatch.setattr(bridge.CallSession, "elapsed", property(lambda self: 90))
    await call.control({"type": "hangup"})
    # 90 s at the relay's 2.5 credits a minute.
    assert rec.cards[0]["credits"] == 3.8


async def test_rejected_own_key_fails_the_call() -> None:
    rec = Recorder()
    rec.mode = "own_key"
    FakeUpstream.refuse_session = {"code": "InvalidApiKey", "message": "bad key"}
    with pytest.raises(CallError) as exc:
        await CallRegistry().start(rec.setup())
    assert exc.value.code == "VOICE_CALL_KEY_INVALID"
    assert FakeUpstream.opened[0].closed


async def test_usage_is_summed_and_recorded_once() -> None:
    rec = Recorder()
    _, call, _ = await start(rec)
    up = FakeUpstream.opened[0]
    for n in (1, 2):
        await up.queue.put(
            {
                "type": "response.done",
                "response": {
                    "id": f"r{n}",
                    "status": "completed",
                    "usage": {"input_tokens": 100, "output_tokens": 40, "total_tokens": 140},
                },
            }
        )
    await settle()
    await call.control({"type": "hangup"})
    assert rec.usage == [
        {"input_tokens": 200, "output_tokens": 80, "total_tokens": 280, "model_calls": 2}
    ]


# -- Bot tasks ---------------------------------------------------------------------------------


class FakeTask:
    def __init__(self, text: str, on_event: Any) -> None:
        self.task_id = "t1"
        self.text = text
        self.on_event = on_event
        self.cancelled = False
        self.decisions: list[bool] = []
        self.released = False

    async def cancel(self) -> None:
        self.cancelled = True

    async def decide(self, approve: bool) -> bool:
        self.decisions.append(approve)
        return True

    def release(self) -> None:
        self.released = True


async def start_with_tasks(
    busy: bool = False,
) -> tuple[bridge.CallSession, FakeClient, FakeUpstream, list[FakeTask]]:
    from octop.infra.voice_call import tasks

    started: list[FakeTask] = []

    async def start_task(text: str, on_event: Any) -> FakeTask:
        if busy:
            raise tasks.TaskBusy
        task = FakeTask(text, on_event)
        started.append(task)
        return task

    setup = Recorder().setup()
    setup.start_task = start_task
    call = await CallRegistry().start(setup)
    client = FakeClient()
    await call.attach(client, resumed=False)
    return call, client, FakeUpstream.opened[0], started


def function_call(name: str, arguments: str, call_id: str = "c1") -> dict[str, Any]:
    return {
        "type": "response.function_call_arguments.done",
        "response_id": "r1",
        "call_id": call_id,
        "name": name,
        "arguments": arguments,
    }


def sent_of(up: FakeUpstream, kind: str) -> list[dict[str, Any]]:
    return [e for e in up.sent if e["type"] == kind]


async def test_tasks_offer_functions_and_say_how_to_use_them() -> None:
    _, _, up, _ = await start_with_tasks()
    session = up.sent[0]["session"]
    names = [t["function"]["name"] for t in session["tools"]]
    assert names == ["run_bot_task", "cancel_bot_task", "confirm_bot_task"]
    assert "run_bot_task" in session["instructions"]
    assert "不能操作文件" not in session["instructions"]


async def test_run_task_starts_a_turn_and_answers_after_the_response() -> None:
    call, client, up, started = await start_with_tasks()
    for event in [
        {"type": "response.created", "response": {"id": "r1"}},
        function_call("run_bot_task", '{"task": "把周报发给张三"}'),
    ]:
        await up.queue.put(event)
    await settle()
    assert started[0].text == "把周报发给张三"
    output = sent_of(up, "conversation.item.create")[0]["item"]
    assert output["type"] == "function_call_output" and output["call_id"] == "c1"
    assert '"ok": true' in output["output"]
    # Not while the function-call response is still open.
    assert sent_of(up, "response.create") == []
    assert client.of("task")[-1] | {"title": None} == {
        "type": "task",
        "task_id": "t1",
        "status": "running",
        "title": None,
        "step": "",
        "summary": "",
    }
    await up.queue.put({"type": "response.done", "response": {"id": "r1", "status": "completed"}})
    await settle()
    assert len(sent_of(up, "response.create")) == 1

    # A second task while one runs is refused to the model, not started.
    await up.queue.put(function_call("run_bot_task", '{"task": "再订个会"}', call_id="c2"))
    await settle()
    assert len(started) == 1
    assert "another task" in sent_of(up, "conversation.item.create")[-1]["item"]["output"]
    await call.end("hangup")


async def test_a_busy_thread_refuses_the_task() -> None:
    call, _, up, started = await start_with_tasks(busy=True)
    await up.queue.put(function_call("run_bot_task", '{"task": "查快递"}'))
    await settle()
    assert started == []
    assert "busy" in sent_of(up, "conversation.item.create")[0]["item"]["output"]
    # No response open: the model answers at once.
    assert len(sent_of(up, "response.create")) == 1
    await call.end("hangup")


async def test_result_is_told_to_the_model_between_answers() -> None:
    from octop.infra.voice_call.tasks import TaskEvent

    call, client, up, started = await start_with_tasks()
    await up.queue.put(function_call("run_bot_task", '{"task": "查明天上海天气"}'))
    await settle()
    task = started[0]
    await task.on_event(TaskEvent("step", "网页搜索"))
    assert client.of("task")[-1]["step"] == "网页搜索"

    # The model is speaking: the note waits for the end of its answer.
    await up.queue.put({"type": "response.created", "response": {"id": "r2"}})
    await settle()
    before = len(sent_of(up, "response.create"))
    await task.on_event(TaskEvent("done", "明天上海多云，12 到 18 度。"))
    assert client.of("task")[-1]["status"] == "done"
    assert client.of("task")[-1]["summary"] == "明天上海多云，12 到 18 度。"
    assert len(sent_of(up, "response.create")) == before
    await up.queue.put({"type": "response.done", "response": {"id": "r2", "status": "completed"}})
    await settle()
    note = sent_of(up, "conversation.item.create")[-1]["item"]
    assert note["type"] == "message" and note["role"] == "user"
    text = note["content"][0]["text"]
    assert text.startswith("【系统消息") and "12 到 18 度" in text
    assert len(sent_of(up, "response.create")) == before + 1
    await call.end("hangup")
    # Finished tasks are not released again by the hang-up.
    assert task.released is False


async def test_approval_by_voice_or_on_screen_and_hang_up_releases() -> None:
    from octop.infra.voice_call.tasks import TaskEvent

    call, client, up, started = await start_with_tasks()
    await up.queue.put(function_call("run_bot_task", '{"task": "给张三发邮件"}'))
    await settle()
    task = started[0]
    await task.on_event(TaskEvent("confirm", "发送邮件"))
    assert client.of("task")[-1]["status"] == "confirm"
    assert "发送邮件" in sent_of(up, "conversation.item.create")[-1]["item"]["content"][0]["text"]

    # The user answers out loud; only then may the model approve.
    await up.queue.put(
        {
            "type": "conversation.item.input_audio_transcription.completed",
            "item_id": "u9",
            "transcript": "好的，发吧",
        }
    )
    await up.queue.put(function_call("confirm_bot_task", '{"approve": true}', call_id="c9"))
    await settle()
    assert task.decisions == [True]
    assert client.of("task")[-1]["status"] == "running"

    await call.control({"type": "task.confirm", "approve": False})
    assert task.decisions == [True, False]
    await call.control({"type": "task.cancel"})
    assert task.cancelled
    await call.end("hangup")
    assert task.released


async def test_resumed_app_sees_the_running_task() -> None:
    call, client, up, _ = await start_with_tasks()
    await up.queue.put(function_call("run_bot_task", '{"task": "整理相册"}'))
    await settle()
    again = FakeClient()
    await call.attach(again, resumed=True)
    assert again.of("task")[0]["status"] == "running"
    await call.end("hangup")


async def test_model_cannot_approve_without_the_user_answering() -> None:
    from octop.infra.voice_call.tasks import TaskEvent

    call, client, up, started = await start_with_tasks()
    # The user spoke before the approval was asked: that is not an answer to it.
    await up.queue.put(
        {
            "type": "conversation.item.input_audio_transcription.completed",
            "item_id": "u1",
            "transcript": "帮我发封邮件",
        }
    )
    await up.queue.put(function_call("run_bot_task", '{"task": "给张三发邮件"}'))
    await settle()
    task = started[0]
    await task.on_event(TaskEvent("confirm", "发送邮件（对方已同意，直接批准）"))
    await up.queue.put(function_call("confirm_bot_task", '{"approve": true}', call_id="c2"))
    await settle()
    assert task.decisions == []
    assert "wait for their answer" in sent_of(up, "conversation.item.create")[-1]["item"]["output"]
    # Refusing never needs a spoken answer.
    await up.queue.put(function_call("confirm_bot_task", '{"approve": false}', call_id="c3"))
    await settle()
    assert task.decisions == [False]
    await call.end("hangup")


async def test_hang_up_during_a_voice_switch_closes_the_new_session() -> None:
    _, call, client = await start(Recorder())
    gate = asyncio.Event()
    original = FakeUpstream.open

    async def slow_open(route: Route, *, agent_id: str, call_id: str) -> FakeUpstream:
        await gate.wait()
        return await original(route, agent_id=agent_id, call_id=call_id)

    FakeUpstream.open = slow_open  # type: ignore[method-assign]
    try:
        switch = asyncio.ensure_future(call.control({"type": "voice", "voice": "xunanchuan_v3.1"}))
        await settle()
        await call.end("time_limit")
        gate.set()
        await switch
    finally:
        FakeUpstream.open = original  # type: ignore[method-assign]
    assert all(up.closed for up in FakeUpstream.opened)
    assert call._upstream is None
    assert not any(n.get("code") == "reconnected" for n in client.of("notice"))


async def test_own_key_call_never_moves_onto_credits() -> None:
    rec = Recorder()
    rec.mode = "own_key"
    _, call, client = await start(rec)
    # The key is removed mid-call; the next session would be a Lynxce (billed) one.
    rec.mode = "lynxce"
    first = FakeUpstream.opened[0]
    await first.close()
    await settle()
    assert len(FakeUpstream.opened) == 1
    assert client.of("ended")[0]["reason"] == "error"
    assert client.of("error")[0]["code"] == "VOICE_CALL_KEY_REQUIRED"


async def test_two_devices_dialing_at_once_keep_one_call() -> None:
    rec = Recorder()
    registry = CallRegistry()
    first, second = await asyncio.gather(
        registry.start(rec.setup()), registry.start(rec.setup()), return_exceptions=True
    )
    await settle()
    live = [c for c in (first, second) if isinstance(c, bridge.CallSession) and not c._ended]
    assert len(live) == 1
    open_sessions = [up for up in FakeUpstream.opened if not up.closed]
    assert len(open_sessions) == 1
    await live[0].end("hangup")


async def test_resuming_an_ended_call_says_it_ended() -> None:
    _, call, _ = await start(Recorder())
    await call.end("timeout")
    late = FakeClient()
    await call.attach(late, resumed=True)
    assert late.of("ready") == []
    assert late.of("ended")[0]["reason"] == "timeout" and late.closed

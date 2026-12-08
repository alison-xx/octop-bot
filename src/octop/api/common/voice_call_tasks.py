"""Bot tasks from a call, run as ordinary dashboard chat turns.

A task is the same turn the chat socket would start for this user in this thread: the same
prepare / enqueue path, so skills, connectors, approvals, usage and push all behave as in the chat.
The call follows the turn through a hub connection subscribed to the thread; hanging up drops that
connection, so a long task pushes its result when it finishes, like any unwatched chat reply.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from typing import Any

from octop.i18n import tool_display_name
from octop.infra.voice_call import tasks

logger = logging.getLogger(__name__)
_BACKGROUND: set[asyncio.Task[None]] = set()


def task_starter(server: Any, *, agent_id: str, user: Any, locale: str) -> Any:
    """``thread_id → StartTask`` for :func:`octop.infra.voice_call.service.start_call`."""

    def for_thread(thread_id: str) -> tasks.StartTask:
        async def start(text: str, on_event: tasks.OnTaskEvent) -> tasks.TaskHandle:
            task = CallTask(
                server, agent_id=agent_id, user=user, thread_id=thread_id, locale=locale
            )
            await task.start(text, on_event)
            return task

        return start

    return for_thread


class CallTask:
    def __init__(
        self, server: Any, *, agent_id: str, user: Any, thread_id: str, locale: str
    ) -> None:
        self.task_id = uuid.uuid4().hex[:12]
        self._server = server
        self._agent_id = agent_id
        self._user = user
        self._thread_id = thread_id
        self._locale = locale
        self._conn_id = f"voice-task-{self.task_id}"
        self._message_id = f"voice-task-{self.task_id}"
        self._on_event: tasks.OnTaskEvent | None = None
        self._candidate_turn: str | None = None
        self._turn_id: str | None = None
        self._reply = ""
        self._step = ""
        self._waiting_approval = False
        self._finished = False

    # -- start ------------------------------------------------------------------------------

    async def start(self, text: str, on_event: tasks.OnTaskEvent) -> None:
        from octop.api.routers.chat.models import ChatTurnBody  # noqa: PLC0415
        from octop.api.routers.chat.turn import (  # noqa: PLC0415
            build_dashboard_inbound,
            prepare_dashboard_turn,
        )
        from octop.api.routers.chat.ws import _thread_hitl_paused  # noqa: PLC0415
        from octop.infra.gateway.ws import WS_CHANNEL_ID  # noqa: PLC0415

        gateway = self._server.app_runtime.gateway
        hub = gateway.ws_hub
        # One reply at a time in a thread: a task never steers into a running chat turn.
        if hub.is_turn_active(self._thread_id) or _thread_hitl_paused(
            gateway, self._thread_id, self._agent_id
        ):
            raise tasks.TaskBusy
        turn = ChatTurnBody(
            messages=[{"role": "user", "content": text, "id": self._message_id}],
            thread_id=self._thread_id,
            # An Octop Bot client turn (Chief tools, tasks), with no phone-side tools on a call.
            device_tools=[],
        )
        prepared = await prepare_dashboard_turn(
            self._server, agent_id=self._agent_id, user=self._user, turn=turn
        )
        self._on_event = on_event
        hub.register(self._conn_id, self._frame)
        hub.subscribe(prepared.thread_id, self._conn_id)
        inbound = build_dashboard_inbound(
            agent_id=self._agent_id,
            user_id=self._user.id,
            prepared=prepared,
            turn=turn,
            ws_connection_id=self._conn_id,
            user_is_admin=bool(getattr(self._user, "is_admin", False)),
        )
        gateway.channel_manager.enqueue(WS_CHANNEL_ID, inbound)

    # -- following the turn -----------------------------------------------------------------

    async def _frame(self, frame: dict[str, Any]) -> None:
        kind = str(frame.get("type") or "")
        turn_id = frame.get("turn_id")
        if self._turn_id is None:
            # The thread's frames include other turns: ours is the one whose user bubble we sent.
            if kind == "turn.started":
                self._candidate_turn = str(turn_id or "")
            elif kind == "user" and frame.get("message_id") == self._message_id:
                self._turn_id = self._candidate_turn
            return
        if turn_id is not None and turn_id != self._turn_id:
            return
        await self._chunk(frame)

    async def _chunk(self, chunk: dict[str, Any]) -> None:
        kind = str(chunk.get("type") or "")
        if kind == "tool_call_chunk":
            # Arguments stream in pieces; only the first piece names the tool.
            name = str(chunk.get("name") or "").strip()
            label = tool_display_name(name, self._locale) if name else ""
            if label and label != self._step:
                self._step = label
                await self._emit(tasks.TaskEvent("step", label))
        elif kind == "tool_result":
            # The answer the user gets is what the Bot says after its last tool.
            self._reply = ""
        elif kind == "token":
            self._reply += str(chunk.get("content") or "")
        elif kind == "hitl_required":
            self._waiting_approval = True
            await self._emit(tasks.TaskEvent("confirm", tasks.hitl_summary(chunk.get("request"))))
        elif kind == "error":
            await self._finish(tasks.TaskEvent("failed", str(chunk.get("message") or "")))
        elif kind == "done" and not self._waiting_approval and not chunk.get("hitl_paused"):
            await self._finish(tasks.TaskEvent("done", self._reply.strip()))

    async def _emit(self, event: tasks.TaskEvent) -> None:
        on_event = self._on_event
        if on_event is None:
            return
        try:
            await on_event(event)
        except Exception:
            logger.exception("voice call task: event delivery failed task=%s", self.task_id)

    async def _finish(self, event: tasks.TaskEvent) -> None:
        if self._finished:
            return
        self._finished = True
        await self._emit(event)
        self.release()

    # -- TaskHandle -------------------------------------------------------------------------

    async def cancel(self) -> None:
        gateway = self._server.app_runtime.gateway
        steer = getattr(gateway, "steer", None)
        if steer is not None:
            with contextlib.suppress(Exception):
                steer.mark_cancelling(self._thread_id)
            with contextlib.suppress(Exception):
                steer.discard(self._thread_id, reason="turn_cancelled")
        self._server.app_runtime.agent_registry.cancel_stream(self._agent_id, self._thread_id)
        await self._finish(tasks.TaskEvent("cancelled"))

    async def decide(self, approve: bool) -> bool:
        from octop.api.routers.chat.routes import (  # noqa: PLC0415
            iter_dashboard_hitl_resume_chunks,
        )

        if not self._waiting_approval or self._finished:
            return False
        processor = self._server.app_runtime.gateway.processor
        coordinator = processor.hitl_coordinator
        pending = coordinator.store.resolve_pending_for_thread(
            self._thread_id, agent_id=self._agent_id, user_id=self._user.id
        )
        if pending is None:
            return False
        decisions = [{"type": "approve"}] if approve else [{"type": "reject"}]
        self._waiting_approval = False

        async def never() -> bool:
            return False

        async def resume() -> None:
            # Resume chunks do not go through the hub: the call reads them here.
            async for chunk in iter_dashboard_hitl_resume_chunks(
                server=self._server,
                processor=processor,
                hitl_coordinator=coordinator,
                agent_id=self._agent_id,
                thread_id=self._thread_id,
                user_id=self._user.id,
                decisions=decisions,
                pending=pending,
                session_key=pending.session_key,
                channel_type=pending.channel_type,
                locale=self._locale,
                is_disconnected=never,
            ):
                await self._chunk(chunk)

        job = asyncio.create_task(resume())
        _BACKGROUND.add(job)
        job.add_done_callback(_BACKGROUND.discard)
        return True

    def release(self) -> None:
        self._on_event = None
        with contextlib.suppress(Exception):
            self._server.app_runtime.gateway.ws_hub.unregister(self._conn_id)

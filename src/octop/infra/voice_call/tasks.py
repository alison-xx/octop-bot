"""Work handed from a call to the Bot: the realtime model calls a function, the Bot runs a turn.

The voice model only talks. When the user asks for real work (a skill, a connector, a file, the
cloud computer), it calls :data:`RUN`; Octop then starts an ordinary chat turn in the Bot's thread,
with everything a chat turn may use, and tells the model how it went so it can say so. A task
outlives the call: hanging up only stops the call from following it.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal, Protocol

RUN = "run_bot_task"
CANCEL = "cancel_bot_task"
CONFIRM = "confirm_bot_task"
# What the call keeps of a result for the model to speak from (the full answer is in the chat).
RESULT_CHARS = 1200

TaskStatus = Literal["running", "confirm", "done", "failed", "cancelled"]


@dataclass(frozen=True)
class TaskEvent:
    """How a task moved on: ``step`` carries a tool's display name, ``confirm`` what needs a yes,
    ``done`` the Bot's answer, ``failed`` the error."""

    kind: Literal["step", "confirm", "done", "failed", "cancelled"]
    text: str = ""


class TaskHandle(Protocol):
    task_id: str

    async def cancel(self) -> None: ...

    async def decide(self, approve: bool) -> bool:
        """Answer the pending approval; False when nothing is waiting."""
        ...

    def release(self) -> None:
        """The call is over: stop reporting to it. The turn itself carries on."""
        ...


OnTaskEvent = Callable[[TaskEvent], Awaitable[None]]
# (what to do, where to report) → the running task. Raises :class:`TaskBusy`.
StartTask = Callable[[str, OnTaskEvent], Awaitable[TaskHandle]]


class TaskBusy(Exception):
    """The Bot is already answering in this thread (a chat turn, or an approval waits)."""


def tool_specs() -> list[dict[str, Any]]:
    """Function declarations for ``session.tools`` (read by the model, not shown to people)."""
    return [
        {
            "type": "function",
            "function": {
                "name": RUN,
                "description": (
                    "Hand a piece of real work to the Bot, which runs it in the chat with all of "
                    "its skills, connectors, files, scheduled tasks, cloud computer and team. Use "
                    "it whenever the user asks you to do, make, send, look up in their accounts, "
                    "schedule or change something you cannot do by talking. Write the task as a "
                    "complete instruction in the user's language, with every detail they gave. "
                    "One task at a time; the result comes back to you as a message."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "task": {
                            "type": "string",
                            "description": "The full instruction for the Bot.",
                        }
                    },
                    "required": ["task"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": CANCEL,
                "description": "Stop the task that is running, when the user asks to.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": CONFIRM,
                "description": (
                    "Answer the task's request for approval after the user said yes or no out "
                    "loud. Only call it after asking the user."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "approve": {
                            "type": "boolean",
                            "description": "True if the user agreed, false if they refused.",
                        }
                    },
                    "required": ["approve"],
                },
            },
        },
    ]


def arguments(raw: Any) -> dict[str, Any]:
    """A function call's arguments; anything unreadable is no arguments."""
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(str(raw or "{}"))
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def output(**fields: Any) -> str:
    """A function result for the model."""
    return json.dumps(fields, ensure_ascii=False)


def short_result(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= RESULT_CHARS else text[: RESULT_CHARS - 1] + "…"


def title(task: str, limit: int = 40) -> str:
    """The task as one short line for the call screen."""
    line = " ".join(task.split())
    return line if len(line) <= limit else line[: limit - 1] + "…"


def hitl_summary(request: Any) -> str:
    """What an approval card asks, in one line: the tool and its description."""
    if not isinstance(request, dict):
        return ""
    actions = request.get("action_requests")
    if not isinstance(actions, list) or not actions or not isinstance(actions[0], dict):
        return ""
    first = actions[0]
    parts = [str(first.get(k) or "").strip() for k in ("description", "name")]
    return next((p for p in parts if p), "")[:200]

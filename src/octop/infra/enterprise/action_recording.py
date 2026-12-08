"""Bot action recording on an enterprise instance (``docs/octop-bot-enterprise.md`` §7.8).

When the company turns it on, every tool a Bot calls is written to ``audit_log`` (category
``bot_action``, action ``bot.tool``): which member's turn, which Bot, the tool, one short target
(a file path, a URL's host or a command's program), whether it succeeded and how long it took.
Arguments, output and conversation text are never stored, and secrets in the target are masked.
Rows are kept for 90 days.
"""

from __future__ import annotations

import asyncio
import json
import logging
import posixpath
import re
import shlex
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from octop.infra.db.services import RepoBundle
from octop.infra.desktop import bot_enterprise_enabled
from octop.infra.utils.audit_categories import BOT_ACTION

logger = logging.getLogger(__name__)

SETTING_KEY = "enterprise.action_recording"
ACTION = "bot.tool"
RETENTION_DAYS = 90
_PRUNE_EVERY = 6 * 3600.0
_last_prune = 0.0

_MAX_ARGS_CHARS = 64_000
_MAX_TARGET_CHARS = 200
_MAX_CALLS = 500
# Calls a turn opened but did not finish: an approval pause ends the stream between the call
# and its result, and the resume is a new stream. Process-local, like the paused graph.
_MAX_OPEN_THREADS = 256
_open_calls: OrderedDict[tuple[str, str], dict[str, _Call]] = OrderedDict()
_open_lock = threading.Lock()

_PATH_KEYS = ("file_path", "path", "filename", "file", "target_file", "directory", "dir", "cwd")
_URL_KEYS = ("url", "uri", "href", "endpoint")
_COMMAND_KEYS = ("command", "cmd")
_COMMAND_PREFIXES = frozenset({"sudo", "env", "nohup", "time", "exec"})

_SECRET_PATTERNS = (
    re.compile(r"(?i)\b(sk|pk|rk|ghp|gho|ghs|xox[abp]|glpat|AKIA)[-_A-Za-z0-9]{8,}"),
    re.compile(r"(?i)(token|secret|password|passwd|api[-_]?key|access[-_]?key)=[^\s&/]+"),
)
# A long run of letters and digits mixed (a key or token), not a long plain name.
_LONG_TOKEN = re.compile(r"[A-Za-z0-9+_-]{32,}={0,2}")


def action_recording_enabled(repos: RepoBundle) -> bool:
    """Whether this instance records Bot actions: an enterprise instance that turned it on.

    The one place that reads the switch: the policy engine (E2a) moves it to
    ``data.action_recording`` here."""
    if not bot_enterprise_enabled():
        return False
    return repos.settings_repo.get(SETTING_KEY) == "1"


def set_action_recording(repos: RepoBundle, on: bool) -> None:
    """Turn recording on or off (moves with :func:`action_recording_enabled`)."""
    repos.settings_repo.set(SETTING_KEY, "1" if on else "0")


def start_turn(
    repos: RepoBundle,
    *,
    agent_id: str = "",
    thread_id: str = "",
    resume: bool = False,
) -> ActionTracker | None:
    """A tracker for one turn when recording is on, else ``None``. Never raises.

    A resumed approval picks up the calls its paused turn opened, so their results count. Any
    other turn drops what a paused turn left: those calls will not get a result."""
    try:
        with _open_lock:
            waiting = _open_calls.pop((agent_id, thread_id), None)
        if not action_recording_enabled(repos):
            return None
        tracker = ActionTracker()
        if resume and waiting:
            now = time.monotonic()
            for call in waiting.values():
                call.started = now  # time the tool, not the wait for approval
            tracker._calls.update(waiting)
        return tracker
    except Exception:
        logger.exception("bot action recording check failed")
        return None


def _keep_open_calls(tracker: ActionTracker, agent_id: str, thread_id: str) -> None:
    key = (agent_id, thread_id)
    with _open_lock:
        if not tracker._calls:
            _open_calls.pop(key, None)
            return
        _open_calls[key] = dict(tracker._calls)
        _open_calls.move_to_end(key)
        while len(_open_calls) > _MAX_OPEN_THREADS:
            _open_calls.popitem(last=False)


def _mask_token(match: re.Match[str]) -> str:
    token = match.group(0)
    mixed = any(c.isdigit() for c in token) and any(c.isalpha() for c in token)
    return "***" if mixed else token


def mask(text: str) -> str:
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub("***", text)
    return _LONG_TOKEN.sub(_mask_token, text)


def _clip(text: str) -> str:
    text = mask(text.strip())
    return text if len(text) <= _MAX_TARGET_CHARS else text[: _MAX_TARGET_CHARS - 1] + "…"


def _program(command: str) -> str | None:
    try:
        words = shlex.split(command, posix=True)
    except ValueError:
        words = command.split()
    for word in words:
        if "=" in word.split("/", 1)[0] or word in _COMMAND_PREFIXES or word.startswith("-"):
            continue
        return posixpath.basename(word) or None
    return None


def target_of(args: object) -> str | None:
    """The one short thing a tool call worked on, or ``None``. Never the arguments themselves."""
    if isinstance(args, str):
        try:
            args = json.loads(args) if args.strip() else {}
        except ValueError:
            return None
    if not isinstance(args, dict):
        return None
    for key in _PATH_KEYS:
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            return _clip(value)
    for key in _URL_KEYS:
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            try:
                host = urlsplit(value.strip()).hostname
            except ValueError:  # e.g. "https://[bad": a malformed URL has no target
                return None
            return _clip(host) if host else None
    for key in _COMMAND_KEYS:
        value = args.get(key)
        if isinstance(value, list):
            value = " ".join(str(part) for part in value)
        if isinstance(value, str) and value.strip():
            program = _program(value)
            return _clip(program) if program else None
    return None


def _attr(message: Any, key: str) -> Any:
    if isinstance(message, dict):
        return message.get(key)
    return getattr(message, key, None)


@dataclass
class _Call:
    name: str = ""
    args: str = ""
    args_obj: object = None
    started: float = field(default_factory=time.monotonic)


@dataclass(frozen=True)
class Action:
    tool: str
    target: str | None
    status: str
    duration_ms: int | None


class ActionTracker:
    """Collect the tool calls of one turn from harness chunks."""

    def __init__(self) -> None:
        self._calls: dict[str, _Call] = {}
        self._ids_by_index: dict[int, str] = {}
        self.actions: list[Action] = []

    def observe(self, chunk: object) -> None:
        """Note a chunk. Never raises: recording must not break the turn it watches."""
        if not isinstance(chunk, dict):
            return
        try:
            kind = chunk.get("type")
            if kind == "tool_call_chunk":
                self._call_chunk(chunk)
            elif kind == "tool_result":
                self._result(chunk)
        except Exception:  # noqa: BLE001
            logger.debug("action recording skipped a chunk", exc_info=True)

    def _call_chunk(self, chunk: dict[str, Any]) -> None:
        index = chunk.get("index")
        call_id = str(chunk.get("id") or "")
        if isinstance(index, int) and not isinstance(index, bool):
            if call_id:
                self._ids_by_index[index] = call_id
            else:
                call_id = self._ids_by_index.get(index, "")
        if not call_id:
            return
        call = self._calls.get(call_id)
        if call is None:
            if len(self._calls) >= _MAX_CALLS:
                return
            call = self._calls[call_id] = _Call()
        name = chunk.get("name")
        if isinstance(name, str) and name and not call.name:
            call.name = name
        args = chunk.get("args")
        if isinstance(args, str):
            if len(call.args) + len(args) <= _MAX_ARGS_CHARS:
                call.args += args
        elif isinstance(args, dict):
            call.args_obj = args

    def _result(self, chunk: dict[str, Any]) -> None:
        messages = chunk.get("messages")
        if not isinstance(messages, list) or not messages:
            messages = [chunk]
        for message in messages:
            # Only calls this turn opened, each once: media offload and patched tool calls can
            # hand back the whole thread's history (see ``select_turn_tool_results``).
            call_id = str(_attr(message, "tool_call_id") or _attr(message, "id") or "")
            call = self._calls.pop(call_id, None) if call_id else None
            if call is None:
                continue
            name = _attr(message, "name")
            tool = call.name or (name if isinstance(name, str) else "") or "tool"
            status = "error" if _attr(message, "status") == "error" else "ok"
            target = target_of(call.args_obj if call.args_obj is not None else call.args)
            duration = int((time.monotonic() - call.started) * 1000)
            if len(self.actions) < _MAX_CALLS:
                self.actions.append(Action(tool[:120], target, status, duration))


def record(
    repos: RepoBundle,
    *,
    user_id: int | None,
    agent_id: str,
    thread_id: str,
    actions: list[Action],
) -> None:
    """Write one turn's actions, then prune rows past retention now and then. Never raises."""
    global _last_prune
    if not actions:
        return
    try:
        username = None
        if user_id:
            row = repos.user_repo.get(user_id)
            username = row.username if row is not None else None
        agent = repos.agent_repo.get(agent_id)
        if username is None and agent is not None and agent.user_id:
            owner = repos.user_repo.get(int(agent.user_id))
            username = owner.username if owner is not None else None
        bot_name = agent.name if agent is not None else None
        repos.audit_repo.write_many(
            [
                {
                    "actor": username,
                    "action": ACTION,
                    "target": action.tool,
                    "category": BOT_ACTION,
                    "payload": json.dumps(
                        {
                            "agent_id": agent_id,
                            "bot_name": bot_name,
                            "thread_id": thread_id,
                            "tool": action.tool,
                            "target": action.target,
                            "status": action.status,
                            "duration_ms": action.duration_ms,
                        },
                        ensure_ascii=False,
                    ),
                }
                for action in actions
            ]
        )
        now = time.monotonic()
        if now - _last_prune >= _PRUNE_EVERY:
            _last_prune = now
            cutoff = int(time.time()) - RETENTION_DAYS * 86400
            repos.audit_repo.delete_category_before(BOT_ACTION, cutoff)
    except Exception:
        logger.exception("bot action recording failed agent=%s", agent_id)


async def flush(
    repos: RepoBundle,
    tracker: ActionTracker | None,
    *,
    user_id: object,
    agent_id: str,
    thread_id: str,
) -> None:
    """Write a finished (or stopped) turn's actions off the event loop. Never raises.

    Calls still waiting for a result (an approval pause) are kept for the resumed turn."""
    if tracker is None:
        return
    _keep_open_calls(tracker, agent_id, thread_id)
    if not tracker.actions:
        return
    uid = user_id if isinstance(user_id, int) and not isinstance(user_id, bool) else None
    if uid is None and isinstance(user_id, str) and user_id.isdigit():
        uid = int(user_id)
    actions, tracker.actions = tracker.actions, []
    # ``record`` never raises. If the turn is cancelled here, the worker thread still finishes
    # the write; only the cancellation propagates.
    await asyncio.to_thread(
        record, repos, user_id=uid, agent_id=agent_id, thread_id=thread_id, actions=actions
    )

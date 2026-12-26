"""Force browser tool calls onto the current user's isolated profile."""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import ToolMessage
from langgraph.config import get_config
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.types import Command

from octop.infra.control.browser.bundled import browser_enabled
from octop.infra.control.browser.handoff import control_owner_for
from octop.infra.utils.browser_media import parse_octop_user_id, user_browser_profile

logger = logging.getLogger(__name__)

_BROWSER_TOOL = "browser_use"
_SCREENSHOT_ACTIONS = frozenset({"screenshot", "snapshot"})
_MISSING_USER = (
    "browser_use blocked: the current turn has no Octop user id, "
    "so a browser profile cannot be isolated."
)
_NOT_ENABLED = (
    "browser_use blocked: Chromium is installed but not enabled. "
    "Ask the user to enable it on the Remote Browser page."
)


_SCREENSHOT_ACTIONS = frozenset({"screenshot", "snapshot"})
_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg")


def _default_screenshots_dir() -> Path | None:
    try:
        from octop_browser.settings import OctopSettings  # noqa: PLC0415

        return Path(OctopSettings().screenshots_dir).expanduser().resolve()
    except Exception:  # noqa: BLE001 - library layout changed: nothing to move
        return None


def _adopt_default_screenshots(
    result: ToolMessage | Command[Any], screenshots_dir: Path
) -> ToolMessage | Command[Any]:
    """Move screenshots ``batch`` saved in octop-browser's default folder to the agent's.

    ``batch`` takes no screenshot path, so its closing capture lands beside browser
    logins and the reply's image card would 404. Copy each such file into this agent's
    ``outbound/screenshots`` and point the result at the copy.

    The result text can quote the page, so a match is only a candidate: it must resolve
    (``..`` and symlinks followed) to a regular file inside octop-browser's folder.
    """
    if not isinstance(result, ToolMessage) or not isinstance(result.content, str):
        return result
    default_dir = _default_screenshots_dir()
    if default_dir is None:
        return result
    content = result.content
    root = default_dir.resolve()
    pattern = re.compile(re.escape(str(default_dir)) + r"[/\\][^\s\"'\]\)]+")
    for match in set(pattern.findall(content)):
        try:
            source = Path(match).resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if (
            source.suffix.lower() not in _IMAGE_SUFFIXES
            or not source.is_relative_to(root)
            or not source.is_file()
        ):
            continue
        target = screenshots_dir / source.name
        try:
            screenshots_dir.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        except OSError:
            logger.warning("browser_use: could not adopt batch screenshot %s", source.name)
            continue
        content = content.replace(match, str(target))
    if content == result.content:
        return result
    return result.model_copy(update={"content": content})


def _screenshot_path(requested: object, screenshots_dir: Path) -> str:
    """Where a screenshot goes: always this agent's ``outbound/screenshots``.

    octop-browser otherwise writes to its process-wide default (``~/.octop-browser``),
    which sits beside browser logins and is never served back, so the reply's image
    card would 404. A model-chosen ``.png`` name is kept; its directory is not.
    """
    name = Path(str(requested or "")).name
    if not name.lower().endswith(".png"):
        name = f"octop-{int(time.time() * 1000)}.png"
    return str(screenshots_dir / name)


def _bind_browser_profile(
    request: ToolCallRequest,
    agent_id: str | None,
    screenshots_dir: Path | None = None,
) -> ToolCallRequest | ToolMessage:
    tool_call = request.tool_call
    if str(tool_call.get("name") or "") != _BROWSER_TOOL:
        return request

    if not browser_enabled():
        return ToolMessage(
            content=_NOT_ENABLED,
            tool_call_id=str(tool_call.get("id") or ""),
            status="error",
        )

    configurable = dict(get_config().get("configurable") or {})
    user_id = parse_octop_user_id(configurable.get("user"))
    if user_id is None:
        logger.warning("browser_use blocked: configurable.user is missing or invalid")
        return ToolMessage(
            content=_MISSING_USER,
            tool_call_id=str(tool_call.get("id") or ""),
            status="error",
        )

    raw_args = tool_call.get("args")
    args = dict(raw_args) if isinstance(raw_args, dict) else {}
    bot_id = agent_id if configurable.get("octop_bot_browser") is True else None
    profile = user_browser_profile(user_id, bot_id)
    if bot_id and control_owner_for(profile) == "user":
        return ToolMessage(
            content="browser_use paused while the user has control of this Bot browser.",
            tool_call_id=str(tool_call.get("id") or ""),
            status="error",
        )
    args["profile"] = profile
    action = str(args.get("action") or "").strip().lower()
    if screenshots_dir is not None and action in _SCREENSHOT_ACTIONS:
        args["path"] = _screenshot_path(args.get("path"), screenshots_dir)
    return request.override(tool_call={**tool_call, "args": args})


class BrowserProfileMiddleware(AgentMiddleware[Any, Any]):
    """Prevent model-selected profiles from crossing Octop user boundaries."""

    def __init__(self, agent_id: str | None = None, screenshots_dir: Path | None = None) -> None:
        self.agent_id = agent_id
        # The agent's own ``outbound/screenshots`` when it may write to this host's disk.
        self.screenshots_dir = screenshots_dir

    def wrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], ToolMessage | Command[Any]],
    ) -> ToolMessage | Command[Any]:
        bound = _bind_browser_profile(request, self.agent_id, self.screenshots_dir)
        if isinstance(bound, ToolMessage):
            return bound
        return self._adopt(bound, handler(bound))

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        bound = _bind_browser_profile(request, self.agent_id, self.screenshots_dir)
        if isinstance(bound, ToolMessage):
            return bound
        result = await handler(bound)
        if self._is_batch(bound) and self.screenshots_dir is not None:
            return await asyncio.to_thread(_adopt_default_screenshots, result, self.screenshots_dir)
        return result

    @staticmethod
    def _is_batch(request: ToolCallRequest) -> bool:
        call = request.tool_call
        args = call.get("args") if isinstance(call.get("args"), dict) else {}
        return (
            str(call.get("name") or "") == _BROWSER_TOOL
            and str(args.get("action") or "").strip().lower() == "batch"
        )

    def _adopt(
        self, request: ToolCallRequest, result: ToolMessage | Command[Any]
    ) -> ToolMessage | Command[Any]:
        if self._is_batch(request) and self.screenshots_dir is not None:
            return _adopt_default_screenshots(result, self.screenshots_dir)
        return result


__all__ = ["BrowserProfileMiddleware"]

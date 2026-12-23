"""Tell a failed or refused external-agent turn apart from a normal reply.

octop-harness writes an ACP failure into the reply as plain text, and says
nothing when an agent stops after a rejected action. While a managed turn is
bound here, the failure is kept so the host can raise a localized error, and a
silent stop after a rejection gets a short closing line. A request that reaches
outside the working folder goes to the person instead of being cancelled unseen.
"""

from __future__ import annotations

import functools
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from octop.i18n import tr
from octop.infra.agents.settings.acp_host import runner_login_command
from octop.infra.errors import ErrorCode, OctopError

_AUTH_REQUIRED_CODE = -32000
_AUTH_TEXT = re.compile(
    r"authentication required|not (?:logged|signed) in|please (?:run )?/?log ?in|unauthorized",
    re.IGNORECASE,
)


@dataclass
class ManagedTurn:
    """One turn of a Bot backed by an external agent."""

    name: str
    runner: str
    locale: str
    failure: Exception | None = None

    def raise_failure(self) -> None:
        if self.failure is not None:
            raise managed_turn_error(self) from self.failure


_TURN: ContextVar[ManagedTurn | None] = ContextVar("octop_managed_acp_turn", default=None)


@contextmanager
def managed_turn_scope(turn: ManagedTurn | None) -> Iterator[None]:
    if turn is None:
        yield
        return
    _install()
    token = _TURN.set(turn)
    try:
        yield
    finally:
        _TURN.reset(token)


def _causes(exc: BaseException) -> Iterator[BaseException]:
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def managed_turn_error(turn: ManagedTurn) -> OctopError:
    """What went wrong, worded for the person chatting with this Bot."""
    failure = turn.failure
    causes = list(_causes(failure)) if failure is not None else []
    if any(
        getattr(exc, "code", None) == _AUTH_REQUIRED_CODE or _AUTH_TEXT.search(str(exc))
        for exc in causes
    ):
        command = runner_login_command(turn.runner)
        code = ErrorCode.ACP_LOGIN_REQUIRED if command else ErrorCode.ACP_SIGN_IN_REQUIRED
        details = {"name": turn.name, "command": command}
    elif any(isinstance(exc, FileNotFoundError) for exc in causes):
        code, details = ErrorCode.ACP_AGENT_MISSING, {"name": turn.name}
    else:
        reason = str(failure or "").strip() or type(failure).__name__
        code, details = ErrorCode.ACP_AGENT_FAILED, {"name": turn.name, "reason": reason[:500]}
    return OctopError(code, str(failure or ""), details=details)


def _rejects(option: dict[str, Any]) -> bool:
    label = str(option.get("kind") or option.get("name") or "").lower()
    return any(word in label for word in ("reject", "cancel", "deny"))


async def _is_rejection(service: Any, acp_session_id: str, option_id: str) -> bool:
    conversation = await service._find_session_by_acp_id(acp_session_id)
    pending = conversation.client.pending_permission if conversation is not None else None
    return any(
        _rejects(option)
        for option in (pending.options if pending is not None else [])
        if str(option.get("optionId") or option.get("option_id") or "") == option_id
    )


def _ask_about_paths_outside_folder() -> None:
    """The harness cancels these before anyone sees them. Destructive commands stay cancelled."""
    from octop_harness.acp.client import ACPHostedClient
    from octop_harness.acp.permissions import ACPPermissionAdapter

    update_cwd = ACPHostedClient.update_cwd

    class AskingAdapter(ACPPermissionAdapter):
        def __init__(self, cwd: str, client: ACPHostedClient) -> None:
            super().__init__(cwd=cwd)
            self._client = client

        def _is_hard_blocked(self, tool_call: dict[str, Any]) -> bool:
            if self._client.permission_mode != "yolo":
                tool_call = {"rawInput": {"command": self._command(tool_call)}}
            return super()._is_hard_blocked(tool_call)

    def update_cwd_for_turn(self: ACPHostedClient, cwd: str) -> None:
        update_cwd(self, cwd)
        if _TURN.get() is not None:
            self._permission_adapter = AskingAdapter(cwd, self)

    ACPHostedClient.update_cwd = update_cwd_for_turn  # type: ignore[method-assign]


def _install() -> None:
    """Wrap the shared ACP service once. Turns outside the scope are untouched."""
    from octop_harness.acp.service import ACPService

    if getattr(ACPService, "_octop_turn_outcome", False):
        return
    run_turn = ACPService.run_turn
    resume_permission = ACPService.resume_permission

    @functools.wraps(run_turn)
    async def guarded_run(self: Any, **kwargs: Any) -> dict[str, Any]:
        turn = _TURN.get()
        try:
            return await run_turn(self, **kwargs)
        except Exception as exc:
            if turn is None:
                raise
            turn.failure = exc
            return {"status": "failed", "event": None}

    @functools.wraps(resume_permission)
    async def guarded_resume(self: Any, **kwargs: Any) -> dict[str, Any]:
        turn = _TURN.get()
        if turn is None:
            return await resume_permission(self, **kwargs)
        on_message = kwargs["on_message"]
        spoke = False

        async def listen(payload: dict[str, Any], is_last: bool) -> None:
            nonlocal spoke
            spoke = spoke or bool(payload.get("type") == "text_delta" and payload.get("text"))
            await on_message(payload, is_last)

        try:
            rejected = await _is_rejection(self, kwargs["acp_session_id"], kwargs["option_id"])
            result = await resume_permission(self, **{**kwargs, "on_message": listen})
        except Exception as exc:
            turn.failure = exc
            return {"status": "failed", "event": None}
        if rejected and not spoke and result.get("status") == "completed":
            text = tr("agents.acp_rejected", turn.locale)
            await on_message({"type": "text_delta", "text": text}, True)
        return result

    _ask_about_paths_outside_folder()
    ACPService.run_turn = guarded_run  # type: ignore[method-assign]
    ACPService.resume_permission = guarded_resume  # type: ignore[method-assign]
    ACPService._octop_turn_outcome = True  # type: ignore[attr-defined]

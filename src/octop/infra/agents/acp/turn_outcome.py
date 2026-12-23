"""Tell a failed or refused external-agent turn apart from a normal reply.

octop-harness writes an ACP failure into the reply as plain text, and says
nothing when an agent stops after a rejected action. While a managed turn is
bound here, the failure is kept so the host can raise a localized error, and a
silent stop after a rejection gets a short closing line. A request that reaches
outside the working folder goes to the person instead of being cancelled unseen.

A turn may also carry the project folder its owner picked. The agent then runs
there, while the Bot's own files, including the record of ACP sessions, stay in
the Bot's workspace.
"""

from __future__ import annotations

import functools
import hashlib
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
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
    project_dir: str | None = None
    # The Bot's own workspace, known once the harness starts the turn.
    workspace_dir: str = ""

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


async def _enter_folder(service: Any, turn: ManagedTurn, kwargs: dict[str, Any]) -> dict[str, Any]:
    """Point the turn at its folder. An agent started in another folder is closed first."""
    if turn.project_dir:
        turn.workspace_dir = str(kwargs["cwd"])
        kwargs = {**kwargs, "cwd": turn.project_dir}
    thread_id, runner = kwargs["thread_id"], kwargs["runner"]
    live = await service.get_session(thread_id, runner)
    if live is not None and live.cwd != kwargs["cwd"]:
        busy = live.prompt_task is not None and not live.prompt_task.done()
        if not busy:
            await service.close_thread_session(thread_id=thread_id, runner=runner)
    return kwargs


def _keep_bot_files_in_workspace(module: Any) -> None:
    """The harness reads ``.env`` from, and writes its session index to, the turn's folder."""
    index_path = module.session_index_path
    load_dotenv = module.load_dotenv_path

    def project_turn(folder: Any) -> ManagedTurn | None:
        turn = _TURN.get()
        return turn if turn and turn.project_dir and str(folder) == turn.project_dir else None

    def session_index_path(cwd: Any) -> Path:
        turn = project_turn(cwd)
        if turn is None:
            return Path(index_path(cwd))
        # One index per folder: an ACP session only resumes in the folder it was opened in.
        digest = hashlib.sha256(str(cwd).encode("utf-8")).hexdigest()[:16]
        return Path(index_path(turn.workspace_dir)).with_name(f"acp-sessions-{digest}.json")

    def load_dotenv_path(path: Any) -> dict[str, str]:
        turn = project_turn(os.path.dirname(path)) if path is not None else None
        if turn is not None:
            path = os.path.join(turn.workspace_dir, ".env")
        return dict(load_dotenv(path))

    module.session_index_path = session_index_path
    module.load_dotenv_path = load_dotenv_path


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
    from octop_harness.acp import service as service_module
    from octop_harness.acp.service import ACPService

    if getattr(ACPService, "_octop_turn_outcome", False):
        return
    run_turn = ACPService.run_turn
    resume_permission = ACPService.resume_permission

    @functools.wraps(run_turn)
    async def guarded_run(self: Any, **kwargs: Any) -> dict[str, Any]:
        turn = _TURN.get()
        try:
            if turn is not None:
                kwargs = await _enter_folder(self, turn, kwargs)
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

    _keep_bot_files_in_workspace(service_module)

    _ask_about_paths_outside_folder()
    ACPService.run_turn = guarded_run  # type: ignore[method-assign]
    ACPService.resume_permission = guarded_resume  # type: ignore[method-assign]
    ACPService._octop_turn_outcome = True  # type: ignore[attr-defined]

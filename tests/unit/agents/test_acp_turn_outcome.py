"""A managed turn fails with a localized error and never ends in silence."""

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from octop_harness.acp.client import ACPHostedClient
from octop_harness.acp.models import ACPRunnerConfig
from octop_harness.acp.service import ACPService

from octop.i18n import tr
from octop.infra.agents.acp.turn_outcome import ManagedTurn, managed_turn_scope
from octop.infra.errors import ErrorCode, OctopError


class RequestError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def _service(**methods: Any) -> ACPService:
    service = ACPService.__new__(ACPService)
    for name, method in methods.items():
        setattr(service, name, method)
    return service


async def _run(service: ACPService) -> dict[str, Any]:
    async def ignore(_payload: dict[str, Any], _last: bool) -> None: ...

    return await service.run_turn(
        thread_id="t", runner="codex", prompt_blocks=[], cwd="/", on_message=ignore
    )


def _failing(exc: Exception) -> ACPService:
    async def connect(**_kwargs: Any) -> None:
        raise exc

    async def no_session(*_args: Any) -> None: ...

    return _service(_get_or_create_session=connect, get_session=no_session)


@pytest.mark.parametrize(
    ("runner", "failure", "code"),
    [
        (
            "codex",
            RequestError(-32000, "Authentication required"),
            ErrorCode.ACP_LOGIN_REQUIRED,
        ),
        ("my-agent", RuntimeError("Please log in first"), ErrorCode.ACP_SIGN_IN_REQUIRED),
        ("codex", FileNotFoundError("codex"), ErrorCode.ACP_AGENT_MISSING),
        ("codex", RuntimeError("Internal error"), ErrorCode.ACP_AGENT_FAILED),
    ],
)
async def test_failure_becomes_a_localized_error(runner, failure, code):
    turn = ManagedTurn(name="Helper", runner=runner, locale="zh")
    with managed_turn_scope(turn):
        assert (await _run(_failing(failure)))["status"] == "failed"
    with pytest.raises(OctopError) as raised:
        turn.raise_failure()
    assert raised.value.code == code
    message = raised.value.to_envelope(locale="zh")["error"]["message"]
    assert "Helper" in message
    assert "{" not in message


async def test_calls_outside_a_managed_turn_still_raise():
    with managed_turn_scope(ManagedTurn(name="Helper", runner="codex", locale="zh")):
        pass
    with pytest.raises(FileNotFoundError):
        await _run(_failing(FileNotFoundError("codex")))


async def _answer(option_id: str, *, reply: str = "") -> list[str]:
    heard: list[str] = []
    handlers: list[Any] = []
    client = SimpleNamespace(
        pending_permission=SimpleNamespace(
            options=[
                {"optionId": "yes", "kind": "allow_once"},
                {"optionId": "no", "kind": "reject_once"},
            ]
        ),
        resume_prompt=handlers.append,
        resolve_permission=lambda _option: None,
    )
    running = asyncio.get_running_loop().create_future()
    conversation = SimpleNamespace(client=client, prompt_task=running, turn_lock=asyncio.Lock())

    async def find(_session_id: str) -> Any:
        return conversation

    async def outcome(**_kwargs: Any) -> dict[str, Any]:
        if reply:
            await handlers[0]({"type": "text_delta", "text": reply}, False)
        return {"status": "completed", "event": None}

    async def listen(payload: dict[str, Any], _last: bool) -> None:
        heard.append(payload["text"])

    service = _service(_find_session_by_acp_id=find, _wait_for_prompt_outcome=outcome)
    with managed_turn_scope(ManagedTurn(name="Helper", runner="codex", locale="zh")):
        await service.resume_permission(acp_session_id="s", option_id=option_id, on_message=listen)
    return heard


async def test_silent_stop_after_a_rejection_gets_a_closing_line():
    assert await _answer("no") == [tr("agents.acp_rejected", "zh")]


async def test_agents_that_answer_keep_their_own_words():
    assert await _answer("no", reply="好的，不删了") == ["好的，不删了"]
    assert await _answer("yes") == []


async def _request(client: ACPHostedClient, tool_call: dict[str, Any]) -> str:
    """``asked`` when the request waits for the person, else how it was settled."""

    async def ignore(_payload: dict[str, Any], _last: bool) -> None: ...

    client.start_prompt(ignore)
    options = [
        {"optionId": "yes", "kind": "allow_once"},
        {"optionId": "no", "kind": "reject_once"},
    ]
    request = asyncio.create_task(client.request_permission(options, "s", tool_call))
    waiting = asyncio.create_task(client.wait_for_permission_request())
    done, _ = await asyncio.wait({request, waiting}, return_when=asyncio.FIRST_COMPLETED, timeout=5)
    if request in done:
        waiting.cancel()
        return str(request.result().outcome.outcome)
    client.resolve_permission("yes")
    await request
    return "asked"


async def test_a_managed_turn_asks_before_leaving_its_folder(tmp_path):
    folder, outside = tmp_path / "project", {"locations": [{"path": str(tmp_path / "other.txt")}]}
    folder.mkdir()
    client = ACPHostedClient(
        runner_name="claude_code", runner_config=ACPRunnerConfig(command="x"), cwd=str(folder)
    )
    with managed_turn_scope(ManagedTurn(name="Helper", runner="claude_code", locale="zh")):
        client.update_cwd(str(folder))
    assert await _request(client, outside) == "asked"
    assert await _request(client, {"rawInput": {"command": "sudo rm -rf /x"}}) == "cancelled"

    # Nobody is there to answer in an unattended turn, and a delegated run is answered by a model.
    client.set_permission_mode("yolo")
    assert await _request(client, outside) == "cancelled"
    client.set_permission_mode("ask")
    client.update_cwd(str(folder))
    assert await _request(client, outside) == "cancelled"

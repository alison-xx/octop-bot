"""A real ACP agent process runs in the project folder; the Bot's files stay in its workspace."""

import sys
from pathlib import Path
from typing import Any

from octop_harness.acp.models import ACPConfig, ACPRunnerConfig
from octop_harness.acp.service import ACPService

from octop.infra.agents.acp.turn_outcome import ManagedTurn, managed_turn_scope

AGENT = """
import asyncio, os, uuid, acp
from acp.schema import AgentMessageChunk, TextContentBlock

class Agent(acp.Agent):
    def on_connect(self, conn):
        self.conn = conn

    async def initialize(self, protocol_version, **_):
        return acp.InitializeResponse(protocol_version=protocol_version)

    async def new_session(self, cwd, **_):
        self.cwd = cwd
        return acp.NewSessionResponse(session_id=uuid.uuid4().hex)

    async def prompt(self, session_id, **_):
        text = "|".join([os.getcwd(), self.cwd, os.environ.get("WHERE", ""), str(os.getpid())])
        chunk = AgentMessageChunk(
            session_update="agent_message_chunk", content=TextContentBlock(type="text", text=text)
        )
        await self.conn.session_update(session_id=session_id, update=chunk)
        return acp.PromptResponse(stop_reason="end_turn")

asyncio.run(acp.run_agent(Agent()))
"""


async def test_agent_moves_between_its_workspace_and_the_project(tmp_path: Path) -> None:
    script = tmp_path / "agent.py"
    script.write_text(AGENT, encoding="utf-8")
    workspace, project = tmp_path / "bot", tmp_path / "project"
    for folder in (workspace, project):
        folder.mkdir()
        (folder / ".env").write_text(f"WHERE={folder.name}\n", encoding="utf-8")
    runner = ACPRunnerConfig(command=sys.executable, args=[str(script)], enabled=True)
    service = ACPService(config=ACPConfig(runners={"fake": runner}))

    async def ask(project_dir: Path | None) -> list[str]:
        said: list[str] = []

        async def listen(payload: dict[str, Any], _last: bool) -> None:
            if payload.get("type") == "text_delta":
                said.append(str(payload["text"]))

        turn = ManagedTurn(
            name="Bot",
            runner="fake",
            locale="en",
            project_dir=str(project_dir) if project_dir else None,
        )
        with managed_turn_scope(turn):
            await service.run_turn(
                thread_id="t",
                runner="fake",
                prompt_blocks=[{"type": "text", "text": "hi"}],
                cwd=str(workspace),
                on_message=listen,
            )
        turn.raise_failure()
        process_cwd, session_cwd, env, pid = "".join(said).split("|")
        assert Path(process_cwd).samefile(session_cwd)
        assert env == "bot"
        return [Path(session_cwd).name, pid]

    try:
        own, first = await ask(None)
        there, second = await ask(project)
        again, third = await ask(project)
        back, fourth = await ask(None)
    finally:
        await service.close_all_sessions()

    assert [own, there, again, back] == ["bot", "project", "project", "bot"]
    assert second == third
    assert len({first, second, fourth}) == 3
    assert [item.name for item in project.iterdir()] == [".env"]
    assert len(list((workspace / ".octop").glob("acp-sessions*.json"))) == 2

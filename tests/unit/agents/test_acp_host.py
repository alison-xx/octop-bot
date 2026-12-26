"""Host ACP probe / install status, without spawning a real CLI."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from tests.support.fakes import fake_bin_path

from octop.infra.agents.settings import acp_host


def test_windows_npx_runner_keeps_arguments_out_of_the_shell(tmp_path, monkeypatch):
    from octop.infra.agents.settings import acp

    shim = tmp_path / "npx.cmd"
    script = tmp_path / "node_modules" / "npm" / "bin" / "npx-cli.js"
    script.parent.mkdir(parents=True)
    script.touch()
    node = tmp_path / "node.exe"
    monkeypatch.setattr(acp.sys, "platform", "win32")
    monkeypatch.setattr(
        acp.shutil, "which", lambda name, path: str(shim if name == "npx" else node)
    )
    assert acp.host_runner_argv("npx", ["adapter with spaces", "x&y"], {}) == (
        str(node),
        [str(script), "adapter with spaces", "x&y"],
    )


@pytest.mark.asyncio
async def test_ready_when_handshake_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(acp_host, "_platform_key", lambda: "linux")
    monkeypatch.setattr(acp_host, "_which", lambda name, env: f"/bin/{name}")

    async def ok(command: str, args: list[str], env: dict[str, str]) -> tuple[bool, str]:
        assert command == "opencode"
        assert args == ["acp"]
        assert env
        return True, ""

    monkeypatch.setattr(acp_host, "_handshake", ok)
    result = await acp_host.acp_host_status(runner="opencode", locale="zh")
    assert result["status"] == "ready"
    assert result["acp_ok"] is True
    assert result["can_auto_install"] is False
    assert "无需再安装" in result["agent_prompt"]
    assert "opencode.ai/v2/install" in result["scripts"]["linux"]
    assert result["scripts"]["win32"].startswith("#")


@pytest.mark.asyncio
async def test_missing_binary_skips_handshake(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(acp_host, "_platform_key", lambda: "darwin")
    monkeypatch.setattr(acp_host, "_which", lambda name, env: None)
    monkeypatch.setattr(acp_host, "_shell_ok", lambda plat: True)

    async def boom(*_args: object, **_kwargs: object) -> tuple[bool, str]:
        raise AssertionError("handshake should not run")

    monkeypatch.setattr(acp_host, "_handshake", boom)
    result = await acp_host.acp_host_status(runner="kimi_code", locale="en")
    assert result["status"] == "missing"
    assert result["reason"] == "command_missing"
    assert result["can_auto_install"] is True
    assert "install.sh" in result["install_script"]
    assert "Install Kimi Code" in result["agent_prompt"]


@pytest.mark.asyncio
async def test_adapter_requires_agent_binary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(acp_host, "_platform_key", lambda: "linux")

    def which(name: str, env: dict[str, str]) -> str | None:
        _ = env
        return "/usr/bin/npx" if name == "npx" else None

    monkeypatch.setattr(acp_host, "_which", which)

    async def boom(*_args: object, **_kwargs: object) -> tuple[bool, str]:
        raise AssertionError("handshake should not run")

    monkeypatch.setattr(acp_host, "_handshake", boom)
    result = await acp_host.acp_host_status(runner="claude_code")
    assert result["status"] == "missing"
    assert result["reason"] == "agent_missing"
    assert "claude.ai/install.sh" in result["scripts"]["darwin"]


@pytest.mark.asyncio
async def test_handshake_failure_is_degraded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(acp_host, "_platform_key", lambda: "linux")
    monkeypatch.setattr(acp_host, "_which", lambda name, env: f"/bin/{name}")

    async def fail(*_args: object, **_kwargs: object) -> tuple[bool, str]:
        return False, "timed out waiting for ACP initialize"

    monkeypatch.setattr(acp_host, "_handshake", fail)
    result = await acp_host.acp_host_status(
        runner="custom",
        command="my-agent",
        args=["--acp"],
        locale="en",
    )
    assert result["status"] == "degraded"
    assert result["reason"] == "handshake_timeout"
    assert result["install_script"] == ""
    assert result["can_auto_install"] is False
    assert "my-agent" in result["agent_prompt"]


@pytest.mark.asyncio
async def test_install_then_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(acp_host, "_platform_key", lambda: "win32")
    monkeypatch.setattr(acp_host, "_shell_ok", lambda plat: True)
    present = {"ok": False}

    def which(name: str, env: dict[str, str]) -> str | None:
        _ = env
        if present["ok"] and name == "agent":
            return r"C:\agent.cmd"
        return None

    def install(script: str, plat: str) -> tuple[bool, str]:
        assert plat == "win32"
        assert "cursor.com/install?win32=true" in script
        present["ok"] = True
        return True, ""

    async def ok(command: str, args: list[str], env: dict[str, str]) -> tuple[bool, str]:
        assert command == "agent"
        assert args == ["--trust", "acp"]
        assert env
        return True, ""

    monkeypatch.setattr(acp_host, "_which", which)
    monkeypatch.setattr(acp_host, "_run_install", install)
    monkeypatch.setattr(acp_host, "_handshake", ok)
    result = await acp_host.acp_host_status(runner="cursor_cli", attempt_install=True, locale="zh")
    assert result["status"] == "installed"
    assert "irm" in result["scripts"]["win32"]


@pytest.mark.asyncio
async def test_ask_returns_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(acp_host, "_which", lambda name, env: f"/bin/{name}")

    async def answer(command: str, args: list[str], env: dict[str, str]) -> tuple[bool, str]:
        assert command == "opencode"
        assert args == ["acp"]
        assert env
        return True, "I am OpenCode."

    monkeypatch.setattr(acp_host, "_ask", answer)
    result = await acp_host.acp_host_ask(runner="opencode")
    assert result["ok"] is True
    assert result["prompt"] == "who are you?"
    assert result["text"] == "I am OpenCode."


@pytest.mark.asyncio
async def test_ask_skips_when_command_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(acp_host, "_which", lambda name, env: None)

    async def boom(*_args: object, **_kwargs: object) -> tuple[bool, str]:
        raise AssertionError("ask should not spawn")

    monkeypatch.setattr(acp_host, "_ask", boom)
    result = await acp_host.acp_host_ask(runner="kimi_code")
    assert result["ok"] is False
    assert result["reason"] == "command_missing"
    assert result["prompt"] == "who are you?"


@pytest.mark.asyncio
async def test_windows_opencode_skips_auto_install(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(acp_host, "_platform_key", lambda: "win32")
    monkeypatch.setattr(acp_host, "_which", lambda name, env: None)

    def install(*_args: object, **_kwargs: object) -> tuple[bool, str]:
        raise AssertionError("opencode has no Windows auto installer")

    monkeypatch.setattr(acp_host, "_run_install", install)
    result = await acp_host.acp_host_status(runner="opencode", attempt_install=True)
    assert result["status"] == "skipped"
    assert result["can_auto_install"] is False
    assert "WSL" in result["install_script"]


@pytest.mark.asyncio
async def test_qwen_code_launches_with_acp_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(acp_host, "_platform_key", lambda: "darwin")
    monkeypatch.setattr(acp_host, "_which", lambda name, env: f"/bin/{name}")

    async def ok(command: str, args: list[str], env: dict[str, str]) -> tuple[bool, str]:
        assert command == "qwen"
        assert args == ["--acp"]
        assert env
        return True, ""

    monkeypatch.setattr(acp_host, "_handshake", ok)
    result = await acp_host.acp_host_status(runner="qwen_code", locale="en")
    assert result["status"] == "ready"
    assert "npm install -g @qwen-code/qwen-code" in result["scripts"]["darwin"]


@pytest.mark.asyncio
async def test_antigravity_launches_with_acp_subcommand(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(acp_host, "_platform_key", lambda: "darwin")
    monkeypatch.setattr(acp_host, "_which", lambda name, env: f"/bin/{name}")

    async def ok(command: str, args: list[str], env: dict[str, str]) -> tuple[bool, str]:
        assert command == "agy"
        assert args == ["acp"]
        assert env
        return True, ""

    monkeypatch.setattr(acp_host, "_handshake", ok)
    result = await acp_host.acp_host_status(runner="antigravity", locale="en")
    assert result["status"] == "ready"
    assert result["docs_url"] == "https://antigravity.google/docs/install?tab=cli"
    assert (
        result["scripts"]["linux"] == "curl -fsSL https://antigravity.google/cli/install.sh | bash"
    )
    assert (
        result["scripts"]["darwin"] == "curl -fsSL https://antigravity.google/cli/install.sh | bash"
    )
    assert result["scripts"]["win32"] == "irm https://antigravity.google/cli/install.ps1 | iex"


@pytest.mark.asyncio
async def test_deepseek_harness_launches_with_acp_subcommand(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(acp_host, "_platform_key", lambda: "darwin")
    monkeypatch.setattr(acp_host, "_which", lambda name, env: f"/bin/{name}")

    async def ok(command: str, args: list[str], env: dict[str, str]) -> tuple[bool, str]:
        assert command == "dsh"
        assert args == ["acp"]
        assert env
        return True, ""

    monkeypatch.setattr(acp_host, "_handshake", ok)
    result = await acp_host.acp_host_status(runner="deepseek_harness", locale="en")
    assert result["status"] == "ready"
    assert (
        result["docs_url"]
        == "https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/acp/acp/README.md"
    )
    for plat in ("linux", "darwin", "win32"):
        assert "npm install -g @deepseek-ai/dsh@latest" in result["scripts"][plat]
        assert "dsh acp" in result["scripts"][plat]


def test_windows_agy_bin_is_on_the_probe_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agy_bin = tmp_path / "AppData" / "Local" / "agy" / "bin"
    agy_bin.mkdir(parents=True)
    monkeypatch.setattr(acp_host.Path, "home", classmethod(lambda cls: tmp_path))

    env = acp_host._host_env(None)
    assert str(agy_bin) in env["PATH"].split(os.pathsep)


def test_which_explicit_path_checks_safe_host_file(tmp_path: Path) -> None:
    binary = tmp_path / "my-acp"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    assert acp_host._which(str(binary), {}) == os.path.realpath(str(binary))
    assert acp_host._which(str(tmp_path / "missing"), {}) is None
    if os.name == "posix":
        assert acp_host._which("/etc/passwd", {}) is None


@pytest.mark.asyncio
async def test_detect_lists_installed_agents_by_their_own_cli(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # npx alone does not mean Claude Code or Codex is installed.
    installed = {"npx", "codex", "goose"}
    monkeypatch.setattr(
        acp_host, "_which", lambda name, env: fake_bin_path(name) if name in installed else None
    )
    found = await acp_host.acp_host_detect({"goose": {"enabled": True}})
    assert [(item["runner"], item["enabled"]) for item in found] == [
        ("codex", False),
        ("goose", True),
    ]


@pytest.mark.asyncio
async def test_connect_reports_login_and_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        acp_host, "_which", lambda name, env: None if name == "goose" else fake_bin_path(name)
    )

    async def connect(command: str, args: list[str], env: dict[str, str]) -> tuple[str, str]:
        return ("connected", "") if command == "opencode" else ("needs_login", "sign in")

    monkeypatch.setattr(acp_host, "_connect", connect)
    runners = {
        name: {"command": command, "args": [], "env": {}}
        for name, command in [("opencode", "opencode"), ("codex", "npx"), ("goose", "goose")]
    }
    results = await acp_host.acp_host_connect(
        runners, ["opencode", "codex", "goose", "codex", "no-such"]
    )
    assert [(item["runner"], item["status"]) for item in results] == [
        ("opencode", "connected"),
        ("codex", "needs_login"),
        ("goose", "failed"),
        ("no-such", "failed"),
    ]
    assert results[1]["login_command"] == "codex login"
    assert results[2]["detail"] == "command_missing"


_AGENT = """
import asyncio, sys
from acp import RequestError, run_agent
from acp.schema import InitializeResponse, NewSessionResponse

class Agent:
    def on_connect(self, conn): pass
    async def initialize(self, protocol_version, **kw):
        return InitializeResponse(protocol_version=protocol_version)
    async def new_session(self, cwd, **kw):
        if sys.argv[1] == "login":
            raise RequestError.auth_required()
        return NewSessionResponse(session_id="s")

asyncio.run(run_agent(Agent()))
"""


@pytest.mark.asyncio
@pytest.mark.parametrize(("mode", "status"), [("ok", "connected"), ("login", "needs_login")])
async def test_connect_opens_a_real_session(tmp_path: Path, mode: str, status: str) -> None:
    script = tmp_path / "agent.py"
    script.write_text(_AGENT, encoding="utf-8")
    result = await acp_host._connect(sys.executable, [str(script), mode], dict(os.environ))
    assert result[0] == status, result

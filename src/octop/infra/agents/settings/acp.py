"""User-scoped global ACP runner configuration (settings table)."""

from __future__ import annotations

import json
import logging
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from octop_harness.acp.models import ACPConfig, default_acp_runners

from octop.infra.db.repos.agents import AgentRepo, AgentRow
from octop.infra.db.repos.settings import SettingsRepo
from octop.infra.utils.host_dirs import assert_safe_host_file

logger = logging.getLogger(__name__)


_CURSOR_ACP_COMMANDS = {
    "agent",
    "agent.cmd",
    "agent.exe",
    "cursor-agent",
    "cursor-agent.cmd",
    "cursor-agent.exe",
}
# ``--yolo`` / ``-f`` also satisfy Cursor, but they skip command approval.
_CURSOR_TRUST_FLAGS = frozenset({"--trust", "--yolo", "-f", "--force"})


def cursor_acp_args(command: str, args: list[str]) -> list[str]:
    """Put Cursor's global ``--trust`` before the ``acp`` subcommand.

    ``agent acp`` refuses a workspace the CLI has not already trusted. The
    flag is read from the parent command, so it has to precede ``acp``.
    """
    if Path(command).name.lower() not in _CURSOR_ACP_COMMANDS:
        return args
    if any(flag in args for flag in _CURSOR_TRUST_FLAGS):
        return args
    try:
        index = args.index("acp")
    except ValueError:
        return args
    return [*args[:index], "--trust", *args[index:]]


def host_runner_argv(command: str, args: list[str], env: dict[str, str]) -> tuple[str, list[str]]:
    """Launch Windows npm's npx entry point directly with Node and no command shell."""
    if sys.platform != "win32":
        return command, args
    shim = shutil.which(command, path=env.get("PATH"))
    if Path(command).name.lower() not in {"npx", "npx.cmd"}:
        # CreateProcess does not try ``.cmd``, which is what npm installs.
        return shim or command, args
    if shim and Path(shim).suffix.lower() == ".cmd":
        root = Path(shim).parent
        candidate = root / "node_modules" / "npm" / "bin" / "npx-cli.js"
        node = shutil.which("node", path=env.get("PATH"))
        if node:
            try:
                script = assert_safe_host_file(
                    os.fspath(candidate),
                    restrict_to_root=os.fspath(root),
                )
            except ValueError:
                script = None
            if script:
                return node, [script, *args]
    return command, args


def host_cli_path(current: str) -> str:
    """``current`` followed by the directories CLIs install into on this host.

    An app opened from the Dock or a system service inherits a bare ``PATH``, so
    Homebrew, npm and nvm installs are invisible to it. Existing entries win.
    """
    home = Path.home()
    candidates = [
        home / ".npm-global" / "bin",
        home / ".bun" / "bin",
        home / ".volta" / "bin",
        home / ".cargo" / "bin",
    ]
    if sys.platform == "win32":
        candidates.append(home / "AppData" / "Roaming" / "npm")
    else:
        candidates += [Path("/opt/homebrew/bin"), Path("/usr/local/bin")]
        nvm = (home / ".nvm" / "versions" / "node").glob("v*/bin")
        candidates += sorted(nvm, key=_node_version, reverse=True)[:1]
    if sys.platform == "darwin":
        # CLIs shipped inside desktop apps, for users who never installed the CLI.
        for root in (Path("/Applications"), home / "Applications"):
            chatgpt = root / "ChatGPT.app" / "Contents" / "Resources"
            workbuddy = root / "WorkBuddy.app" / "Contents" / "Resources" / "app.asar.unpacked"
            candidates += [chatgpt / "codex-cli" / "bin", workbuddy / "cli" / "bin"]
    parts = [part for part in current.split(os.pathsep) if part]
    parts += [str(path) for path in candidates if str(path) not in parts and path.is_dir()]
    return os.pathsep.join(parts)


def _node_version(bin_dir: Path) -> tuple[int, ...]:
    return tuple(int(part) for part in bin_dir.parent.name[1:].split(".") if part.isdigit())


def runtime_acp_config(runners: dict[str, Any]) -> ACPConfig:
    config = ACPConfig.from_dict({"runners": runners})
    for runner in config.runners.values():
        runner.args = cursor_acp_args(runner.command, runner.args)
        if runner.enabled:
            # The same search path detection used, so what connected also starts.
            runner.env.setdefault("PATH", host_cli_path(os.environ.get("PATH", "")))
            runner.command, runner.args = host_runner_argv(runner.command, runner.args, runner.env)
    return config


_SETTINGS_PREFIX = "acp_runners:user:"
# Until octop-harness ships these builtins, merge Octop-side defaults. The first
# two replace harness defaults whose npm packages were renamed and get no updates.
_OCTOP_BUILTIN_RUNNERS: dict[str, dict[str, Any]] = {
    "claude_code": {
        "command": "npx",
        "args": ["-y", "@agentclientprotocol/claude-agent-acp"],
        "trusted": True,
        "tool_parse_mode": "update_detail",
    },
    "codex": {
        "command": "npx",
        "args": ["-y", "@agentclientprotocol/codex-acp"],
        "trusted": True,
        "tool_parse_mode": "call_detail",
    },
    "kimi_code": {
        "command": "kimi",
        "args": ["acp"],
        "trusted": True,
        "tool_parse_mode": "update_detail",
    },
    "cursor_cli": {
        "command": "agent",
        "args": ["--trust", "acp"],
        "trusted": True,
        "tool_parse_mode": "update_detail",
    },
    "pi": {
        "command": "npx",
        "args": ["-y", "pi-acp"],
        "trusted": True,
        "tool_parse_mode": "update_detail",
    },
    "antigravity": {
        "command": "agy",
        "args": ["acp"],
        "trusted": True,
        "tool_parse_mode": "update_detail",
    },
    "deepseek_harness": {
        "command": "dsh",
        "args": ["acp"],
        "trusted": True,
        "tool_parse_mode": "update_detail",
    },
    "gemini_cli": {
        "command": "gemini",
        "args": ["--acp"],
        "trusted": True,
        "tool_parse_mode": "update_detail",
    },
    "github_copilot": {
        "command": "copilot",
        "args": ["--acp"],
        "trusted": True,
        "tool_parse_mode": "update_detail",
    },
    "grok": {
        "command": "grok",
        "args": ["agent", "stdio"],
        "trusted": True,
        "tool_parse_mode": "update_detail",
    },
    "qoder": {
        "command": "qodercli",
        "args": ["--acp"],
        "trusted": True,
        "tool_parse_mode": "update_detail",
    },
    "kilo_code": {
        "command": "kilo",
        "args": ["acp"],
        "trusted": True,
        "tool_parse_mode": "update_detail",
    },
    "cline": {
        "command": "cline",
        "args": ["--acp"],
        "trusted": True,
        "tool_parse_mode": "update_detail",
    },
    "factory_droid": {
        "command": "droid",
        "args": ["exec", "--output-format", "acp"],
        "trusted": True,
        "tool_parse_mode": "update_detail",
    },
    "auggie": {
        "command": "auggie",
        "args": ["--acp"],
        "trusted": True,
        "tool_parse_mode": "update_detail",
    },
    "goose": {
        "command": "goose",
        "args": ["acp"],
        "trusted": True,
        "tool_parse_mode": "update_detail",
    },
    "devin": {
        "command": "devin",
        "args": ["acp"],
        "trusted": True,
        "tool_parse_mode": "update_detail",
    },
    "kiro": {
        "command": "kiro-cli",
        "args": ["acp"],
        "trusted": True,
        "tool_parse_mode": "update_detail",
    },
    "mistral_vibe": {
        "command": "vibe-acp",
        "args": [],
        "trusted": True,
        "tool_parse_mode": "update_detail",
    },
}
_RENAMED_PACKAGES = {
    "@zed-industries/claude-code-acp": "@agentclientprotocol/claude-agent-acp",
    "@zed-industries/claude-agent-acp": "@agentclientprotocol/claude-agent-acp",
    "@zed-industries/codex-acp": "@agentclientprotocol/codex-acp",
}
BUILTIN_RUNNER_IDS = frozenset(default_acp_runners()) | frozenset(_OCTOP_BUILTIN_RUNNERS)


def _settings_key(user_id: int) -> str:
    return f"{_SETTINGS_PREFIX}{user_id}"


class ACPSettingsStore:
    """Persist ACP runner definitions once per user; agents only store ``tool_enabled``."""

    def __init__(self, *, settings_repo: SettingsRepo, agents_repo: AgentRepo) -> None:
        self._settings = settings_repo
        self._agents = agents_repo

    def load_runners(self, user_id: int) -> dict[str, Any]:
        """Return merged runner dict (built-ins + saved overrides)."""
        raw = self._settings.get(_settings_key(user_id))
        if raw:
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                logger.warning("invalid acp_runners JSON for user %s; using defaults", user_id)
                data = {}
            if isinstance(data, dict):
                runners_raw = data.get("runners")
                if isinstance(runners_raw, dict):
                    return _runners_response(runners_raw)
                return _runners_response(data)

        migrated = self._migrate_legacy_from_agents(user_id)
        if migrated is not None:
            self._save_raw_runners(user_id, migrated)
            return _runners_response(migrated)

        return _runners_response({})

    def save_runners(self, user_id: int, runners: dict[str, Any]) -> dict[str, Any]:
        self._save_raw_runners(user_id, runners)
        return self.load_runners(user_id)

    def _save_raw_runners(self, user_id: int, runners: dict[str, Any]) -> None:
        self._settings.set(
            _settings_key(user_id), json.dumps({"runners": runners}, ensure_ascii=False)
        )

    def _migrate_legacy_from_agents(self, user_id: int) -> dict[str, Any] | None:
        best: dict[str, Any] | None = None
        best_score = -1
        touched: list[AgentRow] = []
        for row in self._agents.list_by_user(user_id):
            cfg = _parse_config_json(row.config_json)
            acp = cfg.get("acp")
            if not isinstance(acp, dict):
                continue
            legacy = acp.get("runners")
            if not isinstance(legacy, dict) or not legacy:
                continue
            touched.append(row)
            score = sum(1 for v in legacy.values() if isinstance(v, dict) and v.get("enabled"))
            if score > best_score or (score == best_score and len(legacy) > len(best or {})):
                best = legacy
                best_score = score
        if best is None:
            return None
        logger.info("migrated legacy per-agent ACP runners to global settings for user %s", user_id)
        self._strip_legacy_runners(touched)
        return best

    def _strip_legacy_runners(self, rows: list[AgentRow]) -> None:
        for row in rows:
            cfg = _parse_config_json(row.config_json)
            acp = cfg.get("acp")
            if not isinstance(acp, dict) or "runners" not in acp:
                continue
            slim = {k: v for k, v in acp.items() if k != "runners"}
            if slim:
                cfg["acp"] = slim
            else:
                cfg.pop("acp", None)
            self._agents.update_config(
                row.agent_id, config_json=json.dumps(cfg, ensure_ascii=False)
            )


def _runners_response(raw_runners: dict[str, Any]) -> dict[str, Any]:
    merged = ACPConfig.from_dict({"runners": {**_OCTOP_BUILTIN_RUNNERS, **raw_runners}})
    for runner in merged.runners.values():
        runner.args = [_RENAMED_PACKAGES.get(arg, arg) for arg in runner.args]
    return {name: runner.to_dict() for name, runner in merged.runners.items()}


def _parse_config_json(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}

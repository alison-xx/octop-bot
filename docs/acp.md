# ACP (Agent Client Protocol)

Octop integrates [ACP](https://agentclientprotocol.com/) in two directions:

| Direction | ACP server | ACP client | Typical use |
|-----------|------------|------------|-------------|
| **Inbound** | Octop (`octop acp`) | Zed, OpenCode, … | External IDE drives your Octop agent |
| **Outbound** | OpenCode, CodeBuddy, … | Octop (`acp_runner` tool) | Octop agent delegates coding tasks |

Both use **stdio** JSON-RPC today. Octop does not expose an HTTP ACP endpoint.

---

## Dashboard: outbound runners

Open **ACP** in the sidebar (`/acp`).

### What is global vs per-agent

| Setting | Scope | Stored in |
|---------|--------|-----------|
| Runner cards (command, args, enabled, …) | **Per user** — shared by all your agents | `settings` table (`acp_runners:user:{id}`) |
| **Enable acp_runner tool** toggle | **Per agent** | Agent `config_json.acp.tool_enabled` |

Legacy per-agent `config_json.acp.runners` is migrated to the user-global store on first load.

### Agents on this computer

The top of the page lists the built-in agents whose CLI is installed on the machine running Octop. **Connect all** starts each one, opens an ACP session, enables the ones that accept it, and creates a managed Bot for each. An agent that answers with ACP "authentication required" stays off and shows the command that signs in. Claude Code, OpenCode and Kilo Code open a session before checking the account, so a missing login there appears on the first message. After signing in, return to the window and the connection is retried. Built-in agents that are not installed are listed below with an install button. Launch commands, custom agents and the per-expert collaboration switch are under **Advanced**.

Detection also looks in Homebrew, npm, bun, Volta and nvm directories, because an app opened from the Dock does not inherit the shell `PATH`. On macOS it finds the CLIs inside ChatGPT.app (Codex) and WorkBuddy.app.

WorkBuddy uses the CodeBuddy CLI: Tencent documents `codebuddy --acp` as the WorkBuddy Code CLI's ACP command, so both share the `codebuddy` runner.

Octop Bot's hosted cloud does not offer this. The agents there would run on the shared server, not on your computer.

### Project folder (Octop Bot desktop)

A managed Bot works in its own workspace. In the Octop Bot desktop app its owner can also choose a **project folder** in the Bot's profile, and the agent then runs there.

- Only the desktop app's own local service accepts a folder. The hosted cloud, web/NAS and plain server builds refuse it.
- It applies to the owner's direct chats in the app. Groups, teams, messaging channels and other people's chats keep using the Bot's workspace.
- The Bot's permission does not change, and the default still asks first. Codex therefore starts in its `read-only` mode, which asks before each edit; `workspace-write` edits the folder without asking. Choosing a different folder resets approvals already given in the Bot's chats.
- The home folder, hidden folders in it, system folders, Octop's data and private Bots' folders are refused. The folder is checked again on every message; if it was moved, the message fails with an explanation.
- The ACP session index and `.env` stay in the Bot's workspace, so nothing is added to the project. In the project the agent reads that folder's instructions and skills, not the Bot's `AGENTS.md`.
- Clearing the choice or deleting the Bot leaves the folder as it is.

### Built-in runners

| ID | Command | Args |
|----|---------|------|
| `opencode` | `opencode` | `acp` |
| `codebuddy` | `codebuddy` | `--acp` |
| `claude_code` | `npx` | `-y`, `@agentclientprotocol/claude-agent-acp` |
| `codex` | `npx` | `-y`, `@agentclientprotocol/codex-acp` |
| `kimi_code` | `kimi` | `acp` |
| `cursor_cli` | `agent` | `--trust`, `acp` |
| `pi` | `npx` | `-y`, `pi-acp` |
| `qwen_code` | `qwen` | `--acp` |
| `antigravity` | `agy` | `acp` |
| `deepseek_harness` | `dsh` | `acp` |
| `gemini_cli` | `gemini` | `--acp` |
| `github_copilot` | `copilot` | `--acp` |
| `grok` | `grok` | `agent`, `stdio` |
| `qoder` | `qodercli` | `--acp` |
| `kilo_code` | `kilo` | `acp` |
| `cline` | `cline` | `--acp` |
| `factory_droid` | `droid` | `exec`, `--output-format`, `acp` |
| `auggie` | `auggie` | `--acp` |
| `goose` | `goose` | `acp` |
| `devin` | `devin` | `acp` |
| `kiro` | `kiro-cli` | `acp` |
| `mistral_vibe` | `vibe-acp` | — |

Install the CLI on the host where `octop run` executes, ensure it is on `PATH` (or set an absolute `command` in the runner drawer). Open a built-in runner to probe it: Octop checks the command, then starts it long enough to complete ACP `initialize` and closes the process. The same drawer offers three installs for the host operating system (Linux, macOS, or Windows): one-click when the official installer needs no password, a copyable manual command, and a prompt you can hand to an Octop agent.

| ID | macOS / Linux | Windows |
|----|---------------|---------|
| `opencode` | `curl -fsSL https://opencode.ai/v2/install \| bash` | no PowerShell installer; use WSL or the GitHub zip |
| `codebuddy` | `curl -fsSL https://www.codebuddy.cn/cli/install.sh \| bash` | `irm https://www.codebuddy.cn/cli/install.ps1 \| iex` |
| `claude_code` | `curl -fsSL https://claude.ai/install.sh \| bash` | `irm https://claude.ai/install.ps1 \| iex` |
| `codex` | `curl -fsSL https://chatgpt.com/codex/install.sh \| sh` | `irm https://chatgpt.com/codex/install.ps1 \| iex` |
| `kimi_code` | `curl -fsSL https://code.kimi.com/kimi-code/install.sh \| bash` | `irm https://code.kimi.com/kimi-code/install.ps1 \| iex` |
| `cursor_cli` | `curl https://cursor.com/install -fsS \| bash` | `irm 'https://cursor.com/install?win32=true' \| iex` |
| `pi` | `curl -fsSL https://pi.dev/install.sh \| sh` | `irm https://pi.dev/install.ps1 \| iex` |
| `qwen_code` | `npm install -g @qwen-code/qwen-code@latest` | `npm install -g @qwen-code/qwen-code@latest` |
| `antigravity` | `curl -fsSL https://antigravity.google/cli/install.sh \| bash` | `irm https://antigravity.google/cli/install.ps1 \| iex` |
| `deepseek_harness` | `npm install -g @deepseek-ai/dsh@latest` | `npm install -g @deepseek-ai/dsh@latest` |

Claude Code, Codex, and Pi still start over ACP with `npx`, so Node.js has to be on `PATH` as well as the CLI itself. Qwen Code installs with `npm` and requires Node.js 20+. DeepSeek Harness installs with `npm` and requires Node.js 24.9+; ACP starts with `dsh acp`.

Built-in runners cannot be deleted; turning one off keeps the ID. Custom runners can be added from **Add runner**, and a disabled custom ID can be added again to update and re-enable it.

### Enable delegation in chat

1. Configure and enable at least one runner on `/acp`.
2. Switch agent in the top bar and turn on **Enable acp_runner tool** for that agent.
3. In chat, ask the agent to use `acp_runner`, or let it delegate when appropriate.

### `acp_runner` tool workflow

```text
action=list              → enabled runners and session state
action=start             → new session: runner + message (+ optional cwd)
action=message           → continue session
action=respond           → answer [permission_required] with exact option id
action=status            → session open / waiting for permission
action=close             → end session
```

Example user message:

```text
Use acp_runner: action=start, runner=opencode, message=find the README in the workspace and summarize it.
```

Permission prompts from the external agent appear in chat; pick an option or instruct the agent to call `action=respond` with the option id.

After changing global runners, Octop reloads your agents automatically. Changing only `tool_enabled` reloads that agent.

---

## CLI: inbound — expose Octop as an ACP server

Let external clients (e.g. Zed) use an Octop agent as their coding agent:

```bash
octop acp --agent main
```

| Option | Description |
|--------|-------------|
| `--agent ID` | Agent to expose (default: CLI `default_agent` or first agent) |
| `--debug` | Log to stderr |

This starts a **standalone** `OctopServer` (reads `~/.octop`), boots the agent, and speaks ACP on stdin/stdout. It does **not** require `octop run` to be running; it is a separate process.

Pin the default agent for convenience:

```bash
octop user login --username you
# set default_agent in ~/.octop/cli_state.json, or:
octop --agent main acp
```

### Zed example

`~/.config/zed/settings.json`:

```json
{
  "agent_servers": {
    "Octop": {
      "command": "octop",
      "args": ["acp", "--agent", "main"],
      "env": {}
    }
  }
}
```

From a dev checkout:

```json
{
  "agent_servers": {
    "Octop": {
      "command": "uv",
      "args": ["run", "octop", "acp", "--agent", "main"],
      "env": {}
    }
  }
}
```

Create an agent thread in Zed and prompt as usual. Sessions map to `thread_id`; the agent workspace remains under `~/.octop/agents/<agent_id>/`.

---

## HTTP API

Interactive docs: `/api/docs` (tag **agents**).

### Global runners (current user)

| Method | Path | Body |
|--------|------|------|
| `GET` | `/api/acp` | — |
| `PUT` | `/api/acp` | `{ "runners": { "<id>": { … } } }` |
| `POST` | `/api/acp/detect` | — |
| `POST` | `/api/acp/connect` | `{ "runners": ["codex", …] }` |
| `GET` | `/api/acp/{runner_name}` | — |
| `PUT` | `/api/acp/{runner_name}` | runner object |
| `DELETE` | `/api/acp/{runner_name}` | custom runners only |

### Per-agent tool toggle

| Method | Path | Body |
|--------|------|------|
| `GET` | `/api/agents/{agent_id}/acp` | returns global `runners` + agent `tool_enabled` |
| `PUT` | `/api/agents/{agent_id}/acp` | `{ "tool_enabled": bool, "runners": …? }` — `runners` optional, updates global |
| `PUT` | `/api/agents/{agent_id}/acp/tool` | `{ "tool_enabled": bool }` only |

Runner shape:

```json
{
  "enabled": true,
  "command": "opencode",
  "args": ["acp"],
  "env": {},
  "trusted": true,
  "tool_parse_mode": "update_detail",
  "stdio_buffer_limit_bytes": 52428800
}
```

---

## Prerequisites

- **octop-harness `[acp]` extra** — pulls in `agent-client-protocol` (included in the Octop wheel dependency on octop-harness).
- **Outbound:** install external CLIs (`opencode`, `codebuddy`, …) on the machine running `octop run`.
- **Inbound:** agent must start successfully (provider + model configured).

---

## Troubleshooting

| Symptom | Likely cause |
|---------|----------------|
| Runner missing on some agents | Upgrade to user-global runners; open `/acp` once or `GET /api/acp` to trigger migration |
| `acp_runner` lists runner but start fails with “Unknown runner” | Restart `octop run` after adding a custom runner (ACP service cache is process-wide) |
| External runner returns no text | Check CLI auth/quota (e.g. `codebuddy auth status`) |
| `octop acp` fails immediately | Agent not running or invalid `--agent`; create/start agent in dashboard first |
| Command not found | Use absolute path in runner `command` if `PATH` for the server process differs from your shell |
| Kimi Code fails to start | Install [kimi-code](https://github.com/MoonshotAI/kimi-code) and run `kimi` login on the host |
| Cursor CLI fails to start | Install Cursor CLI; run `agent login` or set `CURSOR_API_KEY` |
| Pi runner fails to start | Requires Node.js for `npx -y pi-acp`; ensure network access for first npm fetch |
| Qwen Code fails to start | Requires Node.js 20+ for `npm install -g @qwen-code/qwen-code`; configure qwen auth on the host |
| Antigravity fails to start | Install the [Antigravity CLI](https://antigravity.google/docs/install?tab=cli) and sign in with `agy` on the host |
| DeepSeek Harness fails to start | Install `@deepseek-ai/dsh` (Node.js 24.9+) and configure a DeepSeek API key and model in the `acp` profile |

---

## Related

- Dashboard: `/acp`
- CLI: `octop acp --help`
- OpenAPI: `/api/docs`
- Harness implementation: `octop-harness` → `octop_harness.acp` (server + `acp_runner` tool)

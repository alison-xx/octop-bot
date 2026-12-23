import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { LocalAgentsPanel } from "./LocalAgentsPanel";

const api = vi.hoisted(() => ({
  detect: vi.fn(),
  connect: vi.fn(),
  template: vi.fn(),
  create: vi.fn(),
}));

vi.mock("react-i18next", () => {
  const t = (key: string, values?: Record<string, unknown>) =>
    values?.command ? `${key}:${values.command}` : key;
  return { useTranslation: () => ({ t }) };
});
vi.mock("../../../../api/modules/acp", () => ({
  acpApi: { detect: api.detect, connect: api.connect },
}));
vi.mock("../../../../api/modules/managedAgents", () => ({
  managedAgentsApi: { template: api.template, create: api.create },
  managedWorkspaceDir: (home: string, id: string) => `${home}/${id}`,
  mintAgentId: () => "NEW",
}));
vi.mock("../../../../context/AgentContext", () => ({
  useAgent: () => ({
    agents: [
      {
        agent_id: "A1",
        name: "acp.runner_claude_code",
        kind: "managed",
        config: { managed_runner: "opencode" },
      },
    ],
    refresh: vi.fn().mockResolvedValue(undefined),
  }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  api.template.mockResolvedValue({ home: "/home/me" });
  api.create.mockResolvedValue({});
});

it("connects every detected agent and creates the Bots that are missing", async () => {
  api.detect.mockResolvedValue({
    agents: [
      { runner: "opencode", path: "/bin/opencode", enabled: true },
      { runner: "claude_code", path: "/bin/claude", enabled: false },
      { runner: "codex", path: "/bin/codex", enabled: false },
    ],
  });
  api.connect.mockResolvedValue({
    results: [
      {
        runner: "claude_code",
        status: "connected",
        detail: "",
        login_command: "",
      },
      {
        runner: "codex",
        status: "needs_login",
        detail: "",
        login_command: "codex login",
      },
    ],
  });
  const onConnected = vi.fn().mockResolvedValue(undefined);
  render(
    <MemoryRouter>
      <LocalAgentsPanel onConnected={onConnected} />
    </MemoryRouter>,
  );

  fireEvent.click(
    await screen.findByRole("button", { name: "acp.local.connectAll" }),
  );

  await screen.findByText("acp.local.loginHint:codex login");
  await waitFor(() => expect(api.create).toHaveBeenCalledTimes(1));
  // OpenCode is connected and has its Bot already.
  expect(api.connect).toHaveBeenCalledWith(["claude_code", "codex"]);
  expect(api.create).toHaveBeenCalledWith({
    name: "acp.runner_claude_code 2",
    runner: "claude_code",
    agent_id: "NEW",
    workspace_dir: "/home/me/NEW",
  });
  expect(onConnected).toHaveBeenCalled();
});

it("says so when nothing is installed", async () => {
  api.detect.mockResolvedValue({ agents: [] });
  render(
    <MemoryRouter>
      <LocalAgentsPanel onConnected={vi.fn()} />
    </MemoryRouter>,
  );
  expect(await screen.findByText("acp.local.none")).toBeTruthy();
  expect(
    screen.queryByRole("button", { name: "acp.local.connectAll" }),
  ).toBeNull();
});

it("retries an agent that needed a login when the window gets focus again", async () => {
  api.detect.mockResolvedValue({
    agents: [{ runner: "codex", path: "/bin/codex", enabled: false }],
  });
  const reply = (status: string) => ({
    results: [
      { runner: "codex", status, detail: "", login_command: "codex login" },
    ],
  });
  api.connect.mockResolvedValueOnce(reply("needs_login"));
  const onDetected = vi.fn();
  render(
    <MemoryRouter>
      <LocalAgentsPanel
        onConnected={vi.fn().mockResolvedValue(undefined)}
        onDetected={onDetected}
      />
    </MemoryRouter>,
  );
  const button = await screen.findByRole("button", {
    name: "acp.local.connect",
  });
  expect(onDetected).toHaveBeenCalledWith(["codex"]);
  fireEvent.focus(window);
  expect(api.connect).not.toHaveBeenCalled();

  fireEvent.click(button);
  await screen.findByText("acp.local.loginHint:codex login");
  api.connect.mockResolvedValueOnce(reply("connected"));
  const now = vi.spyOn(Date, "now").mockReturnValue(Date.now() + 60_000);
  fireEvent.focus(window);
  await screen.findByText("acp.local.connected");
  expect(api.connect).toHaveBeenCalledTimes(2);
  now.mockRestore();
});

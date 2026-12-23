import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import type { WorkspaceBot } from "../../api/modules/octopBot";
import type { OctopAgent } from "../../context/AgentContext";
import { runnerIcon } from "../Agent/ACP/constants";
import { BotCharacter } from "./BotCharacter";
import ManagedAgentBlock from "./ManagedAgentBlock";

const setConfig = vi.hoisted(() => vi.fn());
vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t, i18n: { language: "zh" } }) };
});
vi.mock("../../api/modules/octopAgents", () => ({
  octopAgentsApi: { setConfig },
}));
vi.mock("../../context/AgentContext", () => ({
  useAgent: () => ({ refresh: vi.fn().mockResolvedValue(undefined) }),
}));
vi.mock("../../hooks/useAuthImageSrc", () => ({
  useAuthImageSrc: (url: string) => ({ src: url }),
}));
vi.mock("../../hooks/useAcpSessionModes", () => ({
  useAcpSessionModes: () => [
    { id: "default", name_zh: "默认", hint_zh: "" },
    { id: "bypassPermissions", name_zh: "YOLO", hint_zh: "" },
  ],
}));

beforeEach(() => vi.clearAllMocks());

it("saves the default permission without dropping the rest of the config", async () => {
  const config = {
    managed_runner: "claude_code",
    managed_permission_mode: "ask",
    workspace_dir: "/home/me/work",
  };
  render(
    <ManagedAgentBlock
      agent={
        { agent_id: "A1", is_owner: true, config } as unknown as OctopAgent
      }
    />,
  );
  expect(screen.getByText("acp.runner_claude_code")).toBeTruthy();
  expect(screen.getByText("/home/me/work")).toBeTruthy();

  fireEvent.mouseDown(screen.getByRole("combobox"));
  fireEvent.click(await screen.findByText("YOLO"));
  await waitFor(() =>
    expect(setConfig).toHaveBeenCalledWith("A1", {
      ...config,
      managed_session_mode: "bypassPermissions",
      managed_permission_mode: "yolo",
    }),
  );
});

it("shows the agent's logo until the Bot has its own photo", () => {
  const bot: WorkspaceBot = {
    agent_id: "A1",
    name: "Codex",
    is_main: false,
    is_private: false,
    runner: "codex",
    avatar: { shape: "orb", color: "blue", source: "character" },
  };
  const { container, rerender } = render(<BotCharacter bot={bot} />);
  expect(container.querySelector("img")).toHaveAttribute(
    "src",
    runnerIcon("codex"),
  );
  rerender(
    <BotCharacter
      bot={{
        ...bot,
        runner: null,
        icon_url: "/me.png",
        avatar: { shape: "orb", color: "blue", source: "photo" },
      }}
    />,
  );
  expect(container.querySelector("img")).toHaveAttribute("src", "/me.png");
});

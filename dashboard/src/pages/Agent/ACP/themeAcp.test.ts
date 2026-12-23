import { beforeEach, expect, it, vi } from "vitest";
import { askSessionMode, themeConnect, themeDetect } from "./themeAcp";

const api = vi.hoisted(() => ({
  getGlobalRunners: vi.fn(),
  probeHost: vi.fn(),
  updateRunner: vi.fn(),
  sessionModes: vi.fn(),
}));
vi.mock("../../../api/modules/acp", () => ({ acpApi: api }));

const runner = (command: string, enabled = false) => ({
  command,
  args: ["acp"],
  env: {},
  enabled,
});

beforeEach(() => {
  vi.clearAllMocks();
  api.getGlobalRunners.mockResolvedValue({
    runners: {
      opencode: runner("opencode", true),
      codex: runner("npx"),
      pi: runner("npx"),
      mine: runner("mine"),
    },
  });
  api.probeHost.mockImplementation(({ runner: name, command }) =>
    Promise.resolve({
      command,
      binary_found: name !== "pi",
      acp_ok: name === "codex",
      reason: "handshake_failed",
      detail: "",
    }),
  );
});

it("lists installed built-in agents and leaves connected ones alone", async () => {
  expect(await themeDetect()).toEqual([
    { runner: "opencode", path: "opencode acp", enabled: true },
    { runner: "codex", path: "npx acp", enabled: false },
  ]);
  expect(api.probeHost.mock.calls.map(([body]) => body.runner)).toEqual([
    "codex",
    "pi",
  ]);
});

it("enables only the agents that answer", async () => {
  const results = await themeConnect(["codex", "pi"]);
  expect(results.map(({ status, detail }) => [status, detail])).toEqual([
    ["connected", ""],
    ["failed", "handshake_failed"],
  ]);
  expect(api.updateRunner.mock.calls).toEqual([["codex", runner("npx", true)]]);
});

it("starts new Bots in the mode that asks", async () => {
  api.sessionModes.mockResolvedValueOnce({ modes: [{ id: "default" }] });
  api.sessionModes.mockResolvedValueOnce({ modes: [] });
  expect(await askSessionMode("codex")).toBe("read-only");
  expect(await askSessionMode("claude_code")).toBe("default");
  expect(await askSessionMode("cline")).toBeUndefined();
});

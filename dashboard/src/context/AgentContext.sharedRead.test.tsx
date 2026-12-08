import { act, render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AgentProvider, useAgent } from "./AgentContext";

const api = vi.hoisted(() => ({ list: vi.fn() }));
vi.mock("../api/modules/agent", () => ({ agentApi: api }));
vi.mock("../hooks/useCurrentUser", () => ({ useCurrentUser: () => null }));

let current: ReturnType<typeof useAgent> | null = null;
function Probe() {
  current = useAgent();
  return null;
}

const agent = (agent_id: string) => ({
  agent_id,
  name: agent_id,
  status: "running",
});

describe("AgentProvider", () => {
  it("lets refreshes during a read share one later read", async () => {
    const releases: Array<(value: unknown[]) => void> = [];
    api.list.mockImplementation(
      () => new Promise((resolve) => releases.push(resolve)),
    );
    render(
      <AgentProvider>
        <Probe />
      </AgentProvider>,
    );
    expect(api.list).toHaveBeenCalledTimes(1);

    // A change lands while the mount read is on its way; the refreshes that
    // follow must not settle for that older read.
    let refreshed = Promise.resolve();
    await act(async () => {
      void current!.refresh({ silent: true });
      void current!.refresh({ silent: true, force: true });
      refreshed = current!.refresh({ silent: true });
    });
    expect(api.list).toHaveBeenCalledTimes(1);

    await act(async () => releases[0]([agent("old")]));
    expect(api.list).toHaveBeenCalledTimes(2);

    await act(async () => {
      releases[1]([agent("old"), agent("created")]);
      await refreshed;
    });
    expect(api.list).toHaveBeenCalledTimes(2);
    expect(current!.agents.map((a) => a.agent_id)).toEqual(["old", "created"]);
  });
});

import { act, render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AgentProvider, useAgent } from "./AgentContext";

const api = vi.hoisted(() => ({ list: vi.fn() }));
vi.mock("../api/modules/agent", () => ({ agentApi: api }));
vi.mock("../hooks/useCurrentUser", () => ({ useCurrentUser: () => null }));

let refresh: ReturnType<typeof useAgent>["refresh"] = async () => undefined;
function Probe() {
  refresh = useAgent().refresh;
  return null;
}

describe("AgentProvider", () => {
  it("shares a list read already on its way and reads anew when forced", async () => {
    let release: (value: unknown[]) => void = () => undefined;
    api.list.mockImplementation(
      () => new Promise((resolve) => (release = resolve)),
    );
    render(
      <AgentProvider>
        <Probe />
      </AgentProvider>,
    );
    expect(api.list).toHaveBeenCalledTimes(1);
    await act(async () => {
      void refresh({ silent: true });
      void refresh({ silent: true });
    });
    expect(api.list).toHaveBeenCalledTimes(1);
    await act(async () => {
      void refresh({ silent: true, force: true });
    });
    expect(api.list).toHaveBeenCalledTimes(2);
    await act(async () => release([]));
  });
});

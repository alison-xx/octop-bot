import { afterEach, describe, expect, it, vi } from "vitest";
import * as requestModule from "../request";
import { saveThemeLayout, themeWorkspace } from "./themeWorkspace";

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("themeWorkspace", () => {
  it("builds the workspace from the user's experts, led by Chief", async () => {
    vi.spyOn(requestModule, "request").mockResolvedValue([
      { agent_id: "a1", name: "Writer", state: "running" },
      { agent_id: "a2", name: "Chief", state: "starting" },
      { agent_id: "t1", name: "Team", kind: "team", state: "running" },
    ]);
    const workspace = await themeWorkspace();
    expect(requestModule.request).toHaveBeenCalledWith("/agents");
    expect(workspace.chief_id).toBe("a2");
    expect(workspace.groups).toEqual([]);
    expect(workspace.bots.map((bot) => bot.agent_id)).toEqual(["a1", "a2"]);
    expect(workspace.bots[1]).toMatchObject({
      is_main: true,
      preparing: true,
      computer: "local",
      can_join_group: false,
    });
  });

  it("falls back to the first expert and keeps the layout in this browser", async () => {
    vi.spyOn(requestModule, "request").mockResolvedValue([
      { agent_id: "a1", name: "Writer" },
    ]);
    const saved = saveThemeLayout({
      revision: 0,
      sections: [],
      pinned: ["a1"],
    });
    expect(saved.revision).toBe(1);
    // A stale revision gets the current layout back, unchanged.
    expect(saveThemeLayout({ revision: 0, sections: [], pinned: [] })).toEqual(
      saved,
    );
    const workspace = await themeWorkspace();
    expect(workspace.chief_id).toBe("a1");
    expect(workspace.pinned).toEqual(["a1"]);
    expect(workspace.revision).toBe(1);
  });
});

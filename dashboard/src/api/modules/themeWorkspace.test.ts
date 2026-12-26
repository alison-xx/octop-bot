import { afterEach, describe, expect, it, vi } from "vitest";
import * as requestModule from "../request";
import {
  createThemeGroup,
  defaultLook,
  deleteThemeGroup,
  saveThemeLayout,
  setThemeLook,
  themeWorkspace,
  updateThemeGroup,
} from "./themeWorkspace";

/** A stock Octop server: experts at /agents, teams at /teams. */
function serve(agents: unknown[], teams: unknown[] = []) {
  return vi
    .spyOn(requestModule, "request")
    .mockImplementation(async (path) => (path === "/teams" ? teams : agents));
}

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("themeWorkspace", () => {
  it("builds the workspace from the user's experts, led by Chief", async () => {
    serve(
      [
        { agent_id: "a1", name: "Writer", state: "running" },
        { agent_id: "a2", name: "Chief", state: "starting" },
        { agent_id: "t1", name: "Team", kind: "team", state: "running" },
      ],
      [
        {
          team_id: "t1",
          name: "Team",
          member_ids: ["a1", "gone"],
          is_owner: false,
        },
      ],
    );
    const workspace = await themeWorkspace();
    expect(requestModule.request).toHaveBeenCalledWith("/agents");
    expect(requestModule.request).toHaveBeenCalledWith("/teams");
    expect(workspace.chief_id).toBe("a2");
    // Octop's teams are the group chats; a team is not also a Bot.
    expect(workspace.groups).toEqual([
      {
        group_id: "t1",
        name: "Team",
        admin_id: "",
        member_ids: ["a1"],
        reply_mode: "admin_first",
        is_owner: false,
      },
    ]);
    expect(workspace.bots.map((bot) => bot.agent_id)).toEqual(["a1", "a2"]);
    expect(workspace.bots[1]).toMatchObject({
      is_main: true,
      preparing: true,
      computer: "local",
      can_join_group: true,
    });
  });

  it("creates a Chief when the user has no experts", async () => {
    const chief = { agent_id: "c1", name: "Chief", state: "unknown" };
    vi.spyOn(requestModule, "request").mockImplementation(
      async (path, init) => {
        if (path === "/teams") return [];
        return init?.method === "POST" ? chief : [];
      },
    );
    const workspace = await themeWorkspace();
    expect(requestModule.request).toHaveBeenCalledWith("/agents", {
      method: "POST",
      body: JSON.stringify({ name: "Chief" }),
    });
    expect(workspace.chief_id).toBe("c1");
    expect(workspace.bots).toHaveLength(1);
    expect(workspace.bots[0]).toMatchObject({ agent_id: "c1", is_main: true });
  });

  it("falls back to the first expert and keeps the layout in this browser", async () => {
    serve([{ agent_id: "a1", name: "Writer" }]);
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

  it("draws the server's default characters instead of Octop's placeholder", async () => {
    serve([
      {
        agent_id: "QKDC6Q",
        name: "Chief",
        icon_url: "/experts/avatars/default.svg",
      },
      {
        agent_id: "A1B2C3",
        name: "Helper",
        icon_url: "/experts/avatars/default.svg",
      },
      { agent_id: "ZZZZZZ", name: "Bob", color: "cobalt" },
      { agent_id: "P1", name: "Ada", icon_url: "/experts/avatars/ada.png" },
    ]);
    const [chief, helper, bob, ada] = (await themeWorkspace()).bots;
    expect(chief).toMatchObject({
      avatar: { shape: "octop", color: "rose", source: "character" },
      icon_url: null,
    });
    expect(helper.avatar).toEqual({
      shape: "orb",
      color: "red",
      source: "character",
    });
    // A palette color the expert already has wins over the hashed one.
    expect(bob.avatar).toEqual({
      shape: "orb",
      color: "cobalt",
      source: "character",
    });
    // A real picture stays a photo.
    expect(ada.avatar?.source).toBe("photo");
    expect(ada.icon_url).toBe("/experts/avatars/ada.png");
  });

  it("keeps a Bot's first character when Octop's editor saves a colour", async () => {
    // The expert editor saves black (its default swatch) when nobody picked a colour.
    const agents: { agent_id: string; name: string; color?: string }[] = [
      { agent_id: "A1B2C3", name: "Helper", color: "#000000" },
      { agent_id: "C1", name: "Chief" },
    ];
    serve(agents);
    expect((await themeWorkspace()).bots[0].avatar?.color).toBe("red");
    // A colour saved later does not repaint the Bot, as on the server.
    agents[0].color = "#e85d75";
    expect((await themeWorkspace()).bots[0].avatar?.color).toBe("red");

    setThemeLook("A1B2C3", { shape: "cloud", color: "violet" });
    expect((await themeWorkspace()).bots[0].avatar).toEqual({
      shape: "cloud",
      color: "violet",
      source: "character",
    });
    setThemeLook("A1B2C3", null);
    expect((await themeWorkspace()).bots[0].avatar?.shape).toBe("orb");
  });

  it.each([
    // Expected values come from the server's _default_character.
    ["XYWJH1", "资料研究员", "bean", "blue"],
    ["HRB8BD", "内容编辑", "heart", "red"],
    ["A1B2C3", "Helper", "orb", "red"],
    ["ZZZZZZ", "Bob", "orb", "orange"],
    ["01JABCDEF", "小助手", "orb", "violet"],
    ["agent_x9", "Nova", "bean", "green"],
  ])(
    "gives %s (%s) the same character as the server",
    (id, name, shape, color) => {
      expect(defaultLook(id, name, "QKDC6Q")).toEqual({ shape, color });
    },
  );

  it("saves groups as Octop teams, which coordinate their own members", async () => {
    const team = { team_id: "t9", name: "Shop", member_ids: ["a1", "a2"] };
    const request = vi.spyOn(requestModule, "request").mockResolvedValue(team);
    const group = await createThemeGroup({
      name: "Shop",
      admin_id: "",
      member_ids: ["a1", "a2"],
      reply_mode: "admin_first",
    });
    expect(request).toHaveBeenCalledWith("/teams", {
      method: "POST",
      body: JSON.stringify({ name: "Shop", member_ids: ["a1", "a2"] }),
    });
    expect(group).toMatchObject({ group_id: "t9", member_ids: ["a1", "a2"] });
    await updateThemeGroup("t9", { name: "Shop 2", max_hops: 3 });
    expect(request).toHaveBeenLastCalledWith("/teams/t9", {
      method: "PATCH",
      body: JSON.stringify({ name: "Shop 2" }),
    });
    await deleteThemeGroup("t9");
    expect(request).toHaveBeenLastCalledWith("/teams/t9", { method: "DELETE" });
  });
});

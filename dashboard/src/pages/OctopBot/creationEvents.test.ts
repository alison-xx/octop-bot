import { afterEach, describe, expect, it, vi } from "vitest";
import type { ChatMessage, ToolCallData } from "../Chat/hooks/useChat";
import { separateCreations } from "./creationEvents";

function tool(
  data: ToolCallData,
  status: ChatMessage["status"] = "done",
): ChatMessage {
  return {
    id: data.callId || "turn",
    role: "assistant",
    content: "",
    timestamp: 1,
    status,
    toolData: data,
  };
}

describe("confirmed creations in a Chief turn", () => {
  const bot = {
    name: "octop_bot_create",
    arguments: JSON.stringify({ name: "Writer" }),
    output: "A1B2C3",
  };
  const group = {
    name: "octop_bot_create_group",
    output: JSON.stringify({
      group_id: "01THEGROUP",
      name: "Newsroom",
      admin_id: "A1B2C3",
      member_ids: ["A1B2C3"],
    }),
  };
  it("uses actual resource IDs and names once and keeps other tool details", () => {
    const ordinary = tool({ name: "read_file", output: "file" });
    const result = separateCreations(
      [tool(bot), ordinary, tool(group), tool(group)],
      true,
    );
    expect(result.created).toEqual([
      { kind: "bot", id: "A1B2C3", name: "Writer", memberIds: ["A1B2C3"] },
      {
        kind: "group",
        id: "01THEGROUP",
        name: "Newsroom",
        memberIds: ["A1B2C3"],
      },
    ]);
    expect(result.remaining).toEqual([ordinary]);
  });
  it("never turns proposals, partial results, and failures into successful events", () => {
    const messages = [
      tool(bot, "streaming"),
      tool(bot, "error"),
      tool({ ...bot, output: "invalid result" }),
      tool({ ...group, output: "{}" }),
      tool({ ...group, errorCode: "FORBIDDEN" }),
      {
        ...tool(bot),
        role: "assistant" as const,
        toolData: undefined,
        content: "I've created a bot",
      },
    ];
    expect(separateCreations(messages, true)).toEqual({
      remaining: messages,
      created: [],
    });
    expect(separateCreations([tool(bot)], false).created).toEqual([]);
  });
  it("shows confirmed sidebar moves without producing a group chat link", () => {
    const result = (changed: boolean) =>
      tool({
        name: "octop_bot_sections",
        arguments: JSON.stringify({ action: "move", section: "Studio" }),
        output: JSON.stringify({
          action: "move",
          changed,
          revision: 3,
          sections: [],
        }),
      });
    const unchanged = result(false);
    expect(separateCreations([result(true), unchanged], true)).toEqual({
      created: [{ kind: "section", id: "3", name: "Studio", action: "move" }],
      remaining: [unchanged],
    });
  });
  it("shows each bot and the group from Chief's one-call team", () => {
    const team = (output: object) =>
      tool({
        name: "octop_bot_create_team",
        arguments: JSON.stringify({
          team_name: "Export",
          bots: [{ name: "Ada" }, { name: "Ben" }],
          admin: "Ada",
        }),
        output: JSON.stringify(output),
      });
    expect(
      separateCreations(
        [
          team({
            group_id: "01TEAM",
            name: "Export",
            bot_ids: ["AAAAAA", "BBBBBB"],
          }),
        ],
        true,
      ).created,
    ).toEqual([
      { kind: "bot", id: "AAAAAA", name: "Ada", memberIds: ["AAAAAA"] },
      { kind: "bot", id: "BBBBBB", name: "Ben", memberIds: ["BBBBBB"] },
      {
        kind: "group",
        id: "01TEAM",
        name: "Export",
        memberIds: ["AAAAAA", "BBBBBB"],
      },
    ]);
    // A team that stopped halfway still shows the bots it made, and no group.
    const partial = team({ bot_ids: ["AAAAAA"], error: "AGENT_NAME_TAKEN" });
    expect(separateCreations([partial], true).created).toEqual([
      { kind: "bot", id: "AAAAAA", name: "Ada", memberIds: ["AAAAAA"] },
    ]);
    const failed = team({});
    expect(separateCreations([failed], true).remaining).toEqual([failed]);
  });
});

describe("Octop theme: Chief builds a group as an Octop team", () => {
  afterEach(() => vi.unstubAllEnvs());
  const call = (args: object, output: object) =>
    tool({
      name: "octop_api",
      arguments: JSON.stringify(args),
      output: JSON.stringify(output),
    });
  const created = call(
    { method: "POST", path: "/api/teams", body: { name: "Shop" } },
    {
      status: 201,
      body: { team_id: "T1", name: "Shop", member_ids: ["A1", "B2"] },
    },
  );
  it("shows the new team as a group chat", () => {
    vi.stubEnv("VITE_OCTOP_THEME", "1");
    const read = call(
      { method: "GET", path: "/api/teams" },
      { status: 200, body: [] },
    );
    const refused = call(
      { method: "POST", path: "/api/teams" },
      { status: 400, body: { detail: "need two" } },
    );
    const other = call(
      { method: "POST", path: "/api/teams/T1/clone" },
      { status: 200, body: { team_id: "T2", name: "Copy" } },
    );
    const result = separateCreations([read, created, refused, other], true);
    expect(result.created).toEqual([
      { kind: "group", id: "T1", name: "Shop", memberIds: ["A1", "B2"] },
    ]);
    expect(result.remaining).toEqual([read, refused, other]);
  });
  it("leaves Octop API calls alone outside the theme", () => {
    expect(separateCreations([created], true).created).toEqual([]);
  });
});

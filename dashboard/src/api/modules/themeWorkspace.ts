import { request } from "../request";
import type {
  BotAppearance,
  BotGroup,
  BotGroupPatch,
  BotLayout,
  BotWorkspace,
  NewBotGroup,
  WorkspaceBot,
} from "./octopBot";

/**
 * Octop theme build: a stock Octop server has no Octop Bot API, so the
 * workspace is built here from the signed-in user's experts, and Octop's
 * expert teams stand in for group chats. The sidebar layout stays in this
 * browser.
 */

interface OctopAgent {
  agent_id: string;
  name: string;
  description?: string | null;
  state?: string | null;
  last_error?: string | null;
  color?: string | null;
  icon_name?: string | null;
  icon_url?: string | null;
  kind?: string | null;
}

interface OctopTeam {
  team_id: string;
  name: string;
  member_ids: string[];
  is_owner?: boolean;
}

const LAYOUT_KEY = "octop-bot:theme-layout";
const EMPTY_LAYOUT: BotLayout = { revision: 0, sections: [], pinned: [] };

function readLayout(): BotLayout {
  try {
    const saved = JSON.parse(localStorage.getItem(LAYOUT_KEY) ?? "null");
    if (
      saved &&
      typeof saved.revision === "number" &&
      Array.isArray(saved.sections) &&
      Array.isArray(saved.pinned)
    )
      return saved as BotLayout;
  } catch {
    // A damaged value starts over with an empty layout.
  }
  return EMPTY_LAYOUT;
}

// Octop gives every expert this placeholder; Octop Bot draws a character instead.
const PLACEHOLDER_ICON = "/experts/avatars/default.svg";
type Look = { shape: string; color: string };
const CHIEF_LOOK: Look = { shape: "octop", color: "rose" };
// Same order and terms as the server's role presets (infra/agents/bot_appearance.py).
const ROLE_LOOKS: [string[], Look][] = [
  [
    ["选题", "策划", "制片", "planner", "strategist"],
    { shape: "sparkle", color: "orange" },
  ],
  [
    ["文案", "写作", "撰稿", "编辑", "writer", "editor", "copywriter"],
    { shape: "heart", color: "red" },
  ],
  [
    ["视觉", "美术", "设计", "design", "illustrat"],
    { shape: "cloud", color: "violet" },
  ],
  [
    ["数据", "分析", "运营", "analytics", "analyst"],
    { shape: "orb", color: "green" },
  ],
  [["调研", "研究", "research"], { shape: "bean", color: "blue" }],
  [
    ["工程", "开发", "程序", "代码", "engineer", "developer", "coder"],
    { shape: "drop", color: "blue" },
  ],
  [["客服", "支持", "support", "service"], { shape: "bean", color: "orange" }],
  [["翻译", "译者", "translat"], { shape: "cloud", color: "green" }],
  [["测试", "质检", "tester", "qa"], { shape: "drop", color: "red" }],
  [
    ["法务", "律师", "合规", "legal", "lawyer"],
    { shape: "orb", color: "black" },
  ],
  [
    ["财务", "会计", "finance", "account"],
    { shape: "sparkle", color: "green" },
  ],
  [
    ["销售", "市场", "营销", "sales", "marketing"],
    { shape: "heart", color: "violet" },
  ],
];
const SHAPES = ["orb", "heart", "sparkle", "drop", "cloud", "bean"];
const COLORS = ["red", "orange", "green", "blue", "violet"];
const PALETTE = new Set([
  ...COLORS,
  ...[
    "yellow",
    "cyan",
    "magenta",
    "black",
    "brown",
    "gray",
    "aurora",
    "deepseek",
  ],
  ...["charcoal", "graphite", "rose", "sky", "tangerine", "cobalt"],
]);

/** The server's default character: Chief, a role preset, else a stable hash of the ID. */
export function defaultLook(
  agentId: string,
  name: string,
  chiefId: string,
): Look {
  if (agentId === chiefId) return CHIEF_LOOK;
  const lower = name.toLowerCase();
  for (const [terms, look] of ROLE_LOOKS)
    if (terms.some((term) => lower.includes(term))) return look;
  // Unsigned 32-bit arithmetic, as in the server's port of DS Bot characters.js.
  let seed = 2166136261;
  for (const char of agentId)
    seed = Math.imul(seed ^ char.charCodeAt(0), 16777619) >>> 0;
  let value = Math.imul(seed ^ (seed >>> 16), 73244475) >>> 0;
  value = Math.imul(value ^ (value >>> 13), 3266489909) >>> 0;
  const shape = SHAPES[((value ^ (value >>> 16)) >>> 0) % SHAPES.length];
  const t = (seed + 1831565813) >>> 0;
  let n = Math.imul(t ^ (t >>> 15), 1 | t) >>> 0;
  n = ((n + (Math.imul(n ^ (n >>> 7), 61 | n) >>> 0)) ^ n) >>> 0;
  const color =
    COLORS[Math.floor((((n ^ (n >>> 14)) >>> 0) * COLORS.length) / 2 ** 32)];
  return { shape, color };
}

const LOOKS_KEY = "octop-bot:theme-looks";
type Looks = { original: Record<string, Look>; picked: Record<string, Look> };

function readLooks(): Looks {
  try {
    const saved = JSON.parse(localStorage.getItem(LOOKS_KEY) ?? "null");
    if (saved?.original && saved?.picked) return saved as Looks;
  } catch {
    // A damaged value falls back to the default characters.
  }
  return { original: {}, picked: {} };
}

/** Theme build: a character the user picked lives in this browser; ``null`` resets it. */
export function setThemeLook(
  id: string,
  look: Look | null,
): BotAppearance | null {
  const looks = readLooks();
  if (look) looks.picked[id] = { shape: look.shape, color: look.color };
  else delete looks.picked[id];
  localStorage.setItem(LOOKS_KEY, JSON.stringify(looks));
  return look && { ...look, source: "character" };
}

// Octop's expert editor saves its default swatch ("rose") as black: no colour was chosen.
const UNSET_COLOR = "#000000";

function firstLook(agent: OctopAgent, chiefId: string): Look {
  const look = defaultLook(agent.agent_id, agent.name, chiefId);
  const color =
    look.shape !== "octop" &&
    agent.color &&
    agent.color.toLowerCase() !== UNSET_COLOR &&
    (PALETTE.has(agent.color) || /^#[0-9a-f]{6}$/i.test(agent.color))
      ? agent.color.toLowerCase()
      : look.color;
  return { shape: look.shape, color };
}

/**
 * Like the Octop Bot server, a Bot keeps the character it got when first seen:
 * Octop's expert editor saves a colour on every save, which must not repaint it.
 */
function appearances(agents: OctopAgent[], chiefId: string): BotAppearance[] {
  const looks = readLooks();
  let changed = false;
  const result = agents.map((agent): BotAppearance => {
    const picked = looks.picked[agent.agent_id];
    if (picked) return { ...picked, source: "character" };
    let original = looks.original[agent.agent_id];
    if (
      !original ||
      (agent.agent_id === chiefId) !== (original.shape === "octop")
    ) {
      original = firstLook(agent, chiefId);
      looks.original[agent.agent_id] = original;
      changed = true;
    }
    const photo = !!agent.icon_url && agent.icon_url !== PLACEHOLDER_ICON;
    return { ...original, source: photo ? "photo" : "character" };
  });
  if (changed) localStorage.setItem(LOOKS_KEY, JSON.stringify(looks));
  return result;
}

/** The expert named Chief leads the workspace; otherwise the first one does. */
function pickChief(agents: OctopAgent[]): string {
  const chief = agents.find((a) => a.name.trim().toLowerCase() === "chief");
  return (chief ?? agents[0])?.agent_id ?? "";
}

/** An Octop team is a group chat: the team itself answers and hands work to its members. */
function teamGroup(team: OctopTeam, experts: Set<string>): BotGroup {
  return {
    group_id: team.team_id,
    name: team.name,
    admin_id: "",
    member_ids: team.member_ids.filter((id) => experts.has(id)),
    reply_mode: "admin_first",
    is_owner: team.is_owner ?? true,
  };
}

let creatingChief: Promise<OctopAgent> | null = null;

/** A user with no experts gets a Chief, so the workspace always has a Bot to open. */
function createChief(): Promise<OctopAgent> {
  creatingChief ??= request<OctopAgent>("/agents", {
    method: "POST",
    body: JSON.stringify({ name: "Chief" }),
  }).finally(() => {
    creatingChief = null;
  });
  return creatingChief;
}

export async function themeWorkspace(): Promise<BotWorkspace> {
  const [all, teams] = await Promise.all([
    request<OctopAgent[]>("/agents"),
    request<OctopTeam[]>("/teams"),
  ]);
  let agents = all.filter((agent) => agent.kind !== "team");
  if (agents.length === 0) agents = [await createChief()];
  const chiefId = pickChief(agents);
  const looks = appearances(agents, chiefId);
  const bots: WorkspaceBot[] = agents.map((agent, index) => ({
    agent_id: agent.agent_id,
    computer: "local",
    avatar: looks[index],
    name: agent.name,
    description: agent.description ?? null,
    color: agent.color ?? null,
    icon_name: agent.icon_name ?? null,
    icon_url:
      agent.icon_url && agent.icon_url !== PLACEHOLDER_ICON
        ? agent.icon_url
        : null,
    kind: agent.kind ?? undefined,
    state: agent.state || "unknown",
    preparing: agent.state === "starting",
    last_error: agent.last_error ?? null,
    is_main: agent.agent_id === chiefId,
    is_private: false,
    can_join_group: true,
  }));
  const experts = new Set(agents.map((agent) => agent.agent_id));
  const groups = teams.map((team) => teamGroup(team, experts));
  return { ...readLayout(), chief_id: chiefId, bots, groups };
}

/** Octop names the team's coordinator itself: the group's admin is not a member. */
function teamBody(group: Partial<NewBotGroup>) {
  return {
    ...(group.name !== undefined && { name: group.name }),
    ...(group.member_ids !== undefined && { member_ids: group.member_ids }),
  };
}

export async function createThemeGroup(group: NewBotGroup): Promise<BotGroup> {
  const team = await request<OctopTeam>("/teams", {
    method: "POST",
    body: JSON.stringify(teamBody(group)),
  });
  return teamGroup(team, new Set(team.member_ids));
}

export async function updateThemeGroup(
  id: string,
  group: BotGroupPatch,
): Promise<BotGroup> {
  const team = await request<OctopTeam>("/teams/" + encodeURIComponent(id), {
    method: "PATCH",
    body: JSON.stringify(teamBody(group)),
  });
  return teamGroup(team, new Set(team.member_ids));
}

export function deleteThemeGroup(id: string): Promise<void> {
  return request<void>("/teams/" + encodeURIComponent(id), {
    method: "DELETE",
  });
}

export function saveThemeLayout(layout: BotLayout): BotLayout {
  const current = readLayout();
  if (layout.revision !== current.revision) return current;
  const saved = { ...layout, revision: current.revision + 1 };
  localStorage.setItem(LAYOUT_KEY, JSON.stringify(saved));
  return saved;
}

/** Admin only: every user of this server goes back to Octop's own dashboard. */
export async function activateDefaultTheme(): Promise<void> {
  await request("/admin/themes/active", {
    method: "PUT",
    body: JSON.stringify({ theme: "default" }),
  });
}

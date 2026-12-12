import { request } from "../request";
import type { BotLayout, BotWorkspace, WorkspaceBot } from "./octopBot";

/**
 * Octop theme build: a stock Octop server has no Octop Bot API, so the
 * workspace is built here from the signed-in user's experts. There are no
 * groups. The sidebar layout stays in this browser.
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

/** The expert named Chief leads the workspace; otherwise the first one does. */
function pickChief(agents: OctopAgent[]): string {
  const chief = agents.find((a) => a.name.trim().toLowerCase() === "chief");
  return (chief ?? agents[0])?.agent_id ?? "";
}

export async function themeWorkspace(): Promise<BotWorkspace> {
  const agents = (await request<OctopAgent[]>("/agents")).filter(
    (agent) => agent.kind !== "team",
  );
  const chiefId = pickChief(agents);
  const bots: WorkspaceBot[] = agents.map((agent) => ({
    agent_id: agent.agent_id,
    computer: "local",
    name: agent.name,
    description: agent.description ?? null,
    color: agent.color ?? null,
    icon_name: agent.icon_name ?? null,
    icon_url: agent.icon_url ?? null,
    kind: agent.kind ?? undefined,
    state: agent.state || "unknown",
    preparing: agent.state === "starting",
    last_error: agent.last_error ?? null,
    is_main: agent.agent_id === chiefId,
    is_private: false,
    can_join_group: false,
  }));
  return { ...readLayout(), chief_id: chiefId, bots, groups: [] };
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

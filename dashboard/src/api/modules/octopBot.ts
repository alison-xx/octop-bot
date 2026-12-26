import { request, requestBlob, requestUpload } from "../request";
import { isOctopTheme } from "../../utils/desktopBridge";
import { botServerOnly } from "./botServerOnly";
import {
  createThemeGroup,
  deleteThemeGroup,
  saveThemeLayout,
  setThemeLook,
  themeWorkspace,
  updateThemeGroup,
} from "./themeWorkspace";

export interface WorkspaceBot {
  computer?: "local" | "cloud";
  avatar?: BotAppearance;
  agent_id: string;
  state: string;
  preparing: boolean;
  last_error: string | null;
  name: string;
  description?: string | null;
  icon_url?: string | null;
  icon_name?: string | null;
  color?: string | null;
  is_main: boolean;
  kind?: string;
  /** External agent behind this Bot, while it has no look of its own. */
  runner?: string | null;
  is_private: boolean;
  can_join_group?: boolean;
}
export interface BotAppearance {
  shape: string;
  color: string;
  source: "character" | "photo";
}
export interface AvatarPhoto {
  id: string;
  name: string;
  mime: string;
  bytes: number;
  created_at: number;
  image: string;
}
interface ImportedPhoto {
  id: string;
  name: string;
}
export const botAppearanceApi = {
  // A stock Octop (theme build) keeps the chosen character in this browser.
  set: (id: string, shape: string, color: string) =>
    isOctopTheme()
      ? Promise.resolve(setThemeLook(id, { shape, color }))
      : request<BotAppearance>(
          "/octop-bot/bots/" + encodeURIComponent(id) + "/appearance",
          body("PUT", { shape, color }),
        ),
  reset: (id: string) =>
    isOctopTheme()
      ? Promise.resolve(setThemeLook(id, null))
      : request<BotAppearance>(
          "/octop-bot/bots/" + encodeURIComponent(id) + "/appearance",
          { method: "DELETE" },
        ),
  // The photo library is an Octop Bot server feature.
  photos: (offset = 0) =>
    botServerOnly(() =>
      request<{ items: AvatarPhoto[]; total: number; next: number | null }>(
        "/octop-bot/avatar-library?limit=48&offset=" + offset,
      ),
    ),
  import: (files: File[]) => {
    const form = new FormData();
    for (const file of files) form.append("files", file);
    return requestUpload<{
      imported: ImportedPhoto[];
      duplicates: ImportedPhoto[];
      failed: { name: string; message: string }[];
    }>("/octop-bot/avatar-library/import", form);
  },
  remove: (id: string) =>
    request<void>("/octop-bot/avatar-library/" + encodeURIComponent(id), {
      method: "DELETE",
    }),
  photo: (agentId: string, photo_id: string) =>
    botServerOnly(() =>
      request<{ icon_url: string }>(
        "/octop-bot/bots/" + encodeURIComponent(agentId) + "/avatar-photo",
        body("PUT", { photo_id }),
      ),
    ),
};

export interface BotGroup {
  group_id: string;
  name: string;
  /** Administrator Bot; "" when Bots answer only when @-mentioned. */
  admin_id: string;
  member_ids: string[];
  /** all_members is not allowed once people besides the owner are in. */
  reply_mode: "admin_first" | "all_members" | "mention_only";
  /** Member turns hand-offs may start per owner message before pausing (1–10). */
  max_hops?: number;
  /** I own this group (missing on older servers: treat as true). */
  is_owner?: boolean;
  /** People besides the owner are in or invited (协作群). */
  collaborative?: boolean;
  /** Members other than the owner may add their friends. */
  allow_member_invite?: boolean;
}

/** Fields sent when creating a group; ``people`` are Lynxce friend ids (cloud only). */
export type NewBotGroup = Pick<
  BotGroup,
  "name" | "admin_id" | "member_ids" | "reply_mode"
> & { people?: string[] };
export type BotGroupPatch = Partial<
  Pick<
    BotGroup,
    | "name"
    | "admin_id"
    | "member_ids"
    | "reply_mode"
    | "max_hops"
    | "allow_member_invite"
  >
>;

export interface GroupPerson {
  lynxce_id: string;
  display_name: string;
  avatar_url: string;
  role: "owner" | "member";
  /** pending: invited, has not opened Octop Bot yet. */
  state: "active" | "pending";
  is_me: boolean;
}
export interface GroupBot {
  agent_id: string;
  name: string;
  description: string;
  avatar: BotAppearance;
  /** Lynxce id of the person who brought this Bot. */
  owner_id: string | null;
  /** I brought it: calling it is a full, owner turn. */
  mine: boolean;
  /** Members other than its owner may @ it. */
  accepts_guests: boolean;
}
export interface GroupMembers {
  people: GroupPerson[];
  bots: GroupBot[];
  allow_member_invite: boolean;
  /** I may add my friends now. */
  can_invite: boolean;
}

export type SectionColor = "blue" | "orange" | "green" | "purple" | "pink";
export interface BotSection {
  name: string;
  items: string[];
  collapsed?: boolean;
  color?: SectionColor | null;
}
export interface BotLayout {
  revision: number;
  sections: BotSection[];
  pinned: string[];
}

export interface BotWorkspace extends BotLayout {
  chief_id: string;
  bots: WorkspaceBot[];
  groups: BotGroup[];
}

export interface GroupMessage {
  is_wrap_up?: boolean;
  stage_number?: number | null;
  attachment_paths?: string[];
  /** For role "event": limit, no_progress, stopped, continued, people or bots. */
  event?: string | null;
  /** For role "user": Lynxce id of the person who wrote it, if known. */
  sender_id?: string | null;
  /** For role "user": I wrote it (missing on older servers: treat as true). */
  from_me?: boolean;
  /** The hand-off this reply answers. */
  reply_to?: { from_agent: string | null; task: string } | null;
  message_id: string;
  role: "user" | "assistant" | "error" | "event";
  agent_id: string | null;
  text: string;
  created_at: number;
  request_id: string;
  thread_id?: string | null;
}

export interface ChatReference {
  part: number;
  message_seq?: number;
  message_id?: string | null;
  agent_id: string;
  thread_id: string;
  title: string;
  excerpt: string;
}
export interface SideMessage {
  role: "user" | "assistant";
  text: string;
}
export interface GroupFile {
  name: string;
  path: string;
  is_dir: boolean;
}
export interface RetainedFolder {
  agent_id: string;
  name: string;
  path: string;
}
export interface GroupDraft {
  agent_id: string;
  request_id: string;
  text: string;
}

export type GoalFileKind = "md" | "docx" | "xlsx" | "pptx" | "csv" | "any";
export type GoalCheckKind =
  | "exists"
  | "opens"
  | "sections"
  | "table_columns"
  | "manual"
  | "review";
export interface GoalDeliverable {
  id: string;
  path: string;
  kind: GoalFileKind;
  sections?: string[] | null;
}
export interface GoalCheck {
  id: string;
  kind: GoalCheckKind;
  deliverable?: string | null;
  columns?: string[] | null;
  text?: string | null;
  reviewer_id?: string | null;
}
export interface GoalCheckResult {
  check_id: string;
  passed: boolean | null;
  detail: string;
}
export interface GoalTask {
  id: string;
  assignee_id: string | null;
  task: string;
  deliverables: GoalDeliverable[];
  checks: GoalCheck[];
  max_fix_rounds: number;
  status?:
    | "pending"
    | "working"
    | "fixing"
    | "blocked"
    | "reviewing"
    | "passed";
  fix_rounds?: number;
  failures?: string[];
  results?: GoalCheckResult[];
  result_message_ids?: string[];
  verdict?: "pass" | "fail" | null;
}
export interface GoalStage {
  id: string;
  title: string;
  status: "pending" | "active" | "review" | "passed";
  evidence: string;
  tasks: GoalTask[];
}
export interface GroupGoal {
  version?: 2;
  goal_id?: string;
  title: string;
  criteria: string;
  constraints?: string[];
  status: "draft" | "active" | "paused" | "waiting_user" | "done" | "stopped";
  stages: GoalStage[];
  summary?: string;
  revision?: { reason: string; stages: GoalStage[] } | null;
}

const root = "/octop-bot";
const groupPath = (id: string) => root + "/groups/" + encodeURIComponent(id);
function body(method: string, value: unknown): RequestInit {
  return { method, body: JSON.stringify(value) };
}

export const octopBotApi = {
  workspace: () =>
    isOctopTheme()
      ? themeWorkspace()
      : request<BotWorkspace>(root + "/workspace", { cache: "no-store" }),
  saveLayout: (layout: BotLayout) =>
    isOctopTheme()
      ? Promise.resolve(saveThemeLayout(layout))
      : request<BotLayout>(root + "/layout", body("PUT", layout)),
  createGroup: (group: NewBotGroup) =>
    isOctopTheme()
      ? createThemeGroup(group)
      : request<BotGroup>(root + "/groups", body("POST", group)),
  updateGroup: (id: string, group: BotGroupPatch) =>
    isOctopTheme()
      ? updateThemeGroup(id, group)
      : request<BotGroup>(groupPath(id), body("PATCH", group)),
  deleteGroup: (id: string) =>
    isOctopTheme()
      ? deleteThemeGroup(id)
      : request<void>(groupPath(id), { method: "DELETE" }),
  messages: (id: string, after?: string) =>
    request<GroupMessage[]>(
      groupPath(id) +
        "/messages" +
        (after ? "?after_id=" + encodeURIComponent(after) : ""),
    ),
  send: (
    id: string,
    text: string,
    mention_ids: string[],
    request_id: string,
    attachment_paths: string[] = [],
    mention_people: string[] = [],
  ) =>
    request<GroupMessage[]>(
      groupPath(id) + "/messages",
      body("POST", {
        text,
        mention_ids,
        request_id,
        attachment_paths,
        ...(mention_people.length ? { mention_people } : {}),
      }),
    ),
  continueRoom: (id: string) =>
    request<GroupMessage[]>(groupPath(id) + "/continue", { method: "POST" }),
  stopRoom: (id: string) =>
    request<{ stopped_turns: number }>(groupPath(id) + "/stop", {
      method: "POST",
    }),
  goal: (id: string) => request<GroupGoal | null>(groupPath(id) + "/goal"),
  drafts: (id: string) => request<GroupDraft[]>(groupPath(id) + "/drafts"),
  decideRevision: (id: string, accept: boolean) =>
    request<GroupGoal>(
      groupPath(id) + "/goal/revision",
      body("POST", { accept }),
    ),
  saveGoal: (id: string, goal: GroupGoal) =>
    request<GroupGoal>(groupPath(id) + "/goal", body("PUT", goal)),
  side: (
    agentId: string,
    thread_id: string,
    question: string,
    snapshot_seq: number | undefined,
    turns: SideMessage[],
  ) =>
    request<{ answer: string; snapshot_seq: number }>(
      root + "/bots/" + encodeURIComponent(agentId) + "/side",
      body("POST", { thread_id, question, snapshot_seq, turns }),
    ),
  search: (query: string) =>
    request<{ matches: ChatReference[]; indexing: boolean }>(
      root + "/history/search?with_status=true&q=" + encodeURIComponent(query),
    ),
  reference: (ref: ChatReference) =>
    request<{ text: string }>(
      root + "/bots/" + encodeURIComponent(ref.agent_id) + "/reference",
      body("POST", {
        thread_id: ref.thread_id,
        message_seq: ref.message_seq,
        message_id: ref.message_id,
      }),
    ),
  memory: (groupId?: string) =>
    request<{ text: string }>(
      (groupId ? groupPath(groupId) : root) + "/memory",
    ),
  saveMemory: (text: string, groupId?: string) =>
    request<{ text: string }>(
      (groupId ? groupPath(groupId) : root) + "/memory",
      body("PUT", { text }),
    ),
  privacy: (agentId: string, value: boolean) =>
    request<WorkspaceBot>(
      root + "/bots/" + encodeURIComponent(agentId) + "/privacy",
      body("PUT", { private: value }),
    ),
  files: (id: string, path: string) =>
    request<GroupFile[]>(
      groupPath(id) + "/files?path=" + encodeURIComponent(path),
    ),
  download: (id: string, path: string) =>
    requestBlob(groupPath(id) + "/file?path=" + encodeURIComponent(path)),
  upload: (id: string, file: File) => {
    const data = new FormData();
    data.append("file", file);
    return requestUpload<GroupFile>(groupPath(id) + "/files", data);
  },
  retainedFolders: () => request<RetainedFolder[]>(root + "/retained-folders"),
  releaseFolder: (id: string) =>
    request<void>(root + "/retained-folders/" + encodeURIComponent(id), {
      method: "DELETE",
    }),
};

/** People and Bots of a group with friends (协作群). */
export const groupPeopleApi = {
  members: (id: string) => request<GroupMembers>(groupPath(id) + "/members"),
  addPeople: (id: string, lynxce_ids: string[]) =>
    request<GroupMembers & { pending: string[] }>(
      groupPath(id) + "/people",
      body("POST", { lynxce_ids }),
    ),
  removePerson: (id: string, lynxceId: string) =>
    request<void>(groupPath(id) + "/people/" + encodeURIComponent(lynxceId), {
      method: "DELETE",
    }),
  leave: (id: string) =>
    request<void>(groupPath(id) + "/leave", { method: "POST" }),
  addBots: (id: string, agent_ids: string[]) =>
    request<GroupMembers>(groupPath(id) + "/bots", body("POST", { agent_ids })),
  removeBot: (id: string, agentId: string) =>
    request<void>(groupPath(id) + "/bots/" + encodeURIComponent(agentId), {
      method: "DELETE",
    }),
  botGuests: (agentId: string) =>
    request<{ accepts_guests: boolean }>(
      root + "/groups/bots/" + encodeURIComponent(agentId) + "/guests",
    ),
  setBotGuests: (agentId: string, accepts_guests: boolean) =>
    request<{ accepts_guests: boolean }>(
      root + "/groups/bots/" + encodeURIComponent(agentId) + "/guests",
      body("PUT", { accepts_guests }),
    ),
  reportMessage: (id: string, messageId: string, reason: string) =>
    request<void>(
      groupPath(id) + "/messages/" + encodeURIComponent(messageId) + "/report",
      body("POST", { reason }),
    ),
};

export interface BotImSession {
  channel_id: string;
  session_key: string;
  channel_name: string;
  platform: string;
  subject: string;
  chat_type: string;
  linked: boolean;
  linked_elsewhere: boolean;
}

export const botGroupIm = {
  list: (id: string) => request<BotImSession[]>(groupPath(id) + "/im-sessions"),
  update: (id: string, session: BotImSession, linked: boolean) =>
    request<BotImSession[]>(groupPath(id) + "/im-sessions", {
      method: "PUT",
      body: JSON.stringify({
        channel_id: session.channel_id,
        session_key: session.session_key,
        linked,
      }),
    }),
};

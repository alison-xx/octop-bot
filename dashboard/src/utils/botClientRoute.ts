import { memoryPaths, type MemoryArea } from "../routes/memoryPaths";
import { isBotClient } from "./desktopBridge";

export const BOT_HOME = "/octop-bot";
export const LOCAL_ADMIN_PATHS = [
  "/admin/users",
  "/admin/backend",
  "/admin/security",
  "/admin/advanced",
];
export const BOT_SETTINGS = BOT_HOME + "/settings";
export const BOT_CLOUD = BOT_HOME + "/cloud";
export const BOT_GUIDE = BOT_HOME + "/guide";
export const BOT_CAPABILITIES = BOT_HOME + "/capabilities";
export const BOT_MARKET = BOT_HOME + "/market";

/** A market template page; ``importNow`` opens its import dialog on arrival. */
export function botMarketPath(slug: string, importNow = false): string {
  return (
    BOT_MARKET + "/" + encodeURIComponent(slug) + (importNow ? "/import" : "")
  );
}

/** Capability sections of the standalone client, in navigation order. */
export const BOT_CAPABILITY_SECTIONS = [
  "connectors",
  "skills",
  "skill-packages",
  "knowledge",
  "memory",
  "channels",
  "plugins",
  "acp",
  "tasks",
] as const;
export type BotCapabilitySection = (typeof BOT_CAPABILITY_SECTIONS)[number];

/** Upstream dashboard page each section embeds; also its permission path. */
export const BOT_CAPABILITY_UPSTREAM: Record<BotCapabilitySection, string> = {
  connectors: "/connectors",
  skills: "/personalization/skills",
  "skill-packages": "/skill-packages",
  knowledge: "/knowledge-bases",
  memory: "/personalization/memory",
  channels: "/personalization/channels",
  plugins: "/admin/plugins",
  acp: "/acp",
  tasks: "/tasks",
};

const UPSTREAM_ALIASES: Record<string, BotCapabilitySection> = {
  ...Object.fromEntries(
    BOT_CAPABILITY_SECTIONS.map(
      (section) => [BOT_CAPABILITY_UPSTREAM[section], section] as const,
    ),
  ),
  "/skills": "skills",
  "/memory": "memory",
  "/channels": "channels",
  "/plugins": "plugins",
  "/personalization/acp": "acp",
  "/cron-jobs": "tasks",
};

/**
 * The settings centre: one panel for account, models, connections, tools and
 * the rest. ``section`` is a left-nav entry, ``tab`` a tab inside it.
 */
export const BOT_SETTINGS_SECTIONS = [
  "overview",
  "account",
  "general",
  "appearance",
  "models",
  "team",
  "connect",
  "tools",
  "knowledge",
  "voice",
  "usage",
  "enterprise",
  "about",
] as const;
export type BotSettingsSection = (typeof BOT_SETTINGS_SECTIONS)[number];

/** Tabs of the sections that have them, in display order. */
export const BOT_SETTINGS_TABS = {
  team: ["members", "tasks"],
  connect: ["connectors", "channels", "phone", "api"],
  tools: ["builtin", "skills", "skill-packages", "plugins", "acp", "secrets"],
  knowledge: ["knowledge", "memory"],
} as const satisfies Partial<Record<BotSettingsSection, readonly string[]>>;

/** Where each former capability page now lives in the settings centre. */
export const BOT_CAPABILITY_SETTINGS: Record<
  BotCapabilitySection,
  readonly [BotSettingsSection, string]
> = {
  connectors: ["connect", "connectors"],
  channels: ["connect", "channels"],
  skills: ["tools", "skills"],
  "skill-packages": ["tools", "skill-packages"],
  plugins: ["tools", "plugins"],
  acp: ["tools", "acp"],
  knowledge: ["knowledge", "knowledge"],
  memory: ["knowledge", "memory"],
  tasks: ["team", "tasks"],
};

export function botSettingsPath(
  section?: BotSettingsSection,
  tab?: string,
): string {
  if (!section) return BOT_SETTINGS;
  return BOT_SETTINGS + "/" + section + (tab ? "/" + tab : "");
}

/** A capability's page, now a tab of the settings centre. */
export function botCapabilityPath(section?: BotCapabilitySection): string {
  if (!section) return botSettingsPath("connect");
  return botSettingsPath(...BOT_CAPABILITY_SETTINGS[section]);
}

/** The capability section an upstream dashboard path opens, if any. */
export function botCapabilityForPath(
  path: string,
): BotCapabilitySection | null {
  return UPSTREAM_ALIASES[path.replace(/(.)\/$/, "$1")] ?? null;
}

const CAPABILITY_PATH = new RegExp(
  `^${BOT_CAPABILITIES}(?:/(${BOT_CAPABILITY_SECTIONS.join("|")}))?/?$`,
);

const SETTINGS_PATH = new RegExp(
  `^${BOT_SETTINGS}(?:/(${BOT_SETTINGS_SECTIONS.join(
    "|",
  )})(?:/([a-z-]+))?)?/?$`,
);

/** A valid settings path, or null: unknown sections and tabs never match. */
export function parseBotSettingsPath(
  path: string,
): { section?: BotSettingsSection; tab?: string } | null {
  const match = SETTINGS_PATH.exec(path);
  if (!match) return null;
  const section = match[1] as BotSettingsSection | undefined;
  const tab = match[2];
  if (tab) {
    const tabs = (BOT_SETTINGS_TABS as Record<string, readonly string[]>)[
      section ?? ""
    ];
    if (!tabs?.includes(tab)) return null;
  }
  return { section, tab };
}

export function botGuideSeenKey(userId: number) {
  return `octop.bot.guide.seen.${userId}`;
}

export function botClientDestination(path: string): string {
  const legacy = CAPABILITY_PATH.exec(path);
  if (legacy)
    return botCapabilityPath(legacy[1] as BotCapabilitySection | undefined);
  const capability = botCapabilityForPath(path);
  if (capability) return botCapabilityPath(capability);
  if (path.replace(/\/$/, "") === "/admin/models")
    return botSettingsPath("models");
  if (parseBotSettingsPath(path)) return path.replace(/(.)\/$/, "$1");
  if (
    /^\/octop-bot(?:\/cloud|\/guide|\/market(?:\/[a-z0-9-]+(?:\/import)?)?|\/bots\/[^/?#\\]+(?:\/[^/?#\\]+)?|\/groups\/[^/?#\\]+)?\/?$/.test(
      path,
    )
  )
    return path;
  const chat = /^\/chat\/([^/?#\\]+)(?:\/([^/?#\\]+))?\/?$/.exec(path);
  if (chat)
    return BOT_HOME + "/bots/" + chat[1] + (chat[2] ? "/" + chat[2] : "");
  return BOT_HOME;
}

/**
 * Where an upstream page embedded in the capabilities area should go. A plain
 * ``/chat`` opens the Bot the page is scoped to rather than the Chief.
 */
export function botCapabilityLink(path: string, botId: string | null): string {
  const trimmed = path.replace(/(.)\/$/, "$1");
  if (trimmed === "/chat")
    return botId ? BOT_HOME + "/bots/" + encodeURIComponent(botId) : BOT_HOME;
  // The memory page routes its sub-pages (overview, library…); in the Bot client they
  // stay on the settings tab, with the sub-page in ``?memory=``.
  const memoryArea = (Object.keys(memoryPaths) as MemoryArea[]).find(
    (area) => memoryPaths[area] === trimmed,
  );
  if (memoryArea)
    return (
      botSettingsPath(...BOT_CAPABILITY_SETTINGS.memory) +
      "?memory=" +
      memoryArea
    );
  return botClientDestination(path);
}

const RETURN_KEY = "octop.bot.login-return";
export function rememberBotLoginPath(path: string) {
  if (isBotClient())
    sessionStorage.setItem(RETURN_KEY, botClientDestination(path));
}
/** Octop theme build: sign in with an account of this Octop server. */
export const THEME_LOCAL_LOGIN = "/login/octop";

/**
 * The sign-in page of a cloud Octop Bot instance from what someone typed:
 * a bare host means https. Only http(s) addresses qualify; null otherwise.
 */
export function cloudLoginUrl(input: string): string | null {
  const raw = input.trim();
  if (!raw) return null;
  let url: URL;
  try {
    url = new URL(
      /^[a-z][a-z0-9+.-]*:\/\//i.test(raw) ? raw : "https://" + raw,
    );
  } catch {
    return null;
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") return null;
  if (!url.hostname || url.username || url.password) return null;
  const base = url.pathname.replace(/\/+$/, "").replace(/\/login$/, "");
  return url.origin + base + "/login";
}

export function loginDestination(fallback = "/chat", consume = true): string {
  if (!isBotClient()) return fallback;
  const saved = sessionStorage.getItem(RETURN_KEY);
  if (consume) sessionStorage.removeItem(RETURN_KEY);
  return botClientDestination(saved ?? fallback);
}

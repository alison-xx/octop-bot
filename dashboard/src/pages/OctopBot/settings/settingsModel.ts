import {
  Blocks,
  BookOpen,
  Building2,
  CircleUserRound,
  Cpu,
  Gauge,
  Info,
  LayoutGrid,
  Palette,
  Phone,
  Settings2,
  Unplug,
  Users,
  type LucideIcon,
} from "lucide-react";
import type { PermissionHolder } from "../../../utils/permissions";
import {
  PERM,
  canAccessPath,
  userCan,
  userCanAny,
} from "../../../utils/permissions";
import {
  BOT_CAPABILITY_UPSTREAM,
  BOT_SETTINGS_TABS,
  type BotCapabilitySection,
  type BotSettingsSection,
} from "../../../utils/botClientRoute";
import { isOctopTheme } from "../../../utils/desktopBridge";

export const SECTION_ICONS: Record<BotSettingsSection, LucideIcon> = {
  overview: LayoutGrid,
  account: CircleUserRound,
  general: Settings2,
  appearance: Palette,
  models: Cpu,
  team: Users,
  connect: Unplug,
  tools: Blocks,
  knowledge: BookOpen,
  voice: Phone,
  usage: Gauge,
  enterprise: Building2,
  about: Info,
};

/** Left-nav order; ``about`` is pinned to the bottom separately. */
export const NAV_SECTIONS: readonly BotSettingsSection[] = [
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
];

type TabbedSection = keyof typeof BOT_SETTINGS_TABS;
export type SettingsTab = (typeof BOT_SETTINGS_TABS)[TabbedSection][number];

export function isTabbedSection(
  section: BotSettingsSection,
): section is TabbedSection {
  return section in BOT_SETTINGS_TABS;
}

/** Tabs that embed a former capability page and share its permission. */
const TAB_CAPABILITY: Partial<Record<SettingsTab, BotCapabilitySection>> = {
  connectors: "connectors",
  channels: "channels",
  skills: "skills",
  "skill-packages": "skill-packages",
  plugins: "plugins",
  acp: "acp",
  knowledge: "knowledge",
  memory: "memory",
  tasks: "tasks",
};

export function tabCapability(tab: string): BotCapabilitySection | null {
  return TAB_CAPABILITY[tab as SettingsTab] ?? null;
}

export interface SettingsScope {
  user: PermissionHolder | null | undefined;
  /** Octop Bot cloud tenant: the host's ACP runners are closed to them. */
  cloudTenant: boolean;
  /** Octop Bot cloud offers enterprise plans (server-info capability). */
  enterpriseOffer?: boolean;
  /** ``server-info.enterprise``: a company's own instance. */
  enterprise?: boolean;
}

export function visibleTabs(
  section: TabbedSection,
  scope: SettingsScope,
): SettingsTab[] {
  return BOT_SETTINGS_TABS[section].filter((tab) => {
    if (tab === "acp" && scope.cloudTenant) return false;
    // The phone app and API tokens need an Octop Bot server.
    if ((tab === "phone" || tab === "api") && isOctopTheme()) return false;
    // Knowledge bases are switched on per host; the hosted cloud does not
    // offer them, and a tenant cannot turn them on.
    if (tab === "knowledge" && scope.cloudTenant) return false;
    if (tab === "builtin")
      return canAccessPath(scope.user, "/personalization/tools");
    // Global environment variables are the host's, never a cloud tenant's.
    if (tab === "secrets")
      return !scope.cloudTenant && userCan(scope.user, "envs");
    const capability = tabCapability(tab);
    return (
      !capability ||
      canAccessPath(scope.user, BOT_CAPABILITY_UPSTREAM[capability])
    );
  });
}

export function visibleSections(scope: SettingsScope): BotSettingsSection[] {
  return NAV_SECTIONS.filter((section) => {
    if (section === "enterprise") return enterpriseSectionMode(scope) !== null;
    // Usage and voice calling are Octop Bot server features a stock Octop lacks.
    if ((section === "usage" || section === "voice") && isOctopTheme())
      return false;
    return !isTabbedSection(section) || visibleTabs(section, scope).length > 0;
  });
}

/**
 * What the enterprise section shows: management on a company's own instance (to accounts
 * holding an ``org.*`` permission), the plan offer where the cloud sells plans, else nothing.
 */
export function enterpriseSectionMode(
  scope: SettingsScope,
): "manage" | "offer" | null {
  if (scope.enterprise && userCanAny(scope.user, PERM.enterprise))
    return "manage";
  if (scope.enterpriseOffer) return "offer";
  return null;
}

/** Legacy ``state.tab`` values from before the settings centre. */
export function legacySection(tab: unknown): BotSettingsSection | null {
  switch (tab) {
    case "account":
    case "models":
    case "general":
    case "about":
      return tab;
    case "notifications":
    case "privacy":
      return "general";
    case "usage":
      return "usage";
    default:
      return null;
  }
}

export interface SettingsSearchEntry {
  id: string;
  /** i18n key of the title shown in results. */
  labelKey: string;
  section: BotSettingsSection;
  tab?: string;
  /** Extra words that should find it, both languages. */
  keywords: string;
  /** Only on the desktop app's own local server. */
  desktopOnly?: boolean;
}

/** Individual settings people look for by name, beyond the sections and tabs. */
export const SEARCH_ITEMS: readonly SettingsSearchEntry[] = [
  {
    id: "language",
    labelKey: "botSettings.search.language",
    section: "general",
    keywords: "language 语言 中文 english 英文",
  },
  {
    id: "surface",
    labelKey: "surfaceMode.label",
    section: "general",
    keywords: "classic agent mode octop 经典 模式 原生 控制台",
  },
  {
    id: "notifications",
    labelKey: "botNotify.settingsTitle",
    section: "general",
    keywords: "notification 通知 提醒 声音 sound",
  },
  {
    id: "privacy",
    labelKey: "botClient.nav.desktopAndPrivacy",
    section: "general",
    keywords: "privacy folder 隐私 文件夹 悬浮 floating orb",
  },
  {
    id: "octop-import",
    labelKey: "botClient.octopImport.title",
    section: "general",
    keywords: "import octop migrate 导入 迁移 搬家 助手 会话",
    desktopOnly: true,
  },
  {
    id: "theme",
    labelKey: "botSettings.search.colorMode",
    section: "appearance",
    keywords: "theme dark light 深色 浅色 暗黑 夜间 主题 外观",
  },
  {
    id: "recharge",
    labelKey: "botCredits.recharge",
    section: "usage",
    keywords: "recharge credits balance 充值 积分 余额",
  },
  {
    id: "own-keys",
    labelKey: "botSettings.search.ownKeys",
    section: "models",
    keywords: "api key 自带 密钥 key openai deepseek",
  },
  {
    id: "voice-call",
    labelKey: "botSettings.search.voiceCall",
    section: "voice",
    keywords:
      "voice call 打电话 语音通话 声音 千问 qwen api key 打招呼 greeting",
  },
  {
    id: "local-models",
    labelKey: "botModels.local.title",
    section: "models",
    keywords: "ollama local 本机 本地 模型",
  },
];

/** Keywords for sections and tabs, so either language finds them. */
export const SECTION_KEYWORDS: Record<BotSettingsSection, string> = {
  overview: "overview home 概览 总览",
  account: "account profile sign out logout 账户 账号 退出 登录",
  general: "general 通用",
  appearance: "appearance theme 外观 主题",
  models: "models model provider 模型 灵策",
  team: "team bots groups 团队 成员 群聊",
  connect: "connect connections 连接",
  tools: "tools 工具 能力",
  knowledge: "knowledge 知识",
  voice: "voice call 语音通话 打电话 声音 千问",
  usage: "usage tokens credits 用量 积分 消耗",
  enterprise:
    "enterprise organization company team plan admin 企业 企业版 公司 套餐 管理 组织 成员 部门",
  about: "about version update feedback 关于 版本 更新 反馈",
};

export const TAB_KEYWORDS: Record<SettingsTab, string> = {
  members: "bots members 成员",
  builtin:
    "built-in tools web search browser files 内置 工具 联网 搜索 浏览器 文件",
  secrets: "secrets keys env environment variables 密钥 环境变量 key",
  tasks: "cron schedule scheduled tasks 定时 任务",
  connectors: "connectors mcp oauth 连接器 notion github 腾讯文档",
  channels: "im channels wechat feishu dingtalk telegram 渠道 微信 飞书 钉钉",
  phone: "phone mobile app ios android 手机 移动",
  api: "api token tokens key developer curl 令牌 接口 开发者",
  skills: "skills 技能",
  "skill-packages": "skill packages 技能包",
  plugins: "plugins 插件",
  acp: "acp agents 外部 智能体",
  knowledge: "knowledge base 知识库 文档",
  memory: "memory 记忆",
};

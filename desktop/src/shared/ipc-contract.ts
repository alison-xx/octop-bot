/**
 * Shared IPC contract between main and preload. The renderer only ever sees the
 * typed ``window.octopDesktop`` bridge; raw ``ipcRenderer`` is never exposed.
 */

export interface ClientSettings {
  /** Launch at login / open at login. */
  launchAtLogin: boolean;
  /** Close-window behaviour: quit vs. keep in tray. */
  closeBehavior: "quit" | "tray";
  /**
   * Device light/dark preference shared with the Dashboard (`system` follows
   * the OS). The Early Window paints from this; the page reports changes back.
   */
  themeBackground: "system" | "light" | "dark";
  /** Whether the shell update check should follow the stable channel only. */
  stableOnly: boolean;
  /** Octop Bot: download a newer release in the background (otherwise only announce it). */
  autoDownloadUpdates: boolean;
}

/** Octop Bot background update state, as the settings page shows it. */
export interface BotUpdateStatus {
  kind: "idle" | "checking" | "available" | "downloading" | "ready" | "error";
  confirmationRequired?: boolean;
  progress?: { received: number; total: number; verifying?: boolean };
  currentVersion: string;
  /** The release on offer (available / downloading / ready). */
  version: string | null;
  /** Release notes in the UI language, when the manifest has them. */
  notes: string | null;
  /** The installed version is below the manifest's `min_supported`. */
  urgent: boolean;
  error: string | null;
}

export interface PlatformInfo {
  platform: "darwin" | "win32" | "linux";
  arch: string;
  isDesktop: true;
}

export type BotShortcut = "search" | "newChat" | "cloud";

/** A voice call, as the floating call window shows it (sent by the Bot page). */
export interface CallFloatState {
  name: string;
  /** Voice portrait as a ``data:image/…`` URL; the window loads nothing from the network. */
  avatar: string | null;
  /** ``listening`` / ``thinking`` / ``bot_speaking`` / ``user_speaking`` / ``connecting`` / ``reconnecting``. */
  state: string;
  status: string;
  muted: boolean;
  canMute: boolean;
  /** Epoch ms the call clock counts from; null before the call is live. */
  startedAt: number | null;
  working: boolean;
  dark: boolean;
  labels: { mute: string; unmute: string; hangup: string; restore: string; working: string };
}

export type CallFloatAction = "mute" | "hangup" | "restore" | "start" | "move" | "end";

/** A new-message notification the Octop Bot page asks the shell to show. */
export interface BotNotification {
  title: string;
  body: string;
  /** Conversation to open on click: ``bot:<agent_id>`` or ``group:<group_id>``. */
  target: string;
  /** Skip the OS sound (the page already played one, or sound is off). */
  silent?: boolean;
}

/** WorkBuddy sign-in window: Lynxce's one-time hand-off code, or why there is none. */
export type WechatLoginResult =
  | { ok: true; code: string; state: string }
  | { ok: false; reason: "cancelled" | "denied" | "failed" };

export type WorkbuddyLoginResult =
  | { ok: true; code: string }
  | { ok: false; reason: "cancelled" | "denied" | "failed" };

export type ShellUpdatePhase = "downloading" | "stopping" | "installing" | "error";

/** Progress for the settings page. The taskbar still mirrors the download. */
export interface ShellUpdateProgress {
  phase: ShellUpdatePhase;
  /** 0–100 while a phase is moving; null when the phase has no quantity. */
  percent: number | null;
}

export interface UpdateCheckResult {
  status: "update-available" | "up-to-date" | "error";
  currentVersion: string;
  latestVersion: string | null;
  error: string | null;
}

/** A JWT minted by the shell from the stored device credential. */
export interface IssuedSession {
  access_token: string;
  expires_in: number;
}

/**
 * Loopback WebSocket relay (§5.2). A custom scheme cannot carry a handshake,
 * so the page dials this instead of ``octop://app/api/…``.
 */
export interface WsRelayEndpoint {
  /** ``ws://127.0.0.1:<port>/<token>`` — append ``/api/…`` to it. */
  baseUrl: string;
  /** Random per-launch path segment; the relay refuses every other path. */
  token: string;
}

/** Theme for the *native* window controls (traffic lights / caption buttons). */
export interface WindowChromeTheme {
  /** Resolved mode the page is showing. */
  mode: "light" | "dark";
  /** The user's preference; kept so "system" keeps following the OS. */
  scheme?: "system" | "light" | "dark";
}

export type StarProbe =
  | { kind: "already_starred" }
  | { kind: "can_star"; login: string; ticket: string }
  | { kind: "web" };
export type StarResult = "starred" | "account_changed" | "unknown";

export const IPC_CHANNELS = {
  githubStarCheck: "octop:github-star:check",
  githubStarSubmit: "octop:github-star:submit",
  getPlatformInfo: "octop:get-platform-info",
  openDirectoryPicker: "octop:open-directory-picker",
  openFilePicker: "octop:open-file-picker",
  onBackendReady: "octop:backend-ready",
  updateProgress: "octop:update-progress",
  windowChromeTheme: "octop:window-chrome-theme",
  windowChromeFullscreen: "octop:window-chrome-fullscreen",
  clientSettingsGet: "octop:client-settings:get",
  clientSettingsSet: "octop:client-settings:set",
  wsEndpoint: "octop:ws-endpoint",
  checkForUpdates: "octop:check-for-updates",
  /** Page already confirmed. No arguments: the shell re-selects the release. */
  installUpdate: "octop:install-update",
  /** Octop Bot updates: read state, check now, install the release on offer, state pushes. */
  botUpdateState: "octop:bot:update-state",
  botUpdateCheck: "octop:bot:update-check",
  botUpdateApply: "octop:bot:update-apply",
  botUpdateChanged: "octop:bot:update-changed",
  windowsMenuModel: "octop:windows-menu:model",
  windowsMenuInvoke: "octop:windows-menu:invoke",
  openBotSettings: "octop:bot:open-settings",
  botRechargeReturn: "octop:bot:recharge-return",
  botShortcut: "octop:bot:shortcut",
  showBotOrb: "octop:bot:show-orb",
  openServerPicker: "octop:bot:open-server-picker",
  botNotify: "octop:bot:notify",
  botNotificationOpen: "octop:bot:notification-open",
  botUnreadBadge: "octop:bot:unread-badge",
  botWechatLogin: "octop:bot:wechat-login",
  botWorkbuddyLogin: "octop:bot:workbuddy-login",
  /** Ask macOS for a privacy grant the Bot's computer needs; true when already granted. */
  botComputerPermission: "octop:bot:computer-permission",
  /** Quit and start again (a new Screen Recording grant only applies after a restart). */
  botRelaunch: "octop:bot:relaunch",
  /** After moving to the Octop Bot cloud: switch there, signed in with this cloud token. */
  botWorkspaceLogin: "octop:bot:workspace-login",
  botUseCloud: "octop:bot:use-cloud",
  orbPointer: "octop:orb:pointer",
  /** Voice calls: the page reports the call; the floating window's buttons come back as commands. */
  callFloatUpdate: "octop:call-float:update",
  callFloatCommand: "octop:call-float:command",
  /** Floating call window ↔ main (inline in preload/call.ts, which must stay one bundle). */
  callFloatState: "octop:call-float:state",
  callFloatAction: "octop:call-float:action",
  /** Linux square caption buttons. No-op on the other platforms. */
  windowMinimize: "octop:window-minimize",
  windowToggleMaximize: "octop:window-toggle-maximize",
  windowClose: "octop:window-close",
  windowIsMaximized: "octop:window-is-maximized",
  windowMaximized: "octop:window-maximized",
  sessionRegister: "octop:session:register",
  sessionRenew: "octop:session:renew",
  sessionRevoke: "octop:session:revoke",
} as const;

import {
  app,
  BrowserWindow,
  desktopCapturer,
  dialog,
  ipcMain,
  Menu,
  nativeImage,
  Notification,
  net,
  protocol,
  screen,
  shell,
  systemPreferences,
  Tray,
  type MenuItemConstructorOptions,
  type IpcMainInvokeEvent,
  type NativeImage,
  type WebContents,
} from "electron";
import { randomUUID } from "node:crypto";
import { execFileSync, spawn } from "node:child_process";
import { constants as fsConstants, existsSync, mkdirSync, promises as fs, readFileSync, statSync, writeFileSync } from "node:fs";
import { type as osType, release as osRelease } from "node:os";
import { dirname, join } from "node:path";
import { pathToFileURL } from "node:url";

import {
  IPC_CHANNELS,
  type BotNotification,
  type BotShortcut,
  type ClientSettings,
  type IssuedSession,
  type PlatformInfo,
  type ShellUpdatePhase,
  type UpdateCheckResult,
  type WorkbuddyLoginResult,
  type BotUpdateStatus,
} from "../shared/ipc-contract";
import { connectLocalDevice, disconnectLocalDevice, setLocalDeviceOrigins } from "./local-device/connection";
import { createGitHubStar, isStarDashboard } from "./github-star";
import { resolveAppVersion } from "./app-version";
import { BOT_HOME_PATH, BOT_PRODUCT_NAME, isBotProduct } from "../shared/product";
import { desktopLog, installDesktopLog } from "./log/desktop-log";
import { DeviceCredentialStore } from "./session/device-credential";
import { DeviceSessionClient } from "./session/device-session";
import { safeStorageCipher, warnIfKeychainUnavailable } from "./session/safe-storage-cipher";
import { loadStartupBranding, syncStartupBranding } from "./storage/branding";
import { ClientSettingsStore, defaultClientSettingsPath } from "./storage/client-settings";
import {
  botProfileName,
  defaultServerChoicePath,
  LYNXCE_CLOUD_ORIGIN,
  remoteFailurePrompt,
  ServerChoiceStore,
} from "./server/server-choice";
import {
  applyPreconfig,
  loadPreconfig,
  preconfigPaths,
  type EnterprisePreconfig,
} from "./server/enterprise-preconfig";
import { uiLocale } from "./ui-locale";
import {
  cloudOrigin,
  cloudSignInScript,
  isCloudAccessToken,
  pendingCloudSignInPath,
  savePendingCloudSignIn,
  takePendingCloudSignIn,
} from "./server/cloud-sign-in";
import { workspaceLogin } from "./server/workspace-login";
import { readLoginShellEnv, resolveOctopHome } from "./supervisor/shell-env";
import { reserveRandomPort } from "./supervisor/random-port";
import {
  bundledDashboardDir,
  classifyRuntime,
  portableZipName,
  extractPortableZip,
  installedRuntimeDir,
  type BundledPortable,
  type LocalRuntime,
} from "./supervisor/runtime-extractor";
import { compareVersions } from "./supervisor/version";
import { digestsEqual, sha256File } from "./supervisor/sha256";
import { buildSidecarEnv } from "./supervisor/process-tree";
import { SidecarSupervisor } from "./supervisor/sidecar";
import {
  contentTypeFor,
  isExternalLink,
  renderThemeErrorHtml,
  resolveActiveThemeRoot,
  resolveDashboardFile,
  resolveStaticPath,
  SERVICE_WORKER_RESET_JS,
} from "./protocol/static-handler";
import { isApiPath, sanitizeForwardHeaders, toBackendUrl } from "./protocol/stream-proxy";
import { WsRelay } from "./protocol/ws-relay";
import {
  channelHeadTag,
  manifestFromDownloadsResponse,
  platformAssetKey,
  selectRelease,
  type DownloadManifest,
  type SelectedRelease,
} from "./update/update-coordinator";
import { downloadToFile } from "./update/download";
import { installUpdate, planInstall, type InstallOutcome, type InstallerKind } from "./update/installer";
import {
  BOT_FEED_URL,
  botDownloadManifest,
  minimumSupported,
  releaseNotes,
  verifyBotManifest,
  type BotManifest,
} from "./update/bot-feed";
import { UpdateWindow } from "./windows/update-window";
import { BotUpdater } from "./update/bot-updater";
import {
  dashboardDevOrigin,
  readDashboardDev,
  startDashboardDevServer,
  stopDashboardDevServer,
} from "./dev/dashboard-dev-server";
import {
  formatAboutDetail,
  formatAboutOs,
  resolveGitStamp,
  windowsInstallScope,
} from "./windows/about-info";
import {
  windowsApplicationMenu,
  windowsMenuCommandId,
  windowsMenuModel,
  type WindowsMenuCommandId,
} from "./windows/app-menu";
import { DEEP_LINK_SCHEME, deepLinkPath, deepLinkPathFromArgv } from "./deep-link";
import { createEarlyWindow } from "./windows/early-window";
import { startComputerUseOverlay, stopComputerUseOverlay } from "./computer-use/overlay";
import { createMainWindow, installDashboardGuards } from "./windows/main-window";
import type { EarlyWindow } from "./windows/early-window";
import { isWindowOnScreen, presentWindows, shouldKeepWindowOnClose } from "./windows/present";
import { BotOrb } from "./windows/bot-orb";
import { CallFloat } from "./windows/call-float";
import { createRemoteWindow } from "./windows/remote-window";
import { ServerPicker } from "./windows/server-window";
import { openWechatLogin } from "./windows/wechat-login";
import { openWorkbuddyLogin } from "./windows/workbuddy-login";
import { isMacPermission, requestMacPermission } from "./mac-permissions";
import { sanitizeBadgeCount, sanitizeNotification, trayTooltip } from "./windows/attention";
import {
  shouldInstallSystemTray,
  trayExecutableFallback,
  trayIconCandidates,
  trayIconImagePath,
  trayMenuLabels,
  WINDOWS_APP_USER_MODEL_ID,
} from "./windows/tray";
import {
  applyNativeTheme,
  applyWindowChromeTheme,
  dashboardEntryUrl,
  PACKAGED_APP_ORIGIN,
  parseWindowChromeTheme,
  resolveWindowChromeTheme,
  usesCaptionOverlay,
  windowBackground,
} from "./windows/chrome";

const UPDATE_ENDPOINT = "https://octop.cloud/api/downloads";
// Packaged renderer origin. Local dev replaces this with the Vite origin before
// the relay starts, and the relay accepts upgrades only from that origin (§5.2).
const WINDOW_ORIGIN = "octop://app";
const PRELOAD_PATH = join(__dirname, "../preload/index.js");
const SPLASH_PATH = join(__dirname, "../renderer/splash.html");
const ERROR_PATH = join(__dirname, "../renderer/error.html");

// Resolve the product before Chromium opens storage or acquires its single-instance lock.
const packageInfo: unknown = app.isPackaged
  ? JSON.parse(readFileSync(join(app.getAppPath(), "package.json"), "utf8"))
  : undefined;
const botOnly = isBotProduct(app.isPackaged ? [] : process.argv, app.getName(), packageInfo);
const productName = botOnly ? BOT_PRODUCT_NAME : "Octop";
const chooseWorkspaceFlag = "--octop-choose-workspace";
const entryPath = botOnly ? BOT_HOME_PATH : "/";
// A Bot client path from an octop-bot:// link that arrived before a window could open it.
let pendingDeepPath: string | null = botOnly ? deepLinkPathFromArgv(process.argv) : null;
let showWorkspaceLogin = botOnly && process.argv.includes(chooseWorkspaceFlag);
if (botOnly) {
  app.setName(productName);
  if (!app.commandLine.hasSwitch("user-data-dir")) {
    const profile = join(app.getPath("appData"), botProfileName(BOT_PRODUCT_NAME, app.isPackaged));
    mkdirSync(profile, { recursive: true });
    app.setPath("userData", profile);
    app.setPath("sessionData", profile);
  }
}

interface PortableManifestFile {
  version: string;
  sha256: string;
}

let supervisor: SidecarSupervisor | null = null;
let settingsStore: ClientSettingsStore;
// §7 accounts: renews the Dashboard session without a password. Registered by
// the renderer once it holds a JWT; used whenever that JWT has expired.
let deviceSession: DeviceSessionClient | null = null;
// Resolved after `whenReady` — `app.getVersion()` must not run at module load.
let appVersion = "";
// §6.3 step 1: once an install is under way the proxy answers 503 so no new API
// request is admitted while Python shuts down.
let apiAdmissionClosed = false;
let updateWindow: UpdateWindow | null = null;
let updateInFlight = false;
let quitting = false;
// Default matches ClientSettingsStore. Boot and the settings IPC keep it current.
let closeBehavior: "quit" | "tray" = "tray";
// Windows notification area. Null until the icon is actually on screen.
let tray: Tray | null = null;
// Kept for the life of the tray. A resized bitmap is dropped from the
// notification area once the window hides, and a collected image goes blank.
let trayIcon: NativeImage | null = null;
// Set once the Dashboard has opened, so a later Dock click can open it again.
let dashboardOrigin: string | null = null;
let botOrb: BotOrb | null = null;
let callFloat: CallFloat | null = null;
// Octop Bot can run on a self-hosted server instead of its own local service.
let serverChoice: ServerChoiceStore | null = null;
let serverPicker: ServerPicker | null = null;
/** IT's octop-enterprise.json: the company server this app opens (and, locked, only that). */
let enterprisePreconfig: EnterprisePreconfig | null = null;
// Set when this launch shows a self-hosted server; no local service runs then.
let remoteOrigin: string | null = null;
let loginShellPath: string | undefined;
// Octop Bot background updates (packaged Bot builds only) and the last verified manifest.
let botUpdater: BotUpdater | null = null;
let botManifest: BotManifest | null = null;
// Current loopback port of the sidecar. Read per request (not captured), so a
// restart after a failed install can hand the proxy a new port.
let backendPort = 0;
// §5.2: WebSockets cannot ride the custom scheme, so the page dials this relay.
let wsRelay: WsRelay | null = null;
// Everything needed to (re)spawn the sidecar for this launch.
let backend: {
  interpreter: string;
  launchScript: string;
  cwd: string;
  octopHome: string;
  portableDir: string;
} | null = null;

// A custom scheme used as the renderer origin must be declared privileged
// BEFORE the app is ready, otherwise `octop://app/` is not treated as a
// standard/secure origin and fetch/XHR/CORS break.
protocol.registerSchemesAsPrivileged([
  {
    scheme: "octop",
    privileges: {
      standard: true,
      secure: true,
      supportFetchAPI: true,
      stream: true,
      corsEnabled: true,
    },
  },
]);

function resourcesRoot(): string {
  return app.isPackaged ? process.resourcesPath : join(__dirname, "../../resources");
}

function botWindowIcon(): string | undefined {
  if (!botOnly) return undefined;
  const names = process.platform === "win32"
    ? ["bot-icon.ico", "bot-icon.png", "icon.ico"]
    : ["bot-icon.png", "icon.png"];
  return names
    .map((name) => join(resourcesRoot(), name))
    .find((path) => existsSync(path));
}

function dashboardRoot(portableDir: string): string {
  const override = (process.env.OCTOP_DASHBOARD_DIR ?? "").trim();
  if (override) return override;
  return bundledDashboardDir(portableDir);
}

/** Map to the green-pack naming used by desktop/portable (`darwin-arm64`, …). */
function portablePlatformTag(): string {
  const arch = process.arch === "arm64" ? "arm64" : "amd64";
  if (process.platform === "darwin") return `darwin-${arch}`;
  if (process.platform === "win32") return `windows-${arch}`;
  return `linux-${arch}`;
}

function portableZipPath(): string {
  // CI places one zip at resources/portable.
  return join(resourcesRoot(), "portable", portableZipName(portablePlatformTag(), appVersion));
}

async function readBundledPortable(): Promise<BundledPortable> {
  const manifest = JSON.parse(
    await fs.readFile(join(resourcesRoot(), "portable", "portable-version.json"), "utf8"),
  ) as PortableManifestFile;
  return { version: manifest.version, sha256: manifest.sha256 };
}

async function readLocalRuntime(octopHome: string): Promise<LocalRuntime> {
  const versionPath = join(octopHome, "portable", "version.json");
  let version: string | null = null;
  try {
    const raw = JSON.parse(await fs.readFile(versionPath, "utf8")) as { version?: unknown };
    version = typeof raw.version === "string" ? raw.version : null;
  } catch {
    version = null;
  }
  const interpreterPath = join(octopHome, "portable", "runtime", process.platform === "win32" ? "python.exe" : "bin/python3");
  let interpreterExists = false;
  try {
    // X_OK, not F_OK. A previous extract could leave `python3` as a mode-0666
    // text file where the archive stored a symlink. The path exists, spawn
    // fails with EACCES, and a same-version launch would otherwise skip
    // extraction forever. On Windows X_OK is the same check as F_OK.
    await fs.access(interpreterPath, fsConstants.X_OK);
    interpreterExists = true;
  } catch {
    interpreterExists = false;
  }
  return { version, interpreterExists };
}

/**
 * The one product version (shell + Dashboard + runtime share a release). Read
 * the bundled portable manifest first, then the dev runtime, and only then fall
 * back to `package.json` — see `app-version.ts` for why the placeholder there
 * must not win.
 */
async function resolveProductVersion(): Promise<string> {
  return resolveAppVersion({
    readBundled: async () => (await readBundledPortable()).version,
    readDevRuntime: async () => {
      const dir = (process.env.OCTOP_PORTABLE_DIR ?? "").trim();
      if (!dir) return null;
      const raw = JSON.parse(await fs.readFile(join(dir, "version.json"), "utf8")) as {
        version?: unknown;
      };
      return typeof raw.version === "string" ? raw.version : null;
    },
    readPackage: () => app.getVersion(),
  });
}

async function writeLocalVersion(octopHome: string, version: string): Promise<void> {
  const dir = join(octopHome, "portable");
  await fs.mkdir(dir, { recursive: true });
  await fs.writeFile(join(dir, "version.json"), JSON.stringify({ version, sha256: "" }, null, 2), "utf8");
}

const starDocuments = new WeakMap<WebContents, ReturnType<typeof createGitHubStar>>();
let allowLocalStar: (url: string) => boolean = () => false;

function registerProtocol(staticRootDir: string, octopHome: string): void {
  let cachedStamp = "";
  let cachedTheme: ReturnType<typeof resolveActiveThemeRoot> | null = null;

  const fileMtime = (path: string): string => {
    try {
      return String(statSync(path).mtimeMs);
    } catch {
      return "";
    }
  };

  const resolveTheme = (): ReturnType<typeof resolveActiveThemeRoot> => {
    const envTheme = (process.env.OCTOP_THEME ?? "").trim();
    const configMtime = fileMtime(join(octopHome, "config.json"));
    const configUnchanged = cachedTheme !== null && cachedStamp.startsWith(`${envTheme}\0${configMtime}\0`);
    const probeId = envTheme || (configUnchanged ? cachedTheme?.themeId ?? "" : "");
    let manifestMtime = "";
    let indexMtime = "";
    if (probeId && probeId !== "default" && cachedTheme?.ok && cachedTheme.themeId === probeId) {
      manifestMtime = fileMtime(join(octopHome, "themes", probeId, "theme.json"));
      indexMtime = fileMtime(join(cachedTheme.root, "index.html"));
    }
    const stamp = [envTheme, configMtime, probeId, manifestMtime, indexMtime].join("\0");
    if (cachedTheme && cachedStamp === stamp && probeId) {
      return cachedTheme;
    }
    const resolved = resolveActiveThemeRoot({
      octopHome,
      builtinRoot: staticRootDir,
      envTheme: process.env.OCTOP_THEME,
      currentVersion: appVersion,
      readText: (abs) => {
        try {
          return readFileSync(abs, "utf8");
        } catch {
          return null;
        }
      },
      exists: existsSync,
    });
    let resolvedManifest = "";
    let resolvedIndex = "";
    if (resolved.ok && resolved.themeId !== "default") {
      resolvedManifest = fileMtime(join(octopHome, "themes", resolved.themeId, "theme.json"));
      resolvedIndex = fileMtime(join(resolved.root, "index.html"));
    }
    cachedTheme = resolved;
    cachedStamp = [envTheme, configMtime, resolved.themeId, resolvedManifest, resolvedIndex].join("\0");
    return resolved;
  };

  // Custom themes share octop://app with the bundled UI. Once a different
  // root has served code, a switch back must not elevate that document.
  let builtinOnly =
    app.isPackaged &&
    process.env.OCTOP_DESKTOP_GITHUB_STAR === "1" &&
    !process.env.OCTOP_DASHBOARD_DIR &&
    !process.env.OCTOP_PORTABLE_DIR;
  allowLocalStar = (url) => {
    if (!builtinOnly || apiAdmissionClosed) return false;
    const theme = resolveTheme();
    return (
      theme.ok &&
      theme.themeId === "default" &&
      theme.root === staticRootDir &&
      isStarDashboard(url, staticRootDir)
    );
  };

  let brandingQueue = Promise.resolve();
  let dockCustomized = false;
  const originalTray = trayIcon;
  protocol.handle("octop", async (request) => {
    const url = new URL(request.url);
    const pathname = url.pathname;

    if (isApiPath(pathname)) {
      if (apiAdmissionClosed) return new Response("update in progress", { status: 503 });
      const target = toBackendUrl(backendPort, pathname, url.search);
      const headers = sanitizeForwardHeaders(request.headers);
      headers["x-octop-proxy"] = "1";
      const response = await net.fetch(target, {
        method: request.method,
        headers,
        body: ["GET", "HEAD"].includes(request.method) ? undefined : request.body,
        // @ts-expect-error duplex is required for streaming request bodies in undici
        duplex: "half",
      });
      if (response.ok && (
        (pathname === "/api/branding" && request.method === "GET") ||
        (pathname === "/api/admin/app-config/branding" && request.method === "PUT")
      )) {
        const copy = response.clone();
        const port = backendPort;
        brandingQueue = brandingQueue.then(async () => {
          const snapshot = await syncStartupBranding(octopHome, copy, (slot) =>
            net.fetch(toBackendUrl(port, "/api/branding/image", "?slot=" + slot), { cache: "no-store" }),
          );
          const icon = snapshot.mark ? nativeImage.createFromDataURL(snapshot.mark) : null;
          if (app.dock && (icon || dockCustomized)) {
            app.dock.setIcon(icon ?? join(resourcesRoot(), "icon.png"));
            dockCustomized = Boolean(icon);
          }
          if (tray && originalTray && !tray.isDestroyed()) {
            const size = process.platform === "linux" ? 24 : 32;
            trayIcon = icon?.resize({ width: size, height: size }) ?? originalTray;
            tray.setImage(trayIcon);
          }
        }).catch(() => desktopLog().warn("Could not refresh startup branding"));
      }
      return response;
    }

    // Re-read config.json only when it, the manifest, or index.html changes.
    const theme = resolveTheme();
    if (!theme.ok || theme.themeId !== "default") builtinOnly = false;
    const swRequest = pathname === "/sw.js" || pathname === "sw.js";
    if (swRequest && theme.themeId !== "default") {
      const customSw = theme.ok ? join(theme.root, "sw.js") : "";
      if (!customSw || !existsSync(customSw)) {
        return new Response(SERVICE_WORKER_RESET_JS, {
          headers: {
            "content-type": "application/javascript",
            "cache-control": "no-store",
            "service-worker-allowed": "/",
          },
        });
      }
    }
    if (!theme.ok) {
      return new Response(
        renderThemeErrorHtml(theme.themeId, theme.error, join(octopHome, "config.json")),
        {
          status: 503,
          headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" },
        },
      );
    }

    // Escape stays forbidden. A client route with no file falls back to
    // index.html; otherwise View → Reload of /chat returns an empty page.
    if (!resolveStaticPath(theme.root, pathname)) {
      return new Response("forbidden", { status: 403 });
    }
    const filePath = resolveDashboardFile(theme.root, pathname, existsSync);
    if (!filePath) return new Response("not found", { status: 404 });
    // Serve via file URL so large assets stream instead of buffering in memory.
    return net.fetch(pathToFileURL(filePath).toString()).then((res) => {
      const out = new Response(res.body, { status: res.status, headers: res.headers });
      if (!out.headers.get("content-type")) out.headers.set("content-type", contentTypeFor(filePath));
      return out;
    });
  });
}

async function fetchUpdateManifest(): Promise<{ manifest: DownloadManifest; stableOnly: boolean }> {
  const settings = settingsStore.load();
  if (botOnly) {
    // Octop Bot has its own signed manifest; the upstream catalog lists another product.
    const [body, signature] = await Promise.all([fetchText(BOT_FEED_URL), fetchText(`${BOT_FEED_URL}.sig`)]);
    const verified = verifyBotManifest(body, signature);
    botManifest = verified;
    return { manifest: botDownloadManifest(verified, updateInstallId()), stableOnly: settings.stableOnly };
  }
  const res = await net.fetch(UPDATE_ENDPOINT, { cache: "no-store" });
  if (!res.ok) throw new Error(`downloads endpoint returned ${res.status}`);
  return {
    manifest: manifestFromDownloadsResponse(await res.json()),
    stableOnly: settings.stableOnly,
  };
}

async function fetchText(url: string): Promise<string> {
  const res = await net.fetch(url, { cache: "no-store" });
  if (!res.ok) throw new Error(`${url} returned ${res.status}`);
  return res.text();
}

/** Random per-install id: keeps this install in the same staged-rollout bucket. */
function updateInstallId(): string {
  const file = join(app.getPath("userData"), "update-state.json");
  try {
    const saved: unknown = JSON.parse(readFileSync(file, "utf8"));
    const id = (saved as { installId?: unknown } | null)?.installId;
    if (typeof id === "string" && id.length >= 8) return id;
  } catch {
    // First run or unreadable: start a new id below.
  }
  const id = randomUUID();
  try {
    writeFileSync(file, JSON.stringify({ installId: id }));
  } catch (err) {
    desktopLog().warn(`could not save update install id: ${errorMessageOf(err)}`);
  }
  return id;
}

async function resolveSelectedRelease(): Promise<SelectedRelease | null> {
  const { manifest, stableOnly } = await fetchUpdateManifest();
  return selectRelease(
    manifest,
    appVersion,
    platformAssetKey(process.platform, process.arch),
    stableOnly,
  );
}

function errorMessageOf(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

/** A JWT the shell will forward: non-empty, bounded, nothing else assumed. */
function isUsableAccessToken(value: unknown): value is string {
  return typeof value === "string" && value.length > 0 && value.length <= 4096;
}

async function showShellMessage(
  win: BrowserWindow | null,
  message: string,
  detail: string,
): Promise<void> {
  const options = { type: "info" as const, buttons: ["好"], message, detail, noLink: true };
  if (win) await dialog.showMessageBox(win, options);
  else await dialog.showMessageBox(options);
}

async function showShellError(
  win: BrowserWindow | null,
  message: string,
  detail: string,
): Promise<void> {
  const options = {
    type: "error" as const,
    buttons: ["好"],
    message,
    detail,
    noLink: true,
  };
  if (win) await dialog.showMessageBox(win, options);
  else await dialog.showMessageBox(options);
}

/** Temp staging area for installers — never inside OCTOP_HOME (user data). */
function updateDownloadDir(): string {
  return join(app.getPath("temp"), "octop-update");
}

function sendUpdateProgress(
  win: BrowserWindow | null,
  phase: ShellUpdatePhase,
  percent: number | null,
): void {
  if (!win || win.isDestroyed()) return;
  const bounded =
    percent == null || !Number.isFinite(percent)
      ? null
      : Math.max(0, Math.min(100, Math.round(percent)));
  win.webContents.send(IPC_CHANNELS.updateProgress, { phase, percent: bounded });
}

async function handOffToInstaller(kind: InstallerKind, path: string): Promise<void> {
  if (kind === "appimage") await fs.chmod(path, 0o755);
  if (process.platform === "win32" && (kind === "exe" || kind === "msi")) {
    // NSIS/MSI must replace the running shell: start the installer detached and
    // let this process exit right after (§6.3 step 3). The Bot's NSIS package
    // installs silently over the current install and starts the app again.
    const args = botOnly && kind === "exe" ? ["/S", "--updated", "--force-run"] : [];
    const installer = spawn(path, args, { detached: true, stdio: "ignore" });
    await new Promise<void>((resolve, reject) => {
      installer.once("error", reject);
      installer.once("spawn", resolve);
    });
    installer.unref();
    return;
  }
  const failure = await shell.openPath(path);
  if (failure) throw new Error(failure);
}

/** Upgrade wait. Same window as OCTOP_UPDATE_GRACE_SECONDS in installer.nsh. */
const UPDATE_STOP_GRACE_MS = 5 * 60 * 1000;

/** Stop Python cleanly and restart it when the installer never took over. */
async function restartBackend(win: BrowserWindow | null): Promise<void> {
  apiAdmissionClosed = false;
  const ready = supervisor?.isRunning() || await startBackend();
  if (ready) win?.webContents.reload();
}

/** A package is trusted when it matches the digest from the signed manifest. */
async function verifyPackage(selected: SelectedRelease, path: string): Promise<boolean> {
  const expected = selected.asset.sha256;
  // Bot packages always carry a digest; upstream assets never do (§6.1).
  if (!expected) return !botOnly;
  return digestsEqual(await sha256File(path), expected);
}

/** Where background downloads wait; separate from the install staging dir it clears. */
function botReadyDir(): string {
  return join(app.getPath("temp"), "octop-bot-update-ready");
}

async function runShellUpdate(
  win: BrowserWindow | null,
  selected: SelectedRelease,
  prefetched?: string,
): Promise<InstallOutcome> {
  updateInFlight = true;
  sendUpdateProgress(win, "downloading", 0);
  try {
    const dir = updateDownloadDir();
    // Start from an empty staging dir so an aborted earlier attempt cannot be
    // mistaken for (or re-used as) this download.
    await fs.rm(dir, { recursive: true, force: true });
    await fs.mkdir(dir, { recursive: true });
    let lastDownloadPercent = 0;
    const outcome = await installUpdate(selected, {
      download: async (plan) => {
        // A package downloaded in the background is used as is (verified again below).
        if (prefetched) return prefetched;
        const dest = join(dir, plan.filename);
        await downloadToFile(plan.url, dest, net.fetch, {
          onProgress: (received, total) => {
            if (total <= 0) return;
            win?.setProgressBar(received / total);
            const percent = Math.round((received / total) * 100);
            if (percent === lastDownloadPercent) return;
            lastDownloadPercent = percent;
            sendUpdateProgress(win, "downloading", percent);
          },
        });
        return dest;
      },
      // Upstream §6.1 assets carry no digest; their URL is already pinned to https
      // on an allowed host by isValidAssetUrl(). Bot packages must match the
      // SHA-256 in the signed manifest.
      verify: (path) => verifyPackage(selected, path),
      stopSidecar: async () => {
        // §6.3 step 1 — refuse new API admissions, then ask Python to exit.
        // Quit keeps the short default grace. An upgrade waits the same
        // OCTOP_UPDATE_GRACE_SECONDS the Windows installer waits for this
        // process, so a busy sidecar can still exit 0. The settings page
        // advances by elapsed time; Windows pulses the taskbar.
        apiAdmissionClosed = true;
        wsRelay?.closeConnections();
        if (!supervisor) return { clean: true, exitCode: null };
        win?.setProgressBar(process.platform === "win32" ? 2 : 1);
        sendUpdateProgress(win, "stopping", 0);
        const started = Date.now();
        let lastPercent = 0;
        const ticker = setInterval(() => {
          const elapsed = Date.now() - started;
          const percent = Math.min(99, Math.round((elapsed / UPDATE_STOP_GRACE_MS) * 100));
          if (percent === lastPercent) return;
          lastPercent = percent;
          sendUpdateProgress(win, "stopping", percent);
        }, 250);
        try {
          return await supervisor.stop(UPDATE_STOP_GRACE_MS);
        } finally {
          clearInterval(ticker);
        }
      },
      handOff: (kind, installerPath) => {
        sendUpdateProgress(win, "installing", 100);
        return handOffToInstaller(kind, installerPath);
      },
      onHandOffFailure: async () => {
        await restartBackend(win);
      },
    });
    if (!outcome.ok && outcome.reason === "unclean-exit") {
      await restartBackend(win);
    }
    return outcome;
  } finally {
    win?.setProgressBar(-1);
    updateInFlight = false;
  }
}

function starDocument(event: IpcMainInvokeEvent) {
  const { sender, senderFrame } = event;
  const service = starDocuments.get(sender);
  if (!service || !senderFrame) return null;
  const url = senderFrame.url;
  const valid = () =>
    !sender.isDestroyed() &&
    starDocuments.get(sender) === service &&
    senderFrame === sender.mainFrame &&
    senderFrame.url === url &&
    sender.isFocused() &&
    Boolean(BrowserWindow.fromWebContents(sender)?.isVisible()) &&
    allowLocalStar(url);
  return { service, valid };
}

// ---------------------------------------------------------------------------
// The shell checks in the background. The update window collects consent for
// downloading and, after verification, for opening the platform installer.

function chineseUi(): boolean {
  return uiLocale().toLowerCase().startsWith("zh");
}

function appWindow(): BrowserWindow | null {
  return BrowserWindow.getAllWindows().find(w => w !== botOrb?.window && w !== callFloat?.window && !updateWindow?.owns(w) && !w.isDestroyed()) ?? null;
}

/** True when the installed version is older than the manifest's `min_supported`. */
function belowMinimumSupported(): boolean {
  const floor = botManifest ? minimumSupported(botManifest) : null;
  if (!floor) return false;
  try {
    return compareVersions(appVersion, floor) < 0;
  } catch {
    return false;
  }
}

function startBotUpdater(): void {
  if (!botOnly || botUpdater) return;
  updateWindow = new UpdateWindow(botUpdateStatus, async version => {
    await botUpdater?.confirm(version);
  }, async version => {
    const state = botUpdater?.current;
    if (state?.kind === "ready" && state.release.tag === version) return applyBotUpdate();
  });
  botUpdater = new BotUpdater({
    select: resolveSelectedRelease,
    download: async (release, onProgress) => {
      if (new URL(release.asset.url).origin !== "https://dl.lynxce.cn") throw new Error("Unexpected update download host");
      const dir = botReadyDir();
      await fs.rm(dir, { recursive: true, force: true });
      await fs.mkdir(dir, { recursive: true });
      const dest = join(dir, planInstall(release).filename);
      await downloadToFile(release.asset.url, dest, (url, init) => net.fetch(url, { ...init, redirect: "error" }), { onProgress });
      return dest;
    },
    verify: (release, path) => verifyPackage(release, path),
    notifyReady: notifyBotUpdateReady,
    notifyAvailable: showBotUpdateWindow,
    onChange: (state) => {
      updateWindow?.changed(botUpdateStatus());
      if (state.kind === "downloading" && state.received > 0) return;
      refreshUpdateMenus();
      broadcastBotUpdateStatus();
    },
    log: (message) => desktopLog().info(message),
    setTimer: (run, ms) => setTimeout(run, ms),
    clearTimer: (handle) => clearTimeout(handle as ReturnType<typeof setTimeout>),
  });
  if (app.isPackaged) botUpdater.start();
}

function notifyBotUpdateReady(release: SelectedRelease): void {
  if (!Notification.isSupported()) return;
  const zh = chineseUi();
  const notice = new Notification({
    title: zh ? `Octop Bot ${release.tag} 已准备好` : `Octop Bot ${release.tag} is ready`,
    body: process.platform === "darwin"
      ? (zh ? "打开更新窗口以安装新版本。" : "Open the update window to install.")
      : (zh ? "打开更新窗口以重启并安装。" : "Open the update window to restart and install."),
  });
  notice.on("click", showBotUpdateWindow);
  notice.show();
}

function showBotUpdateWindow(): void {
  updateWindow?.show(uiLocale(), botWindowIcon());
}

/** The update state for the settings page. */
function botUpdateStatus(): BotUpdateStatus {
  const state = botUpdater?.current ?? { kind: "idle" as const };
  const release = "release" in state ? state.release : null;
  return {
    kind: state.kind,
    confirmationRequired: true,
    progress: state.kind === "downloading" ? { received: state.received, total: state.total, verifying: state.verifying } : undefined,
    currentVersion: appVersion,
    version: release?.tag ?? null,
    notes: release && botManifest ? releaseNotes(botManifest, release.tag, chineseUi()) || null : null,
    urgent: release !== null && belowMinimumSupported(),
    error: state.kind === "error" ? state.message : null,
  };
}

function broadcastBotUpdateStatus(): void {
  const status = botUpdateStatus();
  for (const win of BrowserWindow.getAllWindows()) {
    if (win === botOrb?.window || win === callFloat?.window || win.isDestroyed()) continue;
    win.webContents.send(IPC_CHANNELS.botUpdateChanged, status);
  }
}

/** Install the verified release after the user confirms in the update window. */
async function applyBotUpdate(): Promise<string | void> {
  if (updateInFlight) return;
  const win = appWindow();
  const zh = chineseUi();
  const state = botUpdater?.current;
  if (state?.kind !== "ready") return;
  if (!existsSync(state.path)) {
    botUpdater?.invalidatePackage(zh ? "安装包已被移除，请重新下载。" : "The installer was removed. Please download it again.");
    return;
  }
  const outcome = await runShellUpdate(win, state.release, state.path);
  if (!outcome.ok) {
    desktopLog().error(`update ${outcome.reason}: ${outcome.message}`);
    if (outcome.reason === "verify") {
      botUpdater?.invalidatePackage(zh ? "安装包校验失败，请重新下载。" : "Package verification failed. Please download it again.");
      return;
    }
    if (outcome.reason === "unclean-exit") return zh ? "后台服务未正常退出，安装已取消。请稍后重试。" : "The background service could not close cleanly. Please try again.";
    return outcome.message;
  }
  app.quit();
}

/** "Check for Updates…": check now, then offer the release with its notes. */
async function checkBotUpdatesNow(): Promise<void> {
  const win = appWindow();
  const zh = chineseUi();
  if (!botUpdater) return;
  const state = await botUpdater.check();
  if (state.kind === "error" && !state.release) {
    await showShellError(win, zh ? "检查更新失败" : "Update check failed", state.message);
  } else if (state.kind === "idle") {
    await showShellMessage(win, zh ? "已是最新版本" : "Up to date", appVersion);
  } else {
    showBotUpdateWindow();
  }
}

/** Menu entries for the update state: "Restart to update to X" or "Check for Updates…". */
function updateMenuItems(): MenuItemConstructorOptions[] {
  if (!botOnly) return [];
  const zh = chineseUi();
  const state = botUpdater?.current;
  if (state?.kind === "ready") {
    return [{ label: zh ? `安装更新 ${state.release.tag}…` : `Install update ${state.release.tag}…`, click: showBotUpdateWindow }];
  }
  if (state?.kind === "available") {
    return [{ label: zh ? `下载并更新到 ${state.release.tag}` : `Download and Update to ${state.release.tag}`, click: showBotUpdateWindow }];
  }
  if (state?.kind === "downloading") {
    return [{ label: zh ? "查看下载进度…" : "View download progress…", click: showBotUpdateWindow }];
  }
  const busy = state?.kind === "checking";
  return [{ label: zh ? "检查更新…" : "Check for Updates…", enabled: !busy, click: () => void checkBotUpdatesNow() }];
}

function refreshUpdateMenus(): void {
  if (remoteOrigin) installRemoteMenu();
  else installAppMenu(appVersion);
  if (process.platform === "linux" && tray && !tray.isDestroyed()) tray.setContextMenu(trayMenu());
}

function registerIpcHandlers(): void {
  ipcMain.handle(IPC_CHANNELS.githubStarCheck, (event) => {
    const doc = starDocument(event);
    return doc?.service.check(doc.valid) ?? { kind: "web" };
  });
  ipcMain.handle(IPC_CHANNELS.githubStarSubmit, (event, ticket: unknown) => {
    const doc = starDocument(event);
    return doc?.service.star(ticket, doc.valid) ?? "unknown";
  });
  ipcMain.on(IPC_CHANNELS.showBotOrb, () => botOrb?.show(true));
  // Settings → About: the same server picker as the menu's "Connect to a Server…".
  ipcMain.on(IPC_CHANNELS.openServerPicker, (event) => {
    serverPicker?.open(BrowserWindow.fromWebContents(event.sender));
  });
  ipcMain.on(IPC_CHANNELS.botNotify, (event, payload: unknown) => {
    const note = sanitizeNotification(payload);
    if (!note) return;
    showBotNotification(event.sender, note);
  });
  ipcMain.on(IPC_CHANNELS.botUnreadBadge, (_event, count: unknown) => {
    const total = sanitizeBadgeCount(count);
    app.setBadgeCount(total);
    tray?.setToolTip(trayTooltip(productName, total, uiLocale()));
  });
  ipcMain.handle(IPC_CHANNELS.botWechatLogin, (event, qrUrl: string, redirectUri: string) => {
    if (!botOnly) return Promise.resolve({ ok: false, reason: "failed" as const });
    return openWechatLogin(BrowserWindow.fromWebContents(event.sender), app.getLocale().toLowerCase().startsWith("zh"), qrUrl, redirectUri);
  });
  ipcMain.handle(IPC_CHANNELS.botWorkbuddyLogin, (event): Promise<WorkbuddyLoginResult> => {
    if (!botOnly) return Promise.resolve({ ok: false, reason: "failed" });
    const zh = uiLocale().toLowerCase().startsWith("zh");
    return openWorkbuddyLogin(BrowserWindow.fromWebContents(event.sender), zh);
  });
  ipcMain.handle(IPC_CHANNELS.botComputerPermission, (_event, kind: unknown): Promise<boolean> => {
    if (!botOnly || !isMacPermission(kind)) return Promise.resolve(false);
    return requestMacPermission(kind, {
      platform: process.platform,
      screenStatus: () => systemPreferences.getMediaAccessStatus("screen"),
      accessibilityTrusted: (prompt) => systemPreferences.isTrustedAccessibilityClient(prompt),
      touchScreenCapture: () =>
        desktopCapturer.getSources({ types: ["screen"], thumbnailSize: { width: 1, height: 1 } }),
      openSettings: (url) => shell.openExternal(url),
    });
  });
  ipcMain.on(IPC_CHANNELS.botRelaunch, () => {
    if (botOnly) restartApp();
  });
  ipcMain.handle(IPC_CHANNELS.botWorkspaceLogin, (event, method: string, body: Record<string, string>) => {
    const win = BrowserWindow.fromWebContents(event.sender);
    if (!win || !botOnly || remoteOrigin || !dashboardOrigin || event.senderFrame !== win.webContents.mainFrame || !event.senderFrame.url.startsWith(dashboardOrigin + "/"))
      throw new Error("Unavailable outside the local Bot window");
    return workspaceLogin(win, method, body);
  });
  ipcMain.handle(IPC_CHANNELS.openDirectoryPicker, async (event): Promise<string | null> => {
    const win = BrowserWindow.fromWebContents(event.sender);
    // The path is only meaningful to this computer's own service.
    if (!win || remoteOrigin || !dashboardOrigin || event.senderFrame !== win.webContents.mainFrame || !event.senderFrame.url.startsWith(dashboardOrigin + "/"))
      throw new Error("Unavailable outside the local Bot window");
    const picked = await dialog.showOpenDialog(win, { properties: ["openDirectory", "createDirectory"] });
    return picked.canceled ? null : (picked.filePaths[0] ?? null);
  });
  ipcMain.handle(IPC_CHANNELS.botUseCloud, (_event, accessToken: unknown): boolean => {
    // Only this computer's own page moves the app; a cloud page has no preload.
    if (!botOnly || remoteOrigin || !serverPicker || !isCloudAccessToken(accessToken)) return false;
    const origin = cloudOrigin();
    savePendingCloudSignIn(pendingCloudSignInPath(app.getPath("userData")), { origin, accessToken });
    serverPicker.switchTo(origin);
    return true;
  });
  ipcMain.handle(IPC_CHANNELS.getPlatformInfo,(): PlatformInfo => ({
    platform: process.platform as PlatformInfo["platform"],
    arch: process.arch,
    isDesktop: true,
  }));

  ipcMain.handle(IPC_CHANNELS.windowsMenuModel, () => {
    if (!usesCaptionOverlay()) return null;
    return windowsMenuModel(uiLocale(), botOnly);
  });
  ipcMain.handle(IPC_CHANNELS.windowsMenuInvoke, (event, id: unknown) => {
    const command = windowsMenuCommandId(id);
    if (!command || !usesCaptionOverlay()) return;
    const win = BrowserWindow.fromWebContents(event.sender);
    if (!win || win.isDestroyed()) return;
    runWindowsMenuCommand(win, command);
  });

  ipcMain.on(IPC_CHANNELS.windowMinimize, (event) => {
    linuxCaptionWindow(event.sender)?.minimize();
  });
  ipcMain.on(IPC_CHANNELS.windowToggleMaximize, (event) => {
    const win = linuxCaptionWindow(event.sender);
    if (!win) return;
    if (win.isMaximized()) win.unmaximize();
    else win.maximize();
  });
  ipcMain.on(IPC_CHANNELS.windowClose, (event) => {
    linuxCaptionWindow(event.sender)?.close();
  });
  ipcMain.handle(IPC_CHANNELS.windowIsMaximized, (event): boolean => {
    return linuxCaptionWindow(event.sender)?.isMaximized() ?? false;
  });

  ipcMain.handle(IPC_CHANNELS.clientSettingsGet, (): ClientSettings => settingsStore.load());
  ipcMain.handle(IPC_CHANNELS.clientSettingsSet, (_e, patch: Partial<ClientSettings>) => {
    const saved = settingsStore.save(patch);
    closeBehavior = saved.closeBehavior;
    // Changing release channels refreshes the offer.
    if (botUpdater && patch && "stableOnly" in patch) void botUpdater.check();
    return saved;
  });

  ipcMain.handle(IPC_CHANNELS.botUpdateState, (): BotUpdateStatus => botUpdateStatus());
  ipcMain.handle(IPC_CHANNELS.botUpdateCheck, async (): Promise<BotUpdateStatus> => {
    if (!botOnly) return botUpdateStatus();
    if (botUpdater) {
      const state = await botUpdater.check();
      if (state.kind === "available" || state.kind === "ready" || state.kind === "downloading") showBotUpdateWindow();
      return botUpdateStatus();
    }
    // Unpackaged dev build: no background updater, report the check only.
    try {
      const release = await resolveSelectedRelease();
      return { ...botUpdateStatus(), kind: release ? "available" : "idle", version: release?.tag ?? null };
    } catch (err) {
      return { ...botUpdateStatus(), kind: "error", error: errorMessageOf(err) };
    }
  });
  ipcMain.handle(IPC_CHANNELS.botUpdateApply, async (): Promise<void> => {
    if (botUpdater) showBotUpdateWindow();
  });

  // Synchronous on purpose: the renderer builds WebSocket URLs inside render
  // paths and cannot await (§5.2). Answers null (never the sidecar port) while
  // no relay is listening.
  ipcMain.on(IPC_CHANNELS.wsEndpoint, (event) => {
    event.returnValue = wsRelay?.endpoint ?? null;
  });

  ipcMain.handle(IPC_CHANNELS.checkForUpdates, async (): Promise<UpdateCheckResult> => {
    try {
      const { manifest, stableOnly } = await fetchUpdateManifest();
      const platform = platformAssetKey(process.platform, process.arch);
      // Channel head is what the page shows, even when it is not an upgrade.
      // The installable selection still has to be newer and carry a local asset.
      const listed = channelHeadTag(manifest, stableOnly);
      const selected = selectRelease(manifest, appVersion, platform, stableOnly);
      if (!selected) {
        return { status: "up-to-date", currentVersion: appVersion, latestVersion: listed, error: null };
      }
      return {
        status: "update-available",
        currentVersion: appVersion,
        latestVersion: selected.tag,
        error: null,
      };
    } catch (err) {
      return {
        status: "error",
        currentVersion: appVersion,
        latestVersion: null,
        error: errorMessageOf(err),
      };
    }
  });

  ipcMain.handle(IPC_CHANNELS.installUpdate, async (event) => {
    if (botOnly) return checkBotUpdatesNow();
    // The page already confirmed. Ignore every argument and re-select the
    // release here, so the renderer cannot name a package URL (§6.2).
    if (updateInFlight) return;
    const win = BrowserWindow.fromWebContents(event.sender) ?? BrowserWindow.getAllWindows()[0] ?? null;

    let selected: SelectedRelease | null;
    try {
      selected = await resolveSelectedRelease();
    } catch (err) {
      await showShellError(win, "检查更新失败", errorMessageOf(err));
      return;
    }
    if (!selected) {
      await showShellMessage(win, "已是最新版本", `当前版本 ${appVersion}。`);
      return;
    }

    const outcome = await runShellUpdate(win, selected);
    if (!outcome.ok) {
      sendUpdateProgress(win, "error", null);
      await showShellError(win, "升级失败", outcome.message);
      return;
    }
    // §6.3 step 3: the installer owns the rest — hand it our exit.
    app.quit();
  });

  ipcMain.handle(IPC_CHANNELS.sessionRegister, (_event, accessToken: unknown): Promise<boolean> => {
    if (!isUsableAccessToken(accessToken)) return Promise.resolve(false);
    return deviceSession?.register(accessToken) ?? Promise.resolve(false);
  });

  ipcMain.handle(IPC_CHANNELS.sessionRenew, (): Promise<IssuedSession | null> => {
    return deviceSession?.renew() ?? Promise.resolve(null);
  });

  ipcMain.handle(IPC_CHANNELS.sessionRevoke, (_event, accessToken: unknown): Promise<boolean> => {
    if (!isUsableAccessToken(accessToken)) return Promise.resolve(false);
    return deviceSession?.revoke(accessToken) ?? Promise.resolve(false);
  });

  // The page reports its theme so the native controls follow it; window buttons
  // themselves are native and never cross this bridge. The preference is also
  // the device setting the next Early Window paints from — the splash cannot
  // read the Dashboard's localStorage.
  ipcMain.on(IPC_CHANNELS.windowChromeTheme, (event, theme: unknown) => {
    const parsed = parseWindowChromeTheme(theme);
    if (!parsed) return;
    const win = BrowserWindow.fromWebContents(event.sender);
    if (win) applyWindowChromeTheme(win, parsed);
    if (parsed.scheme && settingsStore.load().themeBackground !== parsed.scheme) {
      settingsStore.save({ themeBackground: parsed.scheme });
    }
  });
}

/** Append the desktop log path so a packaged failure says where to look. */
function errorDetail(detail?: string): string | undefined {
  const path = desktopLog().path;
  const text = [detail, path ? `日志: ${path}` : ""].filter((line) => line).join("\n");
  return text || undefined;
}

/** Spawn the Python sidecar on a fresh loopback port and wait for health. */
async function startBackend(): Promise<boolean> {
  if (!backend) return false;
  const port = await reserveRandomPort();
  const env = buildSidecarEnv(process.env, {
    botOnly,
    octopHome: backend.octopHome,
    portableDir: backend.portableDir,
    port,
    bindHost: "127.0.0.1",
    loginShellPath,
  });
  backendPort = port;
  const sidecar = new SidecarSupervisor({
    executable: backend.interpreter,
    args: [backend.launchScript, "run"],
    env,
    cwd: backend.cwd,
    port,
    onExit: ({ code, signal, output }) => {
      const summary = `sidecar exited code=${code ?? "null"} signal=${signal ?? "null"}`;
      // A clean exit, or a stop this shell already asked for, is not a crash.
      if (quitting || (code === 0 && signal === null)) {
        desktopLog().info(summary);
        return;
      }
      desktopLog().error(summary);
      const tail = output.trim();
      if (tail) desktopLog().error(tail);
    },
  });
  supervisor = sidecar;
  desktopLog().info(`starting sidecar on 127.0.0.1:${port}`);
  sidecar.start();
  const ready = await sidecar.waitUntilReady();
  if (!ready) {
    desktopLog().error(`sidecar was not ready on 127.0.0.1:${port}`);
    // The exit handler already kept the tail when the process died. A timeout
    // leaves it running, so that tail still has to be written from here.
    if (sidecar.isRunning()) {
      const tail = sidecar.outputTail().trim();
      if (tail) desktopLog().error(tail);
    }
  }
  return ready;
}

function openExternal(url: string): void {
  if (isExternalLink(url)) void shell.openExternal(url);
}

/** Close-to-tray and the "backend ready" signal. Shared by the first window and a later one. */
function watchDashboardLifetime(win: BrowserWindow): void {
  win.once("closed", () => botOrb?.window?.destroy());
  win.webContents.on("did-start-navigation", (details) => {
    if (details.isMainFrame && !details.isSameDocument) starDocuments.delete(win.webContents);
  });
  win.on("close", (event) => {
    if (
      !shouldKeepWindowOnClose({
        platform: process.platform,
        closeBehavior,
        quitting,
        trayReady: tray !== null,
      })
    ) {
      return;
    }
    // Hide instead of destroy. macOS comes back from the Dock; Windows and
    // Linux come back from the tray icon. The next click shows this same
    // window rather than a fresh load.
    event.preventDefault();
    win.hide();
    // Hiding the last window makes Windows drop a bitmap tray icon. Put the
    // same image back so the notification area still has a way to reopen.
    if (tray && trayIcon && !tray.isDestroyed()) tray.setImage(trayIcon);
  });
  win.webContents.on("did-finish-load", () => {
    if (win.isDestroyed()) return;
    if (allowLocalStar(win.webContents.getURL())) {
      starDocuments.set(win.webContents, createGitHubStar());
    }
    win.webContents.send(IPC_CHANNELS.onBackendReady, { ok: true });
    botOrb?.show();
  });
}

/** Linux page-drawn caption buttons. Other platforms keep the native ones. */
function linuxCaptionWindow(sender: WebContents): BrowserWindow | null {
  if (process.platform !== "linux") return null;
  const win = BrowserWindow.fromWebContents(sender);
  if (!win || win.isDestroyed()) return null;
  return win;
}

/** Tell the page when maximize flips, so the glyph can switch to restore. */
function watchLinuxCaptionState(win: BrowserWindow): void {
  if (process.platform !== "linux") return;
  const publish = () => {
    if (win.isDestroyed() || win.webContents.isDestroyed()) return;
    win.webContents.send(IPC_CHANNELS.windowMaximized, win.isMaximized());
  };
  win.on("maximize", publish);
  win.on("unmaximize", publish);
}

function openDashboardWindow(appOrigin: string): BrowserWindow {
  dashboardOrigin = appOrigin;
  const chromeTheme = resolveWindowChromeTheme(settingsStore.load().themeBackground);
  const win = createMainWindow({
    preload: PRELOAD_PATH,
    theme: chromeTheme,
    backgroundColor: windowBackground(chromeTheme.mode),
    entryUrl: dashboardEntryUrl(chromeTheme.scheme ?? chromeTheme.mode, appOrigin, takeEntryPath()),
    appOrigin,
    botOnly,
    icon: botWindowIcon(),
    onNavigate: openExternal,
  });
  watchDashboardLifetime(win);
  watchLinuxCaptionState(win);
  return win;
}

/** Keep the splash window and load the Dashboard into it. */
function continueInEarlyWindow(early: EarlyWindow, appOrigin: string): void {
  dashboardOrigin = appOrigin;
  const win = early.browserWindow;
  if (win.isDestroyed()) {
    openDashboardWindow(appOrigin);
    return;
  }
  installDashboardGuards(win, { appOrigin, onNavigate: openExternal, botOnly });
  watchDashboardLifetime(win);
  const chromeTheme = resolveWindowChromeTheme(settingsStore.load().themeBackground);
  void win.loadURL(dashboardEntryUrl(chromeTheme.scheme ?? chromeTheme.mode, appOrigin, takeEntryPath()));
}

/**
 * Windows will not raise a window that was hidden while another app was
 * active. Briefly pinning it forces the foreground, then releases it.
 */
function raiseHiddenWindows(windows: readonly BrowserWindow[]): void {
  if (process.platform !== "win32") return;
  for (const win of windows) {
    if (win.isDestroyed()) continue;
    win.setAlwaysOnTop(true);
    win.show();
    win.focus();
    win.setAlwaysOnTop(false);
  }
}

function takeEntryPath(): string {
  if (showWorkspaceLogin) {
    showWorkspaceLogin = false;
    pendingDeepPath = null;
    return "/login/workspaces";
  }
  const path = pendingDeepPath ?? entryPath;
  pendingDeepPath = null;
  return path;
}

/** Open an octop-bot:// link in the Bot window, or keep it for the first window. */
function openDeepLink(url: string): void {
  const path = botOnly ? deepLinkPath(url) : null;
  if (!path) return;
  const origin = dashboardOrigin ?? remoteOrigin;
  const win = appWindow();
  if (!origin || !win) {
    pendingDeepPath = path;
    return;
  }
  revealAppWindow();
  if (path === BOT_HOME_PATH) {
    win.webContents.send(IPC_CHANNELS.botRechargeReturn);
    return;
  }
  const theme = resolveWindowChromeTheme(settingsStore.load().themeBackground);
  void win.loadURL(dashboardOrigin ? dashboardEntryUrl(theme.scheme ?? theme.mode, origin, path) : origin + path);
}

/** Dock click, tray click, and a second launch. Show what is already open, or open it. */
function revealAppWindow(): void {
  if (quitting) return;
  const windows = BrowserWindow.getAllWindows().filter(win => win !== botOrb?.window && win !== callFloat?.window && !updateWindow?.owns(win));
  if (presentWindows(windows) > 0) {
    // The click is the user asking for this app. Steal so a hidden window
    // comes forward even when another app was active.
    app.focus({ steal: true });
    raiseHiddenWindows(windows);
    const areas = screen.getAllDisplays().map((display) => display.workArea);
    if (areas.length === 0) return;
    for (const win of windows) {
      if (win.isDestroyed()) continue;
      if (!isWindowOnScreen(win.getBounds(), areas)) win.center();
    }
    return;
  }
  if (dashboardOrigin) openDashboardWindow(dashboardOrigin);
  else if (remoteOrigin) openRemoteWindow(remoteOrigin);
}

function showAboutDialog(version: string): void {
  const locale = uiLocale();
  const stamp = resolveGitStamp(readGitStamp, {
    commit: process.env.OCTOP_GIT_COMMIT,
    date: process.env.OCTOP_GIT_DATE,
  });
  void dialog.showMessageBox({
    type: "info",
    title: locale.toLowerCase().startsWith("zh") ? `关于 ${productName}` : `About ${productName}`,
    message: productName,
    icon: botWindowIcon(),
    detail: formatAboutDetail({
      version,
      setup: windowsInstallScope(process.execPath),
      commit: stamp.commit,
      date: stamp.date,
      electron: process.versions.electron ?? "",
      chromium: process.versions.chrome ?? "",
      node: process.versions.node ?? "",
      v8: process.versions.v8 ?? "",
      os: formatAboutOs(osType(), process.arch, osRelease()),
    }),
  });
}

/** Run one caption-menu command. Roles stay on the native menu for accelerators. */
function runWindowsMenuCommand(win: BrowserWindow, command: WindowsMenuCommandId): void {
  const contents = win.webContents;
  switch (command) {
    case "close":
      win.close();
      return;
    case "quit":
      app.quit();
      return;
    case "undo":
      contents.undo();
      return;
    case "redo":
      contents.redo();
      return;
    case "cut":
      contents.cut();
      return;
    case "copy":
      contents.copy();
      return;
    case "paste":
      contents.paste();
      return;
    case "delete":
      contents.delete();
      return;
    case "selectAll":
      contents.selectAll();
      return;
    case "reload":
      contents.reload();
      return;
    case "forceReload":
      contents.reloadIgnoringCache();
      return;
    case "toggleDevTools":
      contents.toggleDevTools();
      return;
    case "resetZoom":
      contents.setZoomLevel(0);
      return;
    case "zoomIn":
      contents.setZoomLevel(contents.getZoomLevel() + 1);
      return;
    case "zoomOut":
      contents.setZoomLevel(contents.getZoomLevel() - 1);
      return;
    case "togglefullscreen":
      win.setFullScreen(!win.isFullScreen());
      return;
    case "about":
      showAboutDialog(appVersion);
      return;
    case "settings":
      openBotSettings();
      return;
    case "server":
      serverPicker?.open(win);
      return;
  }
}

function installAppMenu(version: string): void {
  if (!usesCaptionOverlay()) {
    if (botOnly && process.platform === "darwin") {
      Menu.setApplicationMenu(Menu.buildFromTemplate([
        {
          label: BOT_PRODUCT_NAME,
          submenu: [
            { role: "about" },
            {
              label: uiLocale().startsWith("zh") ? "设置…" : "Settings…",
              accelerator: "Cmd+,",
              click: openBotSettings,
            },
            ...serverMenuItems(),
            ...updateMenuItems(),
            { type: "separator" },
            { role: "services" },
            { type: "separator" },
            { role: "hide" },
            { role: "hideOthers" },
            { role: "unhide" },
            { type: "separator" },
            { role: "quit" },
          ],
        },
        { role: "editMenu" },
        { role: "viewMenu" },
        { role: "windowMenu" },
      ]));
    }
    return;
  }
  const menu = windowsApplicationMenu(
    uiLocale(),
    () => showAboutDialog(version),
    botOnly ? openBotSettings : undefined,
    botOnly ? () => serverPicker?.open(BrowserWindow.getFocusedWindow()) : undefined,
  );
  Menu.setApplicationMenu(Menu.buildFromTemplate(menu));
}

/** OS notification for a new reply; clicking it opens that conversation. */
function showBotNotification(sender: WebContents, note: BotNotification): void {
  const win = BrowserWindow.fromWebContents(sender);
  if (!win || win.isDestroyed()) return;
  if (Notification.isSupported()) {
    const icon = botWindowIcon();
    const shown = new Notification({
      title: note.title,
      body: note.body,
      silent: note.silent === true,
      ...(icon && process.platform !== "darwin" ? { icon } : {}),
    });
    shown.on("click", () => {
      revealAppWindow();
      if (!sender.isDestroyed()) sender.send(IPC_CHANNELS.botNotificationOpen, note.target);
    });
    shown.show();
  }
  if (process.platform === "darwin") app.dock?.bounce("informational");
  else win.flashFrame(true);
}

function openBotSettings(): void {
  runBotShortcut("settings");
}

function runBotShortcut(action: BotShortcut | "settings" | "resume"): void {
  if (!botOnly || !dashboardOrigin) return;
  revealAppWindow();
  if (action === "resume") return;
  const win = appWindow();
  if (!win) return;
  const contents = win.webContents;
  const dispatch = () => {
    if (action === "settings") contents.send(IPC_CHANNELS.openBotSettings);
    else contents.send(IPC_CHANNELS.botShortcut, action);
  };
  if (contents.isLoadingMainFrame()) contents.once("did-finish-load", dispatch);
  else dispatch();
}

function readGitStamp(args: readonly string[]): string | null {
  const root = repoRootWithGit(app.getAppPath());
  if (!root) return null;
  try {
    const out = execFileSync("git", [...args], {
      cwd: root,
      encoding: "utf8",
      timeout: 2000,
      windowsHide: true,
    }).trim();
    return out || null;
  } catch {
    return null;
  }
}

function repoRootWithGit(start: string): string | null {
  let dir = start;
  for (let i = 0; i < 8; i += 1) {
    if (existsSync(join(dir, ".git"))) return dir;
    const parent = dirname(dir);
    if (parent === dir) return null;
    dir = parent;
  }
  return null;
}

/** Connect a local folder to the cloud Bots: Lynxce Cloud or the company server IT set up. */
function localDeviceItems(current: string | null, zh: boolean): MenuItemConstructorOptions[] {
  if (current !== LYNXCE_CLOUD_ORIGIN && current !== enterprisePreconfig?.server) return [];
  return [
    { label: zh ? "连接本机文件夹…" : "Connect a local folder…", click: () => {
      const win = BrowserWindow.getFocusedWindow();
      if (win) void connectLocalDevice(win, zh).catch((error: Error) => dialog.showErrorBox(
        zh ? "本机连接" : "Desktop connection", error.message,
      ));
    } },
    { label: zh ? "断开本机连接" : "Disconnect this desktop", click: disconnectLocalDevice },
  ];
}

/** "Server" submenu: this computer's service, recent self-hosted servers, or a new one. */
function serverMenuItems(): MenuItemConstructorOptions[] {
  if (!botOnly || !serverChoice) return [];
  const zh = uiLocale().startsWith("zh");
  const { current, recent } = serverChoice.load();
  if (enterprisePreconfig?.lock) {
    const host = new URL(enterprisePreconfig.server).host;
    return [
      { label: enterprisePreconfig.name ? `${enterprisePreconfig.name} · ${host}` : host, enabled: false },
      ...localDeviceItems(current, zh),
    ];
  }
  return [
    {
      label: zh ? "服务器" : "Server",
      submenu: [
        {
          label: zh ? "本机服务" : "This computer",
          type: "radio",
          checked: current === null,
          click: () => serverPicker?.switchTo(null),
        },
        {
          label: zh ? "灵策云" : "Lynxce Cloud",
          type: "radio",
          checked: current === LYNXCE_CLOUD_ORIGIN,
          click: () => serverPicker?.switchTo(LYNXCE_CLOUD_ORIGIN),
        },
        ...localDeviceItems(current, zh),
        ...recent.filter((origin) => origin !== LYNXCE_CLOUD_ORIGIN).map((origin): MenuItemConstructorOptions => ({
          label: new URL(origin).host,
          type: "radio",
          checked: current === origin,
          click: () => serverPicker?.switchTo(origin),
        })),
        { type: "separator" },
        {
          label: zh ? "连接自建服务器…" : "Connect to a Server…",
          click: () => serverPicker?.open(BrowserWindow.getFocusedWindow()),
        },
      ],
    },
  ];
}

/** Quit and start again, so the next launch picks up the chosen server. */
function restartApp(chooseWorkspace = false): void {
  const args = process.argv.slice(1).filter((arg) => arg !== chooseWorkspaceFlag);
  if (chooseWorkspace) args.push(chooseWorkspaceFlag);
  app.relaunch({ args });
  app.quit();
}

function openRemoteWindow(origin: string): BrowserWindow {
  const chromeTheme = resolveWindowChromeTheme(settingsStore.load().themeBackground);
  const signIn = takePendingCloudSignIn(pendingCloudSignInPath(app.getPath("userData")), origin);
  const win = createRemoteWindow({
    origin,
    backgroundColor: windowBackground(chromeTheme.mode),
    icon: botWindowIcon(),
    onNavigate: openExternal,
    onLoadFailed: (description) => void showRemoteFailure(win, origin, description),
  });
  if (origin === cloudOrigin()) {
    let installingSession = Boolean(signIn);
    const contents = win.webContents;
    const returnIfSignedOut = async () => {
      if (installingSession || quitting || contents.isDestroyed()) return;
      const url = contents.getURL();
      if (!url) return;
      const landing = new URL(url);
      if (landing.origin !== origin || ![BOT_HOME_PATH, "/login"].includes(landing.pathname)) return;
      // Only ask whether a session exists. The cloud page has no preload or shell privileges.
      const signedOut = await contents.executeJavaScript(
        '!localStorage.getItem("auth_token") && !sessionStorage.getItem("auth_token")',
      ).catch(() => false);
      if (signedOut && !quitting && !contents.isDestroyed() && contents.getURL() === url && serverChoice?.load().current === origin) {
        serverChoice.select(null);
        restartApp(true);
      }
    };
    contents.on("did-navigate-in-page", (_event, _url, mainFrame) => {
      if (mainFrame) void returnIfSignedOut();
    });
    contents.on("did-finish-load", () => {
      if (installingSession && signIn && new URL(contents.getURL()).origin === origin) {
        void contents.executeJavaScript(cloudSignInScript(signIn)).finally(() => {
          installingSession = false;
          void returnIfSignedOut();
        }).catch(() => undefined);
      } else {
        void returnIfSignedOut();
      }
    });
  }
  if (pendingDeepPath) {
    const path = pendingDeepPath;
    pendingDeepPath = null;
    void win.loadURL(origin + path);
  }
  win.on("close", (event) => {
    if (!shouldKeepWindowOnClose({ platform: process.platform, closeBehavior, quitting, trayReady: tray !== null })) return;
    event.preventDefault();
    win.hide();
  });
  return win;
}

/** The self-hosted server didn't answer: retry, go back to this computer's service, or pick another. */
async function showRemoteFailure(win: BrowserWindow, origin: string, description: string): Promise<void> {
  if (win.isDestroyed()) return;
  if (!win.isVisible()) win.show();
  const prompt = remoteFailurePrompt(
    origin,
    description,
    uiLocale().toLowerCase().startsWith("zh"),
    enterprisePreconfig?.lock === true,
  );
  const { response } = await dialog.showMessageBox(win, {
    type: "warning",
    message: prompt.message,
    detail: prompt.detail,
    buttons: prompt.buttons,
    defaultId: prompt.defaultId,
    cancelId: prompt.cancelId,
  });
  if (win.isDestroyed()) return;
  const action = prompt.actions[response] ?? "retry";
  if (action === "retry") void win.loadURL(origin + BOT_HOME_PATH);
  else if (action === "quit") app.quit();
  else if (action === "local") serverPicker?.switchTo(null);
  else serverPicker?.open(win);
}

/** Native menus while showing a self-hosted server: its page draws no desktop menu of its own. */
function installRemoteMenu(): void {
  const zh = uiLocale().startsWith("zh");
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    {
      label: BOT_PRODUCT_NAME,
      submenu: [
        ...(process.platform === "darwin" ? [{ role: "about" as const }, { type: "separator" as const }] : []),
        ...serverMenuItems(),
        ...updateMenuItems(),
        { type: "separator" },
        { role: "quit", label: zh ? "退出" : undefined },
      ],
    },
    { role: "editMenu" },
    { role: "viewMenu" },
    { role: "windowMenu" },
  ]));
}

function trayMenu(): Menu {
  const labels = trayMenuLabels(uiLocale(), botOnly);
  return Menu.buildFromTemplate([
    { label: labels.show, click: () => revealAppWindow() },
    ...(botOnly && !remoteOrigin ? [{ label: uiLocale().startsWith("zh") ? "显示桌面悬浮球" : "Show floating button", click: () => botOrb?.show(true) }] : []),
    ...serverMenuItems(),
    ...updateMenuItems(),
    { type: "separator" },
    { label: labels.quit, click: () => app.quit() },
  ]);
}

/** Notification-area icon. Left click and "show" open the window; "quit" exits. */
async function installSystemTray(): Promise<void> {
  if (tray || !shouldInstallSystemTray(process.platform)) return;
  const candidates = trayIconCandidates({
    botOnly,
    platform: process.platform,
    isPackaged: app.isPackaged,
    resourcesDir: resourcesRoot(),
    execPath: process.execPath,
  });
  const icon = await loadTrayIcon(candidates);
  if (!icon) {
    desktopLog().warn(`tray icon missing: ${candidates.join(", ")}`);
    return;
  }
  // Pass the Windows ico through unchanged. Resizing it to one 32px bitmap is
  // what Windows removes from the notification area when the window is hidden.
  // The Linux panel wants a small PNG; a full app icon is dropped or drawn huge.
  trayIcon = process.platform === "linux" ? icon.resize({ width: 24, height: 24 }) : icon;
  const created = new Tray(trayIcon);
  created.setToolTip(productName);
  // Left click opens the window. The menu stays on right click so a left
  // click is not swallowed by the context menu on Windows. Linux panels open
  // the menu from the icon, so the same menu has to be the context menu.
  created.on("click", () => revealAppWindow());
  created.on("double-click", () => revealAppWindow());
  // Built on each open so the update entry shows the current state.
  if (process.platform === "linux") created.setContextMenu(trayMenu());
  else created.on("right-click", () => created.popUpContextMenu(trayMenu()));
  tray = created;
  desktopLog().info("tray icon ready");
}

/**
 * The bundled ico first. `createFromPath` cannot read an icon out of an exe,
 * so a packaged build with no loose ico uses the Shell icon instead.
 */
async function loadTrayIcon(candidates: readonly string[]): Promise<NativeImage | null> {
  const imagePath = trayIconImagePath(candidates, existsSync);
  if (imagePath) {
    const loaded = nativeImage.createFromPath(imagePath);
    if (!loaded.isEmpty()) return loaded;
    desktopLog().warn(`tray icon unreadable: ${imagePath}`);
  }
  const executable = trayExecutableFallback(candidates);
  if (!executable) return null;
  try {
    const icon = await app.getFileIcon(executable, { size: "small" });
    return icon.isEmpty() ? null : icon;
  } catch (err) {
    desktopLog().warn(
      `tray icon from executable failed: ${err instanceof Error ? err.message : String(err)}`,
    );
    return null;
  }
}

function destroySystemTray(): void {
  tray?.destroy();
  tray = null;
  trayIcon = null;
}

async function boot(): Promise<void> {
  const gotLock = app.requestSingleInstanceLock();
  if (!gotLock) {
    app.quit();
    return;
  }

  if (process.platform === "win32") {
    if (botOnly) {
      // Explorer otherwise groups the development windows under electron.exe.
      const appId = app.isPackaged ? "com.tencent.octop.bot" : "com.tencent.octop.bot.dev";
      const launcher = join(app.getAppPath(), "scripts", "run-dev.ps1");
      app.setAppUserModelId(appId);
      app.on("browser-window-created", (_event, win) => {
        win.setAppDetails({
          appId,
          appIconPath: join(resourcesRoot(), "bot-icon.ico"),
          relaunchCommand: app.isPackaged ? `"${process.execPath}"` : `powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "${launcher}" -Bot -NoBuild`,
          relaunchDisplayName: productName,
        });
      });
    } else {
      app.setAppUserModelId(WINDOWS_APP_USER_MODEL_ID);
    }
  }
  // Packaged builds only: a dev run must not take the scheme from the installed app.
  if (botOnly && app.isPackaged) app.setAsDefaultProtocolClient(DEEP_LINK_SCHEME);

  // Resolve the same home for the startup image and the sidecar. GUI apps
  // on macOS and Linux may only receive OCTOP_HOME from the login shell.
  const loginEnv: Promise<NodeJS.ProcessEnv> =
    process.platform === "win32" ? Promise.resolve({}) : readLoginShellEnv(process.env.SHELL);
  appVersion = await resolveProductVersion();
  if (botOnly && process.platform === "darwin") {
    const iconPath = botWindowIcon();
    app.setAboutPanelOptions({ applicationName: productName, applicationVersion: appVersion, iconPath });
    if (iconPath && !app.isPackaged) app.dock?.setIcon(iconPath);
  }
  if (botOnly) {
    const choicePath = defaultServerChoicePath(app.getPath("userData"));
    serverChoice = new ServerChoiceStore(choicePath);
    const firstLaunch = !existsSync(choicePath);
    const preconfig = loadPreconfig(preconfigPaths(process.platform, process.env));
    if (preconfig && !preconfig.ok) {
      console.warn(`[enterprise] ignoring ${preconfig.path}: ${preconfig.reason}`);
    }
    enterprisePreconfig = preconfig?.ok ? preconfig.preconfig : null;
    setLocalDeviceOrigins(enterprisePreconfig ? [enterprisePreconfig.server] : []);
    if (firstLaunch && !enterprisePreconfig) {
      showWorkspaceLogin ||= !pendingDeepPath;
      serverChoice.select(null);
    }
    serverPicker = new ServerPicker({
      store: serverChoice,
      restart: restartApp,
      icon: botWindowIcon(),
      allowLoopback: !app.isPackaged,
      locked: enterprisePreconfig?.lock === true,
    });
    if (enterprisePreconfig) {
      remoteOrigin = applyPreconfig(serverChoice, enterprisePreconfig, firstLaunch);
    } else {
      // A loopback server left by a development run: start on this computer, without asking.
      remoteOrigin = (app.isPackaged ? serverChoice.dropLoopback() : serverChoice.load()).current;
    }
  }
  if (remoteOrigin) installRemoteMenu();
  else installAppMenu(appVersion);

  settingsStore = new ClientSettingsStore(defaultClientSettingsPath(app.getPath("userData")));
  const settings = settingsStore.load();
  closeBehavior = settings.closeBehavior;
  // Apply the source before resolving, so a stored "system" reads the OS
  // preference rather than whatever an earlier explicit source left behind.
  applyNativeTheme({
    mode: settings.themeBackground === "dark" ? "dark" : "light",
    scheme: settings.themeBackground,
  });
  const chromeTheme = resolveWindowChromeTheme(settings.themeBackground);

  if (remoteOrigin) {
    // A self-hosted server: no local runtime, sidecar or Dashboard bridge on this launch.
    installDesktopLog(resolveOctopHome(process.env, await loginEnv, undefined, botOnly));
    desktopLog().info(`desktop ${appVersion} server=${remoteOrigin}`);
    await installSystemTray();
    openRemoteWindow(remoteOrigin);
    startBotUpdater();
    return;
  }

  const loginShellEnv = await loginEnv;
  loginShellPath = loginShellEnv.PATH;
  const octopHome = resolveOctopHome(process.env, loginShellEnv, undefined, botOnly);
  const branding = await loadStartupBranding(octopHome);
  const early = createEarlyWindow({
    branding,
    splashFile: SPLASH_PATH,
    errorFile: ERROR_PATH,
    version: appVersion,
    // Same preload as the Dashboard: this window loads that page next, and a
    // BrowserWindow cannot swap its preload.
    preload: PRELOAD_PATH,
    theme: chromeTheme,
    botOnly,
    icon: botWindowIcon(),
  });
  watchLinuxCaptionState(early.browserWindow);

  installDesktopLog(octopHome);
  desktopLog().info(`desktop ${appVersion} home=${octopHome}`);
  await installSystemTray();
  // The backend marks computer use turns under <home>/run; show the takeover overlay.
  startComputerUseOverlay(octopHome, productName);

  // Local dev escape hatch: point at an already-extracted runtime (e.g. the one
  // `pnpm dev:runtime` writes to .dev-runtime) and skip bundling/extraction.
  // Packaged Windows (NSIS → resources/sidecar) and macOS (expanded before
  // signing → resources/portable) already contain the tree; do not unzip again.
  const devPortableDir = (process.env.OCTOP_PORTABLE_DIR ?? "").trim();
  let portableDir = devPortableDir;
  if (!portableDir) {
    const installed = installedRuntimeDir(resourcesRoot(), process.platform, existsSync);
    if (installed) {
      portableDir = installed;
      desktopLog().info(`runtime installed at ${installed}`);
    }
  }

  // A package that still ships only the zip (not the Win/mac/Linux installers):
  // version guard (§2.3) then atomic extract into OCTOP_HOME. Must run BEFORE spawning Python.
  if (!portableDir) {
    portableDir = join(octopHome, "portable");
    try {
      const bundled = await readBundledPortable();
      const local = await readLocalRuntime(octopHome);
      const decision = classifyRuntime(bundled, local, compareVersions);

      desktopLog().info(
        `runtime ${decision.action} (${decision.reason}) bundled=${bundled.version} local=${local.version ?? "none"}`,
      );
      if (decision.action === "stop") {
        early.showError({
          message: `检测到本机运行时版本为 ${decision.localVersion}，当前安装的是 ${bundled.version}。这是手动覆盖安装的旧版，已停止启动，并保留了现有运行时。`,
          detail: errorDetail(`运行时目录: ${portableDir}`),
        });
        return;
      }

      if (decision.action === "extract" || decision.action === "replace") {
        const zip = portableZipPath();
        const digest = await sha256File(zip);
        if (digest !== bundled.sha256) {
          desktopLog().error(`portable zip sha256 mismatch file=${zip}`);
          early.showError({
            message: "随包运行时校验失败（SHA-256 不匹配），为避免执行被篡改的文件，已停止启动。",
            detail: errorDetail(`文件: ${zip}\n期望: ${bundled.sha256}\n实际: ${digest}`),
          });
          return;
        }
        extractPortableZip(zip, portableDir);
        await writeLocalVersion(octopHome, bundled.version);
      }
    } catch (err) {
      const detail = err instanceof Error ? err.message : String(err);
      desktopLog().error(`portable runtime preparation failed: ${detail}`);
      early.showError({
        message: "准备便携运行时（解压或校验）时出错，已停止启动。",
        detail: errorDetail(detail),
      });
      return;
    }
  }

  const interpreter = join(portableDir, "runtime", process.platform === "win32" ? "python.exe" : "bin/python3");
  backend = {
    interpreter,
    launchScript: join(portableDir, "launch.py"),
    cwd: portableDir,
    octopHome,
    portableDir,
  };

  // §7 accounts: the device credential lives in the data root, next to the
  // database it unlocks, and only the main process ever sees it.
  const cipher = safeStorageCipher();
  await warnIfKeychainUnavailable(cipher);
  const credentialStore = new DeviceCredentialStore(octopHome, cipher);
  try {
    // v1 could leave a plaintext credential behind; this is the only place that
    // adopts it — re-encrypting when a keychain exists, deleting it otherwise.
    await credentialStore.migrate();
  } catch (err) {
    desktopLog().warn(`[desktop] device credential migration failed: ${String(err)}`);
  }
  deviceSession = new DeviceSessionClient({
    store: credentialStore,
    baseUrl: () => (apiAdmissionClosed || !backendPort ? null : `http://127.0.0.1:${backendPort}`),
    label: `${process.platform}-${process.arch}`,
  });

  registerProtocol(dashboardRoot(portableDir), octopHome);
  registerIpcHandlers();

  // §5.2: the page learns only this relay's ephemeral port, never the sidecar's.
  // A bind failure must not abort the launch — the Dashboard then finds no
  // endpoint and falls back to its page-origin URLs, i.e. no live streams.
  const dashboardDev = app.isPackaged ? null : readDashboardDev(process.env);
  const windowOrigin = dashboardDev ? dashboardDevOrigin(dashboardDev.port) : WINDOW_ORIGIN;
  wsRelay = new WsRelay({
    backendPort: () => (apiAdmissionClosed || !backendPort ? 0 : backendPort),
    allowedOrigin: windowOrigin,
  });
  try {
    await wsRelay.start();
  } catch (err) {
    desktopLog().warn(`[desktop] websocket relay unavailable: ${errorMessageOf(err)}`);
    wsRelay = null;
  }

  const ready = await startBackend();
  if (!ready) {
    early.showError({
      message: "Python 后端未能就绪（健康检查超时或进程提前退出）。请查看日志后重试。",
        detail: errorDetail(
          backend ? `启动器: ${backend.launchScript}\n端口: 127.0.0.1:${backendPort}` : undefined,
        ),
    });
    return;
  }

  if (dashboardDev) {
    try {
      desktopLog().info(`[dev] dashboard hot reload at ${windowOrigin}`);
      await startDashboardDevServer({
        sourceDir: dashboardDev.sourceDir,
        port: dashboardDev.port,
        apiPort: backendPort,
      });
    } catch (err) {
      const detail = err instanceof Error ? err.message : String(err);
      desktopLog().error(`dashboard dev server failed: ${detail}`);
      early.showError({
        message: "仪表盘开发服务器没有起来，页面无法热更新。",
        detail: errorDetail(detail),
      });
      return;
    }
  }

  // Stay in the splash window. Closing it and opening another one is the
  // flash the user sees when "正在准备本地服务" finishes.
  const appOrigin = dashboardDev ? windowOrigin : PACKAGED_APP_ORIGIN;
  if (botOnly) botOrb = new BotOrb(runBotShortcut);
  if (botOnly) callFloat = new CallFloat();
  startBotUpdater();
  continueInEarlyWindow(early, appOrigin);
}

app.whenReady().then(boot).catch((err) => {
  desktopLog().error(`octop-desktop boot failed: ${err instanceof Error ? (err.stack ?? err.message) : String(err)}`);
  app.quit();
});

app.on("second-instance", (_event, argv) => {
  const link = argv.find((arg) => arg.startsWith(`${DEEP_LINK_SCHEME}://`));
  if (link) openDeepLink(link);
  else revealAppWindow();
});

// macOS delivers octop-bot:// links here, also on a cold start before ready.
app.on("open-url", (event, url) => {
  event.preventDefault();
  openDeepLink(url);
});

// macOS emits this for a Dock click. With no listener the process stays in the
// Dock after the window is closed or hidden, and the click does nothing.
app.on("activate", () => {
  revealAppWindow();
});

app.on("before-quit", (event) => {
  if (quitting) return;
  botUpdater?.stop();
  destroySystemTray();
  stopComputerUseOverlay();
  const sidecar = supervisor;
  const relay = wsRelay;
  // Set before any return: a server-window close handler reads it, and with
  // closeBehavior "tray" it would otherwise hide the window and cancel the
  // quit (remote mode has neither a sidecar nor a relay).
  quitting = true;
  if (!sidecar && !relay) return;
  // §3.4: the sidecar runs in its own process group, so quitting without
  // waiting would orphan Python. Give it the grace window, then really quit.
  event.preventDefault();
  // Close the relay first: nothing may attach to a sidecar that is shutting
  // down, and its listening socket would keep the process alive otherwise.
  void (async () => {
    stopDashboardDevServer();
    await relay?.stop();
    await sidecar?.stop();
  })()
    .catch((err) =>
      desktopLog().error(
        `octop-desktop quit failed: ${err instanceof Error ? (err.stack ?? err.message) : String(err)}`,
      ),
    )
    .finally(() => app.quit());
});

app.on("window-all-closed", () => {
  // darwin + tray keeps the process so the Dock icon can open the window again.
  // Windows and Linux hide the dashboard window instead of closing it, so this
  // does not fire for that button. A real close (the splash, or closeBehavior
  // quit) still exits.
  if (process.platform !== "darwin" || closeBehavior === "quit") app.quit();
});

/**
 * Terminal Ctrl+C, `kill`, an IDE stop button and a service manager all send a
 * signal rather than a quit event, and the default action kills the shell
 * outright — `before-quit` never runs, so the sidecar survives as an orphan.
 * Python is spawned detached (§3.1) precisely so it is not in the terminal's
 * process group, which means the shell is the only one who can reap it.
 */
let signalReceived = 0;

async function shutdownFromSignal(signal: NodeJS.Signals): Promise<void> {
  signalReceived += 1;
  if (signalReceived > 1) {
    // Second Ctrl+C: the user wants out now, do not wait for the grace window.
    app.exit(0);
    return;
  }
  desktopLog().warn(`[desktop] ${signal} received — stopping the Python sidecar…`);
  // Keep `before-quit` from preventDefault-ing into a second stop attempt; the
  // exit below is deliberate and must not be deferred again.
  quitting = true;
  destroySystemTray();
  try {
    stopDashboardDevServer();
    await wsRelay?.stop();
    await supervisor?.stop();
  } catch (err) {
    desktopLog().error(
      `octop-desktop shutdown failed: ${err instanceof Error ? (err.stack ?? err.message) : String(err)}`,
    );
  } finally {
    // `app.exit` skips `before-quit`/`will-quit`, so nothing can keep the
    // process alive after Python is gone.
    app.exit(0);
  }
}

for (const signal of ["SIGINT", "SIGTERM", "SIGHUP"] as const) {
  // Ctrl+C in a dev terminal is a normal way to stop the app, so exit 0 instead
  // of 130: pnpm prints "ELIFECYCLE Command failed" for non-zero exits.
  process.on(signal, () => void shutdownFromSignal(signal));
}

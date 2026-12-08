import {
  BrowserWindow,
  app,
  ipcMain,
  screen,
  type Point,
  type Rectangle,
} from "electron";
import { existsSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { IPC_CHANNELS, type CallFloatState } from "../../shared/ipc-contract";
import { desktopLog } from "../log/desktop-log";
import { uiLocale } from "../ui-locale";
import { sanitizeCallFloatState, shouldShowCallFloat } from "./call-float-state";

const WIDTH = 192;
const HEIGHT = 244;
const MARGIN = 16;
/** Focus moving between the app's own windows blurs for a moment; don't flash the window. */
const SHOW_DELAY_MS = 250;
const OWNER_EVENTS = ["blur", "focus", "minimize", "restore", "hide", "show"] as const;

function within(point: Point, area: Rectangle): Point {
  return {
    x: Math.round(Math.max(area.x, Math.min(point.x, area.x + area.width - WIDTH))),
    y: Math.round(Math.max(area.y, Math.min(point.y, area.y + area.height - HEIGHT))),
  };
}

/**
 * The always-on-top call window (like WeChat's): shown while a voice call runs
 * and the main window is minimized or in the background. Mute and hang up go
 * back to the page; a click on the window brings the main window back.
 */
export class CallFloat {
  window: BrowserWindow | null = null;
  private owner: BrowserWindow | null = null;
  private state: CallFloatState | null = null;
  private position?: Point;
  private dragStart?: Rectangle;
  private showTimer?: ReturnType<typeof setTimeout>;
  private readonly file = join(app.getPath("userData"), "call-float.json");
  private readonly sync = () => this.update();

  constructor() {
    if (existsSync(this.file)) {
      try {
        const saved = JSON.parse(readFileSync(this.file, "utf8"));
        if (Number.isFinite(saved.x) && Number.isFinite(saved.y))
          this.position = { x: saved.x, y: saved.y };
      } catch (err) {
        desktopLog().warn("Could not read call window position: " + String(err));
      }
    }
    ipcMain.on(IPC_CHANNELS.callFloatUpdate, (event, payload: unknown) => {
      const sender = BrowserWindow.fromWebContents(event.sender);
      if (!sender || sender === this.window) return;
      const state = sanitizeCallFloatState(payload);
      if (!state && sender !== this.owner) return;
      if (state) this.watch(sender);
      this.state = state;
      this.update();
    });
    ipcMain.on(
      IPC_CHANNELS.callFloatAction,
      (event, action: unknown, dx: unknown, dy: unknown) => {
        const win = this.window;
        if (!win || event.sender !== win.webContents) return;
        if (action === "mute" || action === "hangup") {
          this.owner?.webContents.send(IPC_CHANNELS.callFloatCommand, action);
        } else if (action === "restore") {
          this.restore();
        } else if (action === "start") {
          this.dragStart = win.getBounds();
        } else if (
          action === "move" &&
          this.dragStart &&
          typeof dx === "number" &&
          typeof dy === "number" &&
          Number.isFinite(dx) &&
          Number.isFinite(dy)
        ) {
          const pt = within(
            { x: this.dragStart.x + dx, y: this.dragStart.y + dy },
            screen.getDisplayNearestPoint(screen.getCursorScreenPoint()).workArea,
          );
          win.setPosition(pt.x, pt.y);
        } else if (action === "end" && this.dragStart) {
          const { x, y } = win.getBounds();
          if (x !== this.dragStart.x || y !== this.dragStart.y) {
            this.position = { x, y };
            this.save();
          }
          this.dragStart = undefined;
        }
      },
    );
  }

  private watch(owner: BrowserWindow): void {
    if (owner === this.owner) return;
    this.unwatch();
    this.owner = owner;
    for (const name of OWNER_EVENTS) owner.on(name as "blur", this.sync);
    owner.once("closed", this.ownerClosed);
  }

  private unwatch(): void {
    const owner = this.owner;
    this.owner = null;
    if (!owner || owner.isDestroyed()) return;
    for (const name of OWNER_EVENTS) owner.removeListener(name as "blur", this.sync);
    owner.removeListener("closed", this.ownerClosed);
  }

  private readonly ownerClosed = () => {
    this.owner = null;
    this.state = null;
    this.update();
  };

  private update(): void {
    clearTimeout(this.showTimer);
    const owner = this.owner;
    if (!this.state || !owner || owner.isDestroyed()) {
      this.window?.destroy();
      return;
    }
    this.window?.webContents.send(IPC_CHANNELS.callFloatState, this.state);
    const show = shouldShowCallFloat({
      visible: owner.isVisible(),
      minimized: owner.isMinimized(),
      focused: owner.isFocused(),
    });
    if (!show) {
      this.window?.hide();
      return;
    }
    if (this.window?.isVisible()) return;
    this.showTimer = setTimeout(() => this.show(), SHOW_DELAY_MS);
  }

  private show(): void {
    if (!this.state) return;
    if (this.window) {
      this.window.showInactive();
      return;
    }
    const win = new BrowserWindow({
      ...this.bounds(),
      width: WIDTH,
      height: HEIGHT,
      title: "Octop Bot · " + (uiLocale().startsWith("zh") ? "语音通话" : "Voice call"),
      show: false,
      frame: false,
      transparent: true,
      backgroundColor: "#00000000",
      resizable: false,
      maximizable: false,
      minimizable: false,
      fullscreenable: false,
      skipTaskbar: true,
      alwaysOnTop: true,
      // The page draws its own rounded shadow; the native one outlines the transparent margin.
      hasShadow: false,
      autoHideMenuBar: true,
      webPreferences: {
        preload: join(__dirname, "../preload/call.js"),
        contextIsolation: true,
        sandbox: true,
        nodeIntegration: false,
      },
    });
    this.window = win;
    // Above full-screen apps and on every Space, like a phone call window.
    win.setAlwaysOnTop(true, "floating");
    win.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
    win.webContents.on("page-title-updated", (event) => event.preventDefault());
    win.webContents.on("will-navigate", (event) => event.preventDefault());
    win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    win.once("closed", () => {
      if (this.window === win) this.window = null;
      this.dragStart = undefined;
    });
    win.webContents.on("did-finish-load", () => {
      if (this.state) win.webContents.send(IPC_CHANNELS.callFloatState, this.state);
    });
    win.once("ready-to-show", () => {
      if (!win.isDestroyed() && this.state) win.showInactive();
    });
    void win.loadFile(join(__dirname, "../renderer/call.html")).catch((err) => {
      if (!win.isDestroyed()) {
        desktopLog().warn("Call window load failed: " + String(err));
        win.destroy();
      }
    });
  }

  private restore(): void {
    const owner = this.owner;
    if (!owner || owner.isDestroyed()) return;
    if (owner.isMinimized()) owner.restore();
    owner.show();
    app.focus({ steal: true });
    owner.focus();
  }

  private bounds(): Point {
    const area = (
      this.position ? screen.getDisplayNearestPoint(this.position) : screen.getPrimaryDisplay()
    ).workArea;
    return within(
      this.position ?? { x: area.x + area.width - WIDTH - MARGIN, y: area.y + MARGIN * 3 },
      area,
    );
  }

  private save(): void {
    try {
      writeFileSync(this.file + ".tmp", JSON.stringify(this.position));
      renameSync(this.file + ".tmp", this.file);
    } catch (err) {
      desktopLog().warn("Could not save call window position: " + String(err));
    }
  }
}

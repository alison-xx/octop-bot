import { BrowserWindow, ipcMain, type IpcMainInvokeEvent } from "electron";
import { join } from "node:path";
import type { BotUpdateStatus } from "../../shared/ipc-contract";

export class UpdateWindow {
  private win: BrowserWindow | null = null;

  constructor(
    state: () => BotUpdateStatus,
    confirm: (version: string) => Promise<void>,
    install: (version: string) => Promise<string | void>,
  ) {
    const owns = (event: IpcMainInvokeEvent) =>
      this.win && event.sender === this.win.webContents && event.senderFrame === event.sender.mainFrame;
    ipcMain.handle("octop:update-dialog:state", (event) => owns(event) ? state() : null);
    ipcMain.handle("octop:update-dialog:confirm", (event, version: string) => {
      if (owns(event)) return confirm(version);
    });
    ipcMain.handle("octop:update-dialog:install", (event, version: string) => {
      if (owns(event)) return install(version);
    });
  }

  owns(win: BrowserWindow): boolean {
    return this.win === win;
  }

  show(locale: string, icon?: string): void {
    if (this.win) {
      if (this.win.isMinimized()) this.win.restore();
      this.win.show();
      this.win.focus();
      return;
    }
    const win = new BrowserWindow({
      width: 520, height: 515, minWidth: 400, minHeight: 420,
      useContentSize: true, show: false, autoHideMenuBar: true,
      title: locale.startsWith("zh") ? "Octop Bot 软件更新" : "Octop Bot Software Update",
      icon,
      webPreferences: {
        preload: join(__dirname, "../preload/update.js"),
        contextIsolation: true, sandbox: true, nodeIntegration: false,
      },
    });
    this.win = win;
    win.setMenu(null);
    win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    win.webContents.on("will-navigate", (event) => event.preventDefault());
    win.once("ready-to-show", () => win.show());
    win.once("closed", () => { this.win = null; });
    void win.loadFile(join(__dirname, "../renderer/update.html"), { query: { locale, platform: process.platform } });
  }

  changed(state: BotUpdateStatus): void {
    this.win?.webContents.send("octop:update-dialog:changed", state);
    const progress = state.progress;
    this.win?.setProgressBar(progress ? (progress.total ? progress.received / progress.total : 2) : -1);
  }
}

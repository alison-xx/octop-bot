import { BrowserWindow, session } from "electron";
import { randomUUID } from "node:crypto";

import { ENTERPRISE_LOGIN_PATH, enterpriseReturnPath } from "./enterprise-return";

/** Run a company member's browser sign-in (see enterprise-return.ts) and sign `parent` in. */
export async function openEnterpriseLogin(parent: BrowserWindow, origin: string): Promise<void> {
  // A fresh session: the instance's state cookie, and nothing the member typed, outlives it.
  const partition = session.fromPartition("octop-enterprise-login-" + randomUUID());
  partition.setPermissionRequestHandler((_wc, _permission, answer) => answer(false));
  const win = new BrowserWindow({
    parent,
    modal: true,
    width: 520,
    height: 720,
    webPreferences: { session: partition, sandbox: true, contextIsolation: true, nodeIntegration: false },
  });
  win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  const path = await new Promise<string | null>((resolve) => {
    const timeout = setTimeout(() => win.close(), 10 * 60 * 1000);
    const intercept = (event: Electron.Event, url: string) => {
      const landing = enterpriseReturnPath(url);
      if (landing !== null) {
        event.preventDefault();
        resolve(landing);
        win.close();
        return;
      }
      // Only the instance itself and https pages (Lynxce's sign-in) load here.
      const protocol = url.startsWith(origin + "/") ? "ok" : new URL(url).protocol;
      if (protocol !== "ok" && protocol !== "https:") event.preventDefault();
    };
    win.webContents.on("will-redirect", intercept);
    win.webContents.on("will-navigate", intercept);
    win.once("closed", () => {
      clearTimeout(timeout);
      resolve(null);
      void partition.clearStorageData();
    });
    void win.loadURL(origin + ENTERPRISE_LOGIN_PATH + "?client=app").catch(() => undefined);
  });
  if (path !== null && !parent.isDestroyed()) void parent.loadURL(origin + path);
}

import { contextBridge, ipcRenderer } from "electron";
import type { BotUpdateStatus } from "../shared/ipc-contract";

const update = {
  state: (): Promise<BotUpdateStatus> => ipcRenderer.invoke("octop:update-dialog:state"),
  confirm: (version: string): Promise<void> => ipcRenderer.invoke("octop:update-dialog:confirm", version),
  install: (version: string): Promise<string | void> => ipcRenderer.invoke("octop:update-dialog:install", version),
  onChange: (callback: (status: BotUpdateStatus) => void) => {
    const listener = (_event: Electron.IpcRendererEvent, status: BotUpdateStatus) => callback(status);
    ipcRenderer.on("octop:update-dialog:changed", listener);
    return () => { ipcRenderer.removeListener("octop:update-dialog:changed", listener); };
  },
};
contextBridge.exposeInMainWorld("octopUpdate", update);
export type UpdateBridge = typeof update;

import { contextBridge, ipcRenderer, type IpcRendererEvent } from "electron";
import type { CallFloatAction, CallFloatState } from "../shared/ipc-contract";

// A sandboxed preload must remain a single bundle: the channel strings stay
// inline and match IPC_CHANNELS.callFloatState / callFloatAction.
const call = {
  onState(callback: (state: CallFloatState) => void): void {
    ipcRenderer.on("octop:call-float:state", (_event: IpcRendererEvent, state: CallFloatState) =>
      callback(state),
    );
  },
  action(action: CallFloatAction, dx = 0, dy = 0): void {
    ipcRenderer.send("octop:call-float:action", action, dx, dy);
  },
};

contextBridge.exposeInMainWorld("botCall", call);
export type CallBridge = typeof call;

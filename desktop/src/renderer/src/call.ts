import type { CallFloatState } from "../../shared/ipc-contract";
import "./call.css";

const ICONS = {
  mic: '<path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><path d="M12 19v3"/>',
  micOff:
    '<path d="m2 2 20 20"/><path d="M18.89 13.23A7.12 7.12 0 0 0 19 12v-2"/><path d="M5 10v2a7 7 0 0 0 12 5"/><path d="M15 9.34V5a3 3 0 0 0-5.68-1.33"/><path d="M9 9v3a3 3 0 0 0 5.12 2.12"/><path d="M12 19v3"/>',
  hangup:
    '<path d="M10.68 13.31a16 16 0 0 0 3.41 2.6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7 2 2 0 0 1 1.72 2v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.42 19.42 0 0 1-3.33-2.67m-2.67-3.34a19.79 19.79 0 0 1-3.07-8.63A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91"/><path d="M22 2 2 22"/>',
};

function icon(paths: string): string {
  return `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>`;
}

/** ``m:ss`` or ``h:mm:ss``, the same clock as the call panel. */
export function formatClock(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

const api = window.botCall!;
const root = document.getElementById("call")!;
const find = <T extends HTMLElement>(selector: string) => root.querySelector<T>(selector)!;
const img = find<HTMLImageElement>(".portrait img");
const initial = find<HTMLElement>(".portrait b");
const name = find<HTMLElement>(".name");
const clock = find<HTMLElement>(".clock");
const status = find<HTMLElement>(".status");
const working = find<HTMLElement>(".working");
const mute = find<HTMLButtonElement>(".mute");
const hangup = find<HTMLButtonElement>(".hangup");
let current: CallFloatState | null = null;

function tick(): void {
  clock.textContent = current?.startedAt ? formatClock((Date.now() - current.startedAt) / 1000) : "";
}

function render(state: CallFloatState): void {
  current = state;
  root.dataset.state = state.state;
  root.dataset.dark = String(state.dark);
  if (state.avatar) img.src = state.avatar;
  img.hidden = !state.avatar;
  initial.textContent = state.avatar ? "" : state.name.slice(0, 1);
  name.textContent = state.name;
  status.textContent = state.status;
  working.hidden = !state.working;
  working.textContent = state.labels.working;
  const muteLabel = state.muted ? state.labels.unmute : state.labels.mute;
  mute.innerHTML = icon(state.muted ? ICONS.micOff : ICONS.mic);
  mute.setAttribute("aria-label", muteLabel);
  mute.setAttribute("aria-pressed", String(state.muted));
  mute.title = muteLabel;
  mute.disabled = !state.canMute;
  hangup.innerHTML = icon(ICONS.hangup);
  hangup.setAttribute("aria-label", state.labels.hangup);
  hangup.title = state.labels.hangup;
  root.title = state.labels.restore;
  document.title = state.name;
  tick();
}

api.onState(render);
setInterval(tick, 1000);
mute.onclick = () => api.action("mute");
hangup.onclick = () => api.action("hangup");

// Drag anywhere but the buttons; a plain click brings the main window back.
let start: { id: number; x: number; y: number } | null = null;
let dragged = false;
root.onpointerdown = (event) => {
  if (event.button !== 0 || start || (event.target as Element).closest("button")) return;
  root.setPointerCapture(event.pointerId);
  start = { id: event.pointerId, x: event.screenX, y: event.screenY };
  dragged = false;
  api.action("start");
};
root.onpointermove = (event) => {
  if (!start || event.pointerId !== start.id) return;
  const dx = event.screenX - start.x;
  const dy = event.screenY - start.y;
  if (!dragged && Math.hypot(dx, dy) < 4) return;
  dragged = true;
  root.dataset.dragging = "true";
  api.action("move", dx, dy);
};
root.onlostpointercapture = () => {
  const click = start && !dragged;
  start = null;
  delete root.dataset.dragging;
  api.action("end");
  if (click) api.action("restore");
};

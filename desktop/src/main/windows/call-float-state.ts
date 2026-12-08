/**
 * Floating call window: what the page may send, and when the window shows.
 * Kept free of Electron so it can be tested on its own.
 */

import type { CallFloatState } from "../../shared/ipc-contract";

const STATES = new Set([
  "connecting",
  "listening",
  "user_speaking",
  "thinking",
  "bot_speaking",
  "reconnecting",
]);
/** A 512 px webp portrait is ~40 kB; anything far larger is not one. */
const MAX_AVATAR = 400_000;

function text(value: unknown, max: number): string {
  if (typeof value !== "string") return "";
  const flat = value.replace(/\s+/g, " ").trim();
  return flat.length > max ? `${flat.slice(0, max - 1)}…` : flat;
}

/** Reject anything that is not a plain call state from the page. ``null`` ends the window. */
export function sanitizeCallFloatState(input: unknown): CallFloatState | null {
  if (!input || typeof input !== "object") return null;
  const raw = input as Record<string, unknown>;
  const labels = (raw.labels && typeof raw.labels === "object" ? raw.labels : {}) as Record<
    string,
    unknown
  >;
  const avatar =
    typeof raw.avatar === "string" &&
    raw.avatar.length <= MAX_AVATAR &&
    /^data:image\/(webp|png|jpeg|gif);base64,[A-Za-z0-9+/=]+$/.test(raw.avatar)
      ? raw.avatar
      : null;
  const startedAt =
    typeof raw.startedAt === "number" && Number.isFinite(raw.startedAt) && raw.startedAt > 0
      ? raw.startedAt
      : null;
  return {
    name: text(raw.name, 60) || "Octop Bot",
    avatar,
    state: typeof raw.state === "string" && STATES.has(raw.state) ? raw.state : "connecting",
    status: text(raw.status, 40),
    muted: raw.muted === true,
    canMute: raw.canMute === true,
    startedAt,
    working: raw.working === true,
    dark: raw.dark === true,
    labels: {
      mute: text(labels.mute, 20) || "Mute",
      unmute: text(labels.unmute, 20) || "Unmute",
      hangup: text(labels.hangup, 20) || "Hang up",
      restore: text(labels.restore, 30) || "Back to the call",
      working: text(labels.working, 20) || "Working",
    },
  };
}

/** Show the floating window while a call runs and the main window is out of sight or in the background. */
export function shouldShowCallFloat(main: {
  visible: boolean;
  minimized: boolean;
  focused: boolean;
}): boolean {
  return !main.visible || main.minimized || !main.focused;
}

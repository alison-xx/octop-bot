import { readFileSync } from "node:fs";
import { posix, win32 } from "node:path";

import { LYNXCE_CLOUD_ORIGIN, normalizeServerAddress, type ServerChoiceStore } from "./server-choice";

/**
 * Enterprise preconfiguration: a machine-wide `octop-enterprise.json` that a company's IT
 * drops (MDM, group policy or the silent-install script) so that employees open Octop Bot
 * straight onto the company's server. Only administrators can write these folders, so the
 * file is trusted the way the installed app is.
 *
 *   { "server": "https://octop.corp.example", "name": "示例公司", "lock": true }
 *
 * `lock` (default true): the app only ever uses this server. "This computer", Lynxce Cloud
 * and other servers are hidden. With `lock: false` the server is chosen on first launch
 * and the employee may switch later.
 */
export interface EnterprisePreconfig {
  server: string;
  name: string | null;
  lock: boolean;
  /** Where the file was read from. */
  path: string;
}

export const PRECONFIG_FILE = "octop-enterprise.json";

/** Machine-wide locations, most specific first. */
export function preconfigPaths(platform: NodeJS.Platform, env: NodeJS.ProcessEnv): string[] {
  if (platform === "win32") {
    const programData = env.ProgramData || env.PROGRAMDATA || "C:\\ProgramData";
    return [win32.join(programData, "Octop Bot", PRECONFIG_FILE)];
  }
  if (platform === "darwin") return [posix.join("/Library/Application Support/Octop Bot", PRECONFIG_FILE)];
  return [posix.join("/etc/octop-bot", PRECONFIG_FILE)];
}

export type PreconfigResult =
  | { ok: true; preconfig: EnterprisePreconfig }
  | { ok: false; path: string; reason: string }
  | null;

/** The first preconfiguration file found. A broken file is reported, never half-applied. */
export function loadPreconfig(
  paths: string[],
  read: (path: string) => string = (path) => readFileSync(path, "utf8"),
): PreconfigResult {
  for (const path of paths) {
    let text: string;
    try {
      text = read(path);
    } catch {
      continue;
    }
    let raw: unknown;
    try {
      raw = JSON.parse(text.replace(/^\uFEFF/, ""));
    } catch {
      return { ok: false, path, reason: "not JSON" };
    }
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) return { ok: false, path, reason: "not an object" };
    const data = raw as Record<string, unknown>;
    const checked = normalizeServerAddress(typeof data.server === "string" ? data.server : "");
    if (!checked.ok) return { ok: false, path, reason: `server: ${checked.reason}` };
    if (checked.origin === LYNXCE_CLOUD_ORIGIN) return { ok: false, path, reason: "server: not a company server" };
    if (data.lock !== undefined && typeof data.lock !== "boolean") return { ok: false, path, reason: "lock: not true/false" };
    const name = typeof data.name === "string" && data.name.trim() ? data.name.trim().slice(0, 80) : null;
    return { ok: true, preconfig: { server: checked.origin, name, lock: data.lock !== false, path } };
  }
  return null;
}

/**
 * Point the stored choice at the company server. Locked: always. Unlocked: only on the
 * first launch (no stored choice yet). Returns the server to open, or null for local.
 */
export function applyPreconfig(
  store: ServerChoiceStore,
  preconfig: EnterprisePreconfig,
  firstLaunch: boolean,
): string | null {
  const current = store.load().current;
  if (preconfig.lock || firstLaunch) {
    if (current !== preconfig.server) store.select(preconfig.server);
    return preconfig.server;
  }
  return current;
}

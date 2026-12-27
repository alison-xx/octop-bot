import {
  acpApi,
  type AcpConnectResult,
  type AcpDetectedAgent,
} from "../../../api/modules/acp";
import type { ACPRunnerConfig } from "../../../api/types/acp";
import { isBuiltinRunner } from "./constants";

/**
 * Octop theme build: a stock Octop server cannot scan for agents or connect
 * several at once, so both are built here from its one-runner probe. The probe
 * starts each installed agent, checks that it answers ACP, and stops it.
 */

const probe = (runner: string, { command, args, env }: ACPRunnerConfig) =>
  acpApi.probeHost({ runner, command, args, env });

export async function themeDetect(): Promise<AcpDetectedAgent[]> {
  const { runners } = await acpApi.getGlobalRunners();
  const found = await Promise.all(
    Object.entries(runners)
      .filter(([runner]) => isBuiltinRunner(runner))
      .map(async ([runner, config]) => {
        // The probe does not say where the CLI is, so show what starts it.
        const path = [config.command, ...config.args].join(" ");
        if (config.enabled) return { runner, path, enabled: true };
        const { binary_found } = await probe(runner, config);
        return binary_found ? { runner, path, enabled: false } : null;
      }),
  );
  return found.filter((agent) => agent !== null);
}

/** The probe does not open a session, so a missing login only shows up in the chat. */
export async function themeConnect(
  names: string[],
): Promise<AcpConnectResult[]> {
  const before = (await acpApi.getGlobalRunners()).runners;
  const results = await Promise.all(
    names.map(async (runner): Promise<AcpConnectResult> => {
      const status = await probe(runner, before[runner]);
      return {
        runner,
        status: status.acp_ok ? "connected" : "failed",
        detail: status.acp_ok ? "" : status.detail || status.reason,
        login_command: "",
      };
    }),
  );
  for (const { runner, status } of results)
    if (status === "connected")
      await acpApi.updateRunner(runner, { ...before[runner], enabled: true });
  return results;
}

/**
 * The mode that asks before acting. Left out, a stock Octop server lets the
 * agent start in the mode of its own settings, which may never ask.
 */
export async function askSessionMode(
  runner: string,
): Promise<string | undefined> {
  if (runner === "codex") return "read-only";
  const { modes } = await acpApi.sessionModes(runner);
  return modes.some((mode) => mode.id === "default") ? "default" : undefined;
}

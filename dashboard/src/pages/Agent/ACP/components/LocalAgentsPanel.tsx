import { useCallback, useEffect, useRef, useState } from "react";
import { Button, Spin } from "antd";
import { Copy, RefreshCw } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";

import {
  acpApi,
  type AcpConnectResult,
  type AcpDetectedAgent,
} from "../../../../api/modules/acp";
import {
  managedAgentsApi,
  managedWorkspaceDir,
  mintAgentId,
} from "../../../../api/modules/managedAgents";
import { OctopCardState } from "../../../../components/OctopCard";
import { useAgent } from "../../../../context/AgentContext";
import { apiErrorMessage } from "../../../../utils/apiError";
import { copyText } from "../../../../utils/copyText";
import { message } from "../../../../utils/antdMessage";
import { isOctopTheme } from "../../../../utils/desktopBridge";
import { runnerIcon, runnerIconIsDark, runnerLabelKey } from "../constants";
import { askSessionMode, themeConnect, themeDetect } from "../themeAcp";
import styles from "../index.module.less";

const LOGIN_RETRY_GAP_MS = 10_000;

/** Finds the agents installed on this computer and turns them into Bots. */
export function LocalAgentsPanel({
  onConnected,
  onDetected,
}: {
  onConnected: () => Promise<void>;
  /** Runner ids found on this computer, after each scan. */
  onDetected?: (runners: string[]) => void;
}) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { agents, refresh } = useAgent();
  const [found, setFound] = useState<AcpDetectedAgent[] | null>(null);
  const [scanning, setScanning] = useState(false);
  const [scanError, setScanError] = useState("");
  const [busy, setBusy] = useState<string[]>([]);
  const [results, setResults] = useState<Record<string, AcpConnectResult>>({});

  const scan = useCallback(async () => {
    setScanning(true);
    setScanError("");
    try {
      const detected = isOctopTheme()
        ? await themeDetect()
        : (await acpApi.detect()).agents;
      setFound(detected);
      onDetected?.(detected.map((agent) => agent.runner));
    } catch (err) {
      setScanError(apiErrorMessage(err, t("acp.local.scanFailed"), t));
    } finally {
      setScanning(false);
    }
  }, [onDetected, t]);

  useEffect(() => {
    void scan();
  }, [scan]);

  const botFor = (runner: string) =>
    agents.find(
      (agent) =>
        agent.kind === "managed" &&
        agent.is_owner !== false &&
        agent.config?.managed_runner === runner,
    );

  /** Names are unique per account, and an expert may already be called Codex. */
  const freeName = (label: string) => {
    const taken = new Set(agents.map((agent) => agent.name));
    let name = label;
    for (let n = 2; taken.has(name); n++) name = `${label} ${n}`;
    return name;
  };

  const createBots = async (runners: string[]) => {
    const { home } = await managedAgentsApi.template();
    for (const runner of runners) {
      const id = mintAgentId();
      await managedAgentsApi.create({
        name: freeName(t(runnerLabelKey(runner))),
        runner,
        agent_id: id,
        workspace_dir: managedWorkspaceDir(home, id),
        ...(isOctopTheme() && { session_mode: await askSessionMode(runner) }),
      });
    }
  };

  /** Connect what is not connected yet, then give each agent its Bot. */
  const connect = async (runners: string[]) => {
    setBusy(runners);
    try {
      const isEnabled = (runner: string) =>
        found?.some((agent) => agent.runner === runner && agent.enabled);
      const pending = runners.filter((runner) => !isEnabled(runner));
      const ready = runners.filter(isEnabled);
      if (pending.length > 0) {
        const results = isOctopTheme()
          ? await themeConnect(pending)
          : (await acpApi.connect(pending)).results;
        setResults((prev) => ({
          ...prev,
          ...Object.fromEntries(results.map((r) => [r.runner, r])),
        }));
        const connected = results
          .filter((result) => result.status === "connected")
          .map((result) => result.runner);
        ready.push(...connected);
        setFound((prev) =>
          (prev ?? []).map((agent) =>
            connected.includes(agent.runner)
              ? { ...agent, enabled: true }
              : agent,
          ),
        );
        await onConnected();
      }
      const missingBot = ready.filter((runner) => !botFor(runner));
      try {
        await createBots(missingBot);
        if (ready.length > 0)
          message.success(t("acp.local.done", { count: ready.length }));
      } catch (err) {
        message.error(apiErrorMessage(err, t("acp.local.botFailed"), t));
      }
      await refresh({ silent: true, force: true });
    } catch (err) {
      message.error(apiErrorMessage(err, t("acp.local.failed"), t));
    } finally {
      setBusy([]);
    }
  };

  // Signing in happens in a terminal, so coming back here is the cue to retry.
  const retryLogins = useRef<() => void>(() => {});
  retryLogins.current = () => {
    if (busy.length > 0) return;
    const runners = (found ?? [])
      .filter(
        ({ runner, enabled }) =>
          !enabled && results[runner]?.status === "needs_login",
      )
      .map(({ runner }) => runner);
    if (runners.length > 0) void connect(runners);
  };
  useEffect(() => {
    let last = 0;
    const onFocus = () => {
      if (Date.now() - last < LOGIN_RETRY_GAP_MS) return;
      last = Date.now();
      retryLogins.current();
    };
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, []);

  const waiting = (found ?? [])
    .filter((agent) => !agent.enabled || !botFor(agent.runner))
    .map((agent) => agent.runner);

  const renderRow = (agent: AcpDetectedAgent) => {
    const { runner } = agent;
    const result = agent.enabled ? undefined : results[runner];
    const bot = botFor(runner);
    const connecting = busy.includes(runner);
    const state = connecting
      ? "connecting"
      : agent.enabled
      ? "connected"
      : result?.status === "needs_login"
      ? "needsLogin"
      : result
      ? "failed"
      : "notConnected";
    const login = result?.login_command;
    return (
      <li key={runner} className={styles.localAgent}>
        <img
          src={runnerIcon(runner)}
          alt=""
          className={runnerIconIsDark(runner) ? styles.invertOnDark : undefined}
        />
        <div className={styles.localAgentBody}>
          <div className={styles.localAgentName}>
            {t(runnerLabelKey(runner))}
            <OctopCardState>{t(`acp.local.${state}`)}</OctopCardState>
          </div>
          <div className={styles.localAgentDetail}>
            {login
              ? t("acp.local.loginHint", { command: login })
              : result?.detail
              ? t(`acp.host.reason.${result.detail}`, {
                  defaultValue: result.detail,
                })
              : agent.path}
          </div>
        </div>
        {login ? (
          <Button
            type="text"
            size="small"
            icon={<Copy size={14} />}
            aria-label={t("acp.local.copyLogin")}
            title={t("acp.local.copyLogin")}
            onClick={async () => {
              if (await copyText(login)) message.success(t("acp.local.copied"));
            }}
          />
        ) : null}
        {agent.enabled && bot ? (
          <Button
            size="small"
            onClick={() => navigate(`/chat/${bot.agent_id}`)}
          >
            {t("acp.local.chat")}
          </Button>
        ) : (
          <Button
            size="small"
            loading={connecting}
            disabled={busy.length > 0}
            onClick={() => void connect([runner])}
          >
            {t(
              agent.enabled
                ? "acp.local.createBot"
                : result
                ? "acp.local.retry"
                : "acp.local.connect",
            )}
          </Button>
        )}
      </li>
    );
  };

  return (
    <section className={styles.localAgents}>
      <div className={styles.localAgentsHead}>
        <div className={styles.toolbarText}>
          <h3>{t("acp.local.title")}</h3>
          <p className={styles.scopeHint}>{t("acp.local.hint")}</p>
        </div>
        <Button
          icon={<RefreshCw size={14} />}
          loading={scanning}
          disabled={busy.length > 0}
          onClick={() => void scan()}
        >
          {t("acp.local.rescan")}
        </Button>
        {waiting.length > 0 ? (
          <Button
            type="primary"
            loading={busy.length > 0}
            onClick={() => void connect(waiting)}
          >
            {t("acp.local.connectAll", { count: waiting.length })}
          </Button>
        ) : null}
      </div>
      {scanError ? (
        <p className={styles.localAgentsEmpty} role="alert">
          {scanError}
        </p>
      ) : found === null ? (
        <div className={styles.localAgentsEmpty}>
          <Spin size="small" /> {t("acp.local.scanning")}
        </div>
      ) : found.length === 0 ? (
        <p className={styles.localAgentsEmpty}>{t("acp.local.none")}</p>
      ) : (
        <ul className={styles.localAgentList}>{found.map(renderRow)}</ul>
      )}
    </section>
  );
}

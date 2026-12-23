import { useEffect, useState } from "react";
import { Button, Select } from "antd";
import { Blocks, Check, FolderOpen } from "lucide-react";
import { useTranslation } from "react-i18next";
import {
  acpSessionModeText,
  isUnattendedSessionMode,
  permissionForSessionMode,
} from "../../api/modules/acp";
import { managedAgentsApi } from "../../api/modules/managedAgents";
import { octopAgentsApi } from "../../api/modules/octopAgents";
import { useAgent, type OctopAgent } from "../../context/AgentContext";
import { useAcpSessionModes } from "../../hooks/useAcpSessionModes";
import { apiErrorMessage } from "../../utils/apiError";
import { getDesktopBridge } from "../../utils/desktopBridge";
import {
  isBuiltinRunner,
  runnerIcon,
  runnerIconIsDark,
  runnerLabelKey,
} from "../Agent/ACP/constants";
import { resetSessionApprovals } from "../Chat/hooks/useSessions";
import acpStyles from "../Agent/ACP/index.module.less";
import styles from "./BotDetailsPanel.module.less";

const text = (value: unknown) => (typeof value === "string" ? value : "");

/** Where the agent works in the owner's direct chats. Shown by this computer's own app only. */
function ProjectFolder({
  agentId,
  yolo,
  pick,
}: {
  agentId: string;
  yolo: boolean;
  pick: () => Promise<string | null>;
}) {
  const { t } = useTranslation();
  const [folder, setFolder] = useState<string | null>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const failed = (e: unknown) =>
    setError(
      apiErrorMessage(e, t("botClient.profile.external.projectFailed"), t),
    );

  useEffect(() => {
    let current = true;
    managedAgentsApi.projectFolder(agentId).then(
      ({ path }) => current && setFolder(path),
      (e) => current && failed(e),
    );
    return () => {
      current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only a different Bot reloads it
  }, [agentId]);

  const save = async (choose: () => Promise<string | null | undefined>) => {
    setBusy(true);
    setError("");
    try {
      const next = await choose();
      if (next === undefined) return;
      const { path } = await managedAgentsApi.setProjectFolder(agentId, next);
      if (path && path !== folder && !yolo) resetSessionApprovals();
      setFolder(path);
    } catch (e) {
      failed(e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={styles.externalField}>
      <span>{t("botClient.profile.external.project")}</span>
      {folder ? (
        <code>{folder}</code>
      ) : (
        <p className={styles.externalNote}>
          {t("botClient.profile.external.projectNone")}
        </p>
      )}
      <div className={styles.externalActions}>
        <Button
          size="small"
          icon={<FolderOpen size={13} aria-hidden />}
          loading={busy || (folder === undefined && !error)}
          onClick={() => void save(async () => (await pick()) ?? undefined)}
        >
          {t(
            `botClient.profile.external.${
              folder ? "projectChange" : "projectChoose"
            }`,
          )}
        </Button>
        {folder && (
          <Button
            size="small"
            type="text"
            disabled={busy}
            onClick={() => void save(async () => null)}
          >
            {t("botClient.profile.external.projectClear")}
          </Button>
        )}
      </div>
      <p className={styles.externalNote}>
        {t(`botClient.profile.external.${yolo ? "projectYolo" : "projectAsk"}`)}
      </p>
      {error && (
        <div className={styles.error} role="alert">
          {error}
        </div>
      )}
    </div>
  );
}

/** What a Bot backed by an external agent has instead of a chat model. */
export default function ManagedAgentBlock({ agent }: { agent: OctopAgent }) {
  const { t, i18n } = useTranslation();
  const { refresh } = useAgent();
  const config = agent.config ?? {};
  const bridge = getDesktopBridge();
  const runner = text(config.managed_runner);
  const name = isBuiltinRunner(runner) ? t(runnerLabelKey(runner)) : runner;
  const modes = useAcpSessionModes(runner);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState("");

  const yolo = config.managed_permission_mode === "yolo";
  const pinned = text(config.managed_session_mode);
  const value =
    modes.length === 0
      ? yolo
        ? "yolo"
        : "ask"
      : (
          modes.find((mode) => mode.id === pinned) ??
          (yolo
            ? modes.find((mode) => isUnattendedSessionMode(mode.id))
            : undefined) ??
          modes[0]
        ).id;
  const options =
    modes.length === 0
      ? (["ask", "yolo"] as const).map((id) => ({
          value: id as string,
          label: t(`botClient.profile.external.${id}`),
          hint: "",
        }))
      : modes.map((mode) => ({
          value: mode.id,
          label: acpSessionModeText(mode, i18n.language, "name"),
          hint: acpSessionModeText(mode, i18n.language, "hint"),
        }));

  const change = async (next: string) => {
    setSaving(true);
    setSaved(false);
    setError("");
    try {
      await octopAgentsApi.setConfig(agent.agent_id, {
        ...config,
        ...(modes.length > 0 ? { managed_session_mode: next } : {}),
        managed_permission_mode: permissionForSessionMode(
          modes,
          modes.length > 0 ? next : "",
          next === "yolo",
        ),
      });
      await refresh({ silent: true, force: true });
      setSaved(true);
    } catch (e) {
      setError(
        apiErrorMessage(e, t("botClient.profile.external.saveFailed"), t),
      );
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className={styles.block}>
      <h4>
        <Blocks size={14} />
        {t("botClient.profile.external.title")}
      </h4>
      <div className={styles.externalAgent}>
        <img
          src={runnerIcon(runner)}
          alt=""
          className={
            runnerIconIsDark(runner) ? acpStyles.invertOnDark : undefined
          }
        />
        <span>{name}</span>
      </div>
      <p className={styles.externalNote}>
        {t("botClient.profile.external.note", { name })}
      </p>
      {agent.is_owner !== false && (
        <label className={styles.externalField}>
          <span>{t("botClient.profile.external.permission")}</span>
          <Select
            className={styles.select}
            aria-label={t("botClient.profile.external.permission")}
            value={value}
            loading={saving}
            disabled={saving}
            options={options}
            optionRender={({ data }) => (
              <span className={styles.externalOption}>
                {data.label}
                {data.hint && <small>{data.hint}</small>}
              </span>
            )}
            onChange={(next) => void change(next)}
          />
        </label>
      )}
      {error && (
        <div className={styles.error} role="alert">
          {error}
        </div>
      )}
      {saved && (
        <small className={styles.saved} role="status">
          <Check size={13} aria-hidden />
          {t("botClient.profile.external.saved")}
        </small>
      )}
      {text(config.workspace_dir) && (
        <div className={styles.externalField}>
          <span>{t("botClient.profile.external.folder")}</span>
          <code>{text(config.workspace_dir)}</code>
        </div>
      )}
      {agent.is_owner !== false && bridge?.botOnly && (
        <ProjectFolder
          key={agent.agent_id}
          agentId={agent.agent_id}
          yolo={yolo}
          pick={() => bridge.openDirectoryPicker()}
        />
      )}
    </section>
  );
}

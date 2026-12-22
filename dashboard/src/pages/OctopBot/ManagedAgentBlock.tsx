import { useState } from "react";
import { Select } from "antd";
import { Blocks, Check } from "lucide-react";
import { useTranslation } from "react-i18next";
import {
  acpSessionModeText,
  isUnattendedSessionMode,
  permissionForSessionMode,
} from "../../api/modules/acp";
import { octopAgentsApi } from "../../api/modules/octopAgents";
import { useAgent, type OctopAgent } from "../../context/AgentContext";
import { useAcpSessionModes } from "../../hooks/useAcpSessionModes";
import { apiErrorMessage } from "../../utils/apiError";
import {
  isBuiltinRunner,
  runnerIcon,
  runnerIconIsDark,
  runnerLabelKey,
} from "../Agent/ACP/constants";
import acpStyles from "../Agent/ACP/index.module.less";
import styles from "./BotDetailsPanel.module.less";

const text = (value: unknown) => (typeof value === "string" ? value : "");

/** What a Bot backed by an external agent has instead of a chat model. */
export default function ManagedAgentBlock({ agent }: { agent: OctopAgent }) {
  const { t, i18n } = useTranslation();
  const { refresh } = useAgent();
  const config = agent.config ?? {};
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
    </section>
  );
}

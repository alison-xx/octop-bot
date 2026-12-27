import BotPlacement from "./BotPlacement";
import { useEffect, useRef, useState } from "react";
import { Button, Drawer, Grid } from "antd";
import {
  BarChart3,
  Blocks,
  CalendarClock,
  Check,
  ChevronRight,
  Cpu,
  History,
  Image,
  MessagesSquare,
  Monitor,
  NotebookPen,
  Pencil,
  Shield,
  X,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import type { WorkspaceBot } from "../../api/modules/octopBot";
import { octopAgentsApi } from "../../api/modules/octopAgents";
import { providerApi } from "../../api/modules/provider";
import type { ResolvedModel } from "../../api/types";
import { useAgent } from "../../context/AgentContext";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import { canAccessPath, userCan } from "../../utils/permissions";
import { apiErrorMessage } from "../../utils/apiError";
import {
  BOT_CAPABILITY_UPSTREAM,
  botCapabilityPath,
  botSettingsPath,
} from "../../utils/botClientRoute";
import {
  MODEL_AUTO_VALUE,
  defaultModelFromForm,
  defaultModelToForm,
  modelOptionValue,
} from "../../utils/modelOptions";
import { BotCharacter, GroupCharacter, type BotMotion } from "./BotCharacter";
import { useLynxceStatus } from "../../hooks/useLynxceStatus";
import { isBotOnlyDesktop, isOctopTheme } from "../../utils/desktopBridge";
import styles from "./BotDetailsPanel.module.less";
import BotActivityLibrary from "./BotActivityLibrary";
import BotComputerCard from "./BotComputerCard";
import BotSchedulesDialog from "./BotSchedulesDialog";
import BotUsageDialog from "./BotUsageDialog";
import ComputerTargetPicker from "./ComputerTargetPicker";
import CloudComputerCard from "./CloudComputerCard";
import { canInviteBot } from "./GroupForms";
import { BotGuestToggle } from "./GroupPeople";
import { useBotServerInfo } from "./useBotServerInfo";
import ManagedAgentBlock from "./ManagedAgentBlock";
import ModelName from "./ModelName";
import BotVoiceSetting from "./BotVoiceSetting";
import ModelSelect, { type ModelItem } from "./ModelSelect";

/** Octop theme: the Bot is an Octop team shown as a group chat. */
export interface TeamProfile {
  members: WorkspaceBot[];
  canDelete: boolean;
  onSettings: () => void;
}

interface Props {
  bot: WorkspaceBot;
  team?: TeamProfile;
  motion?: BotMotion;
  onClose: () => void;
  onHistory: () => void;
  onSide: () => void;
  onAppearance: () => void;
  onEdit: () => void;
  onComputerChanged?: () => void;
  onMemory: () => void;
  onPrivacy: () => void;
  onDelete: () => void;
}

export default function BotDetailsPanel({
  bot,
  team,
  motion,
  onClose,
  onHistory,
  onSide,
  onAppearance,
  onEdit,
  onMemory,
  onPrivacy,
  onDelete,
  onComputerChanged,
}: Props) {
  const { t } = useTranslation();
  const info = useBotServerInfo();
  const edition = info?.edition;
  const cloud =
    edition === "cloud" ||
    (edition === "desktop" &&
      bot.computer === "cloud" &&
      info?.capabilities?.cloud_computer);
  const { agents, refresh } = useAgent();
  const user = useCurrentUser();
  const navigate = useNavigate();
  const location = useLocation();
  const { threadId } = useParams<{ threadId: string }>();
  const [activity, setActivity] = useState<"schedules" | "usage" | null>(null);
  const wide = Grid.useBreakpoint().lg === true;
  const closeButton = useRef<HTMLButtonElement>(null);
  const agent = agents.find((a) => a.agent_id === bot.agent_id);
  const [models, setModels] = useState<ResolvedModel[] | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [failedSelection, setFailedSelection] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [retry, setRetry] = useState(0);
  const botOnly = isBotOnlyDesktop();
  const { workspaceModel } = useLynxceStatus(botOnly);
  const personalModel = agent?.kind !== "managed" && workspaceModel;
  const canConfigure =
    botOnly || userCan(user, "providers") || userCan(user, "ollama_models");
  useEffect(() => {
    let current = true;
    setModels(null);
    setError("");
    providerApi
      .listResolvedModels(bot.agent_id)
      .then((rows) => {
        if (current) setModels(rows);
      })
      .catch((e) => {
        if (current) setError(apiErrorMessage(e, t("octopBot.failed"), t));
      });
    return () => {
      current = false;
    };
  }, [bot.agent_id, retry, t]);
  useEffect(() => {
    if (!saved) return;
    const timer = window.setTimeout(() => setSaved(false), 3000);
    return () => window.clearTimeout(timer);
  }, [saved]);
  useEffect(() => {
    if (!wide) return;
    const trigger = document.activeElement;
    closeButton.current?.focus({ preventScroll: true });
    return () => {
      if (trigger instanceof HTMLElement && trigger.isConnected)
        trigger.focus({ preventScroll: true });
    };
  }, [wide]);

  const changeModel = async (value: string) => {
    setSaving(true);
    setFailedSelection(null);
    setSaved(false);
    setError("");
    try {
      await octopAgentsApi.setDefaultModel(
        bot.agent_id,
        defaultModelFromForm(value),
      );
      await refresh({ silent: true, force: true });
      setSaved(true);
    } catch (e) {
      setFailedSelection(value);
      setError(apiErrorMessage(e, t("botClient.profile.editModelFailed"), t));
    } finally {
      setSaving(false);
    }
  };
  const goToSettings = () =>
    navigate(botSettingsPath("models"), {
      state: {
        from: location.pathname,
      },
    });
  const canManageSchedules =
    userCan(user, "tasks") && agent?.is_owner === true && !agent.bridge;
  const canViewUsage = userCan(user, "token_usage") && !!agent && !agent.bridge;
  const canOpenCapabilities =
    agent?.is_owner === true &&
    !agent.bridge &&
    (["skills", "connectors"] as const).some((s) =>
      canAccessPath(user, BOT_CAPABILITY_UPSTREAM[s]),
    );
  const actions = [
    { icon: History, label: t("octopBot.history"), open: onHistory },
    ...(canOpenCapabilities
      ? [
          {
            icon: Blocks,
            label: t("botCapabilities.profileEntry"),
            open: () =>
              navigate(
                botCapabilityPath("skills") +
                  "?bot=" +
                  encodeURIComponent(bot.agent_id),
                { state: { from: location.pathname } },
              ),
          },
        ]
      : []),
    ...(canManageSchedules
      ? [
          {
            icon: CalendarClock,
            label: t("botClient.activity.schedules"),
            open: () => setActivity("schedules"),
          },
        ]
      : []),
    ...(canViewUsage
      ? [
          {
            icon: BarChart3,
            label: t("botClient.activity.usage"),
            open: () => setActivity("usage"),
          },
        ]
      : []),
    // Side chat, team memory and group privacy need an Octop Bot server.
    ...(isOctopTheme()
      ? []
      : [
          { icon: MessagesSquare, label: t("octopBot.side"), open: onSide },
          {
            icon: NotebookPen,
            label: t("octopBot.teamMemory"),
            open: onMemory,
          },
          ...(!bot.is_main
            ? [{ icon: Shield, label: t("octopBot.privacy"), open: onPrivacy }]
            : []),
        ]),
  ];
  const modelValue = defaultModelToForm(agent?.default_model);
  const items: ModelItem[] = (models ?? []).map((m) => ({
    value: modelOptionValue(m),
    id: m.model,
    name: m.name,
    group: m.provider_name,
  }));
  if (modelValue && !items.some((item) => item.value === modelValue)) {
    items.push({ value: modelValue, id: modelValue });
  }
  const contents = (
    <section
      className={styles.contents}
      data-bot-profile
      aria-label={t(team ? "botTheme.groupProfile" : "botClient.profile.title")}
    >
      <header className={styles.top}>
        <h2>{t(team ? "botTheme.groupProfile" : "botClient.profile.title")}</h2>
        <button
          ref={closeButton}
          type="button"
          className={styles.icon}
          onClick={onClose}
          title={t("common.close")}
          aria-label={t("common.close")}
        >
          <X size={17} />
        </button>
      </header>
      <div className={styles.scroller}>
        <div className={styles.identity}>
          {team ? (
            <div className={styles.portrait}>
              <GroupCharacter members={team.members} size={74} />
            </div>
          ) : (
            <button
              className={styles.portrait}
              onClick={onAppearance}
              type="button"
              aria-label={t("botClient.profile.look")}
              title={t("botClient.profile.look")}
            >
              <BotCharacter bot={bot} size={74} state={motion} badges={false} />
              <span className={styles.editPhoto}>
                <Image size={12} />
              </span>
            </button>
          )}
          <h3>{bot.name}</h3>
          <span>
            {team
              ? team.members.map((member) => member.name).join(" · ")
              : t(
                  bot.is_main
                    ? "botClient.profile.chief"
                    : "botClient.profile.member",
                )}
          </span>
        </div>
        {bot.description && (
          <section className={styles.block}>
            <h4>{t("botClient.profile.role")}</h4>
            <p>{bot.description}</p>
          </section>
        )}
        {agent?.is_owner === true && !agent.bridge && (
          <section className={styles.block}>
            <BotActivityLibrary
              agentId={bot.agent_id}
              canToggle={canManageSchedules}
            />
          </section>
        )}
        {agent?.kind === "managed" ? (
          <ManagedAgentBlock key={`managed-${bot.agent_id}`} agent={agent} />
        ) : (
          <section className={styles.block}>
            <h4>
              <Cpu size={14} />
              {t("botClient.profile.model")}
            </h4>
            {personalModel ? (
              <button
                type="button"
                className={styles.row}
                onClick={goToSettings}
              >
                <span className={styles.modelRow}>
                  <ModelName id={personalModel} />
                </span>
                <ChevronRight size={14} />
              </button>
            ) : models?.length === 0 && canConfigure && !modelValue ? (
              <button
                type="button"
                className={styles.row}
                onClick={goToSettings}
              >
                {t("botClient.connectModel")}
                <ChevronRight size={14} />
              </button>
            ) : (
              <ModelSelect
                className={styles.select}
                aria-label={t("botClient.profile.model")}
                value={modelValue}
                loading={saving || (!models && !error)}
                disabled={saving || !models?.length || !agent}
                items={items}
                lead={[
                  {
                    value: MODEL_AUTO_VALUE,
                    label: t("botClient.profile.autoModel"),
                  },
                ]}
                onChange={changeModel}
              />
            )}
            {error && (
              <div className={styles.error} role="alert">
                {error}{" "}
                <button
                  type="button"
                  onClick={() =>
                    failedSelection === null
                      ? setRetry((n) => n + 1)
                      : void changeModel(failedSelection)
                  }
                >
                  {t("octopBot.retry")}
                </button>
              </div>
            )}
            {saved && !error && (
              <small className={styles.saved} role="status">
                <Check size={13} aria-hidden />
                {t("botDirectory.modelSaved")}
              </small>
            )}
          </section>
        )}
        {/* Voice calls need an Octop Bot server; the theme build hides them. */}
        {agent?.is_owner === true && !agent.bridge && !isOctopTheme() && (
          <BotVoiceSetting
            key={`voice-${bot.agent_id}`}
            agentId={bot.agent_id}
            botName={bot.name}
          />
        )}
        {edition === "desktop" &&
          info?.capabilities?.cloud_computer &&
          agent &&
          !agent.is_shared && (
            <ComputerTargetPicker
              key={bot.agent_id}
              id={bot.agent_id}
              target={bot.computer ?? "local"}
              onChanged={() => onComputerChanged?.()}
            />
          )}
        {!cloud &&
          // The Bot's own computer is an Octop Bot server feature.
          !isOctopTheme() &&
          agent?.kind === "expert" &&
          !agent.is_shared &&
          canAccessPath(user, "/remote-desktop/desktop") && (
            <section className={styles.block}>
              <h4>
                <Monitor size={14} />
                {t("octopBot.computer.section")}
              </h4>
              <BotComputerCard key={bot.agent_id} botId={bot.agent_id} />
            </section>
          )}
        {cloud && agent && !agent.is_shared && (
          <section className={styles.block}>
            <h4>
              <Monitor size={14} />
              {t("cloudComputer.section")}
            </h4>
            <CloudComputerCard key={bot.agent_id} botId={bot.agent_id} />
            {!bot.is_private && (
              <BotPlacement
                key={`placement-${bot.agent_id}`}
                bot={bot.agent_id}
                defaults
              />
            )}
          </section>
        )}
        {edition === "cloud" &&
          agent?.is_owner === true &&
          canInviteBot(bot) && (
            <section className={styles.block}>
              <BotGuestToggle agentId={bot.agent_id} />
            </section>
          )}
        <section className={styles.block}>
          <h4>{t("botClient.profile.actions")}</h4>
          {actions.map(({ icon: Icon, label, open }) => (
            <button
              className={styles.row}
              key={label}
              type="button"
              onClick={open}
            >
              <Icon size={16} />
              <span>{label}</span>
              <ChevronRight size={14} />
            </button>
          ))}
        </section>
        <button
          type="button"
          className={styles.edit}
          onClick={team ? team.onSettings : onEdit}
          disabled={!agent}
        >
          <Pencil size={14} />
          {t(team ? "octopBot.groupSettings" : "botClient.profile.edit")}
        </button>
        {(team ? team.canDelete : !bot.is_main) && (
          <Button danger block type="text" onClick={onDelete}>
            {t(team ? "octopBot.deleteGroup" : "octopBot.deleteBot")}
          </Button>
        )}
      </div>
    </section>
  );
  const activityDialog =
    activity === "schedules" && canManageSchedules ? (
      <BotSchedulesDialog
        agentId={bot.agent_id}
        name={bot.name}
        threadId={threadId}
        edition={edition}
        onClose={() => setActivity(null)}
      />
    ) : activity === "usage" && canViewUsage ? (
      <BotUsageDialog
        agentId={bot.agent_id}
        name={bot.name}
        onClose={() => setActivity(null)}
      />
    ) : null;
  if (!wide)
    return (
      <>
        <Drawer
          open
          placement="right"
          width="min(328px, 100vw)"
          closable={false}
          onClose={onClose}
          styles={{ body: { padding: 0 } }}
        >
          {contents}
        </Drawer>
        {activityDialog}
      </>
    );
  return (
    <>
      <aside
        className={styles.dock}
        onKeyDown={(event) => {
          if (
            event.key === "Escape" &&
            !event.defaultPrevented &&
            !(
              event.target instanceof Element &&
              event.target.closest('[role="combobox"][aria-expanded="true"]')
            )
          ) {
            event.stopPropagation();
            onClose();
          }
        }}
      >
        {contents}
      </aside>
      {activityDialog}
    </>
  );
}

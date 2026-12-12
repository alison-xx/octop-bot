import BotPlacement from "./BotPlacement";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Alert,
  Button,
  Drawer,
  Dropdown,
  Empty,
  Input,
  List,
  Popconfirm,
  Space,
  Spin,
  Switch,
} from "antd";
import type { TextAreaRef } from "antd/es/input/TextArea";
import {
  History,
  MessagesSquare,
  Plus,
  Search,
  Settings2,
  Shield,
  Trash2,
} from "lucide-react";
import { useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import {
  octopBotApi,
  type SideMessage,
  type WorkspaceBot,
} from "../../api/modules/octopBot";
import {
  octopThreadsApi,
  type OctopThread,
} from "../../api/modules/octopThreads";
import { useAgent } from "../../context/AgentContext";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import { useServerTimezone } from "../../hooks/useServerTimezone";
import { formatMessageTime } from "../../utils/formatMessageTime";
import { isBotClient, isOctopTheme } from "../../utils/desktopBridge";
import { BOT_HOME } from "../../utils/botClientRoute";
import { canAccessPath } from "../../utils/permissions";
import LazyMarkdown from "../../components/Markdown/LazyMarkdown";
import { CopyButton } from "../Chat/components/MessageTextActions";
import { apiErrorMessage } from "../../utils/apiError";
import { message } from "@/utils/antdMessage";
import EditAgentDrawer from "../Experts/components/EditAgentDrawer";
import ChatPage from "../Chat";
import { ChatRouteContext } from "../Chat/ChatRouteContext";
import ShareConversationDialog from "../Chat/components/ShareConversationDialog";
import { publicShareAvailable } from "../Chat/utils/publicShareHost";
import styles from "./index.module.less";
import ReferenceDialog from "./ReferenceDialog";
import { LowCreditsBanner } from "./CreditsWidgets";
import GroupMemory from "./GroupMemory";
import BotComputerSettings from "./BotComputerSettings";
import AppearanceModal from "./AppearancePicker";
import { BotCharacter, type BotMotion } from "./BotCharacter";
import RoomIdentity from "./RoomIdentity";
import { ComputerReverification } from "./ComputerTargetPicker";
import BotDetailsPanel, { type TeamProfile } from "./BotDetailsPanel";
import CloudComputerFloat, { CloudComputerToggle } from "./CloudComputerFloat";
import { useBotServerInfo } from "./useBotServerInfo";
import { useVoiceCall } from "./useVoiceCall";
import directory from "./directory.module.less";

function ThreadHistory({
  agentId,
  currentThreadId,
  onNewChat,
  onClose,
}: {
  agentId: string;
  currentThreadId?: string;
  onNewChat?: () => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const timezone = useServerTimezone();
  const [rows, setRows] = useState<OctopThread[]>([]);
  const [filter, setFilter] = useState("");
  const [limit, setLimit] = useState(30);
  const [hasMore, setHasMore] = useState(false);
  const loaded = useRef<{
    agentId: string;
    limit: number;
    rows: OctopThread[];
    nextId?: string;
  } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [deleting, setDeleting] = useState<string | null>(null);
  const listPending = useRef(false);
  const deleteThread = async (row: OctopThread) => {
    setDeleting(row.thread_id);
    try {
      await octopThreadsApi.delete(agentId, row.thread_id, false);
    } catch (e) {
      void message.error(apiErrorMessage(e, t("octopBot.failed"), t));
      return;
    } finally {
      setDeleting(null);
    }
    const keep = (list: OctopThread[]) =>
      list.filter((item) => item.thread_id !== row.thread_id);
    setRows(keep);
    if (loaded.current) {
      loaded.current = {
        ...loaded.current,
        rows: keep(loaded.current.rows),
      };
    }
    if (row.thread_id === currentThreadId) {
      onClose();
      navigate(BOT_HOME + "/bots/" + encodeURIComponent(agentId), {
        replace: true,
      });
    }
  };
  useEffect(() => {
    let current = true;
    listPending.current = true;
    setLoading(true);
    setError("");
    const previous = loaded.current;
    const append =
      previous?.agentId === agentId && previous.limit + 30 === limit;
    const offset = append ? previous.limit : 0;
    const size = limit - offset;
    const fetchPage = async () => {
      let result = await octopThreadsApi.list(agentId, size + 1, {
        includeBotGroups: true,
        ...(offset ? { offset } : {}),
      });
      if (!current) return;
      let pageSize = size;
      let prefix = append ? previous.rows : [];
      const loadedIds = new Set(prefix.map((row) => row.thread_id));
      if (
        append &&
        (result[0]?.thread_id !== previous.nextId ||
          result.some((row) => loadedIds.has(row.thread_id)))
      ) {
        // Re-read the visible prefix if the order changed or the server ignored offset.
        result = await octopThreadsApi.list(agentId, limit + 1, {
          includeBotGroups: true,
        });
        if (!current) return;
        prefix = [];
        pageSize = limit;
      }
      const combined = [...prefix, ...result.slice(0, pageSize)];
      const next = Array.from(
        new Map(combined.map((row) => [row.thread_id, row])).values(),
      );
      loaded.current = {
        agentId,
        limit,
        rows: next,
        nextId: result[pageSize]?.thread_id,
      };
      setRows(next);
      setHasMore(result.length > pageSize);
    };
    void fetchPage()
      .catch((e) => {
        if (current) setError(apiErrorMessage(e, t("octopBot.failed"), t));
      })
      .finally(() => {
        if (current) {
          listPending.current = false;
          setLoading(false);
        }
      });
    return () => {
      current = false;
    };
  }, [agentId, limit, t, attempt]);
  useEffect(() => {
    const refresh = () => {
      if (!listPending.current && document.visibilityState === "visible")
        setAttempt((n) => n + 1);
    };
    const timer = window.setInterval(refresh, 20000);
    document.addEventListener("visibilitychange", refresh);
    window.addEventListener("focus", refresh);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
      window.removeEventListener("focus", refresh);
    };
  }, []);
  const needle = filter.trim().toLowerCase();
  const filteredRows = needle
    ? rows.filter((row) =>
        (row.title || t("chatWelcome.newChat")).toLowerCase().includes(needle),
      )
    : rows;
  return (
    <Drawer
      open
      onClose={onClose}
      title={t("octopBot.history")}
      extra={
        onNewChat && (
          <Button
            size="small"
            type="primary"
            icon={<Plus size={14} />}
            onClick={() => {
              onClose();
              onNewChat();
            }}
          >
            {t("botDirectory.newPrivateChat")}
          </Button>
        )
      }
    >
      <p className={styles.historyHelp}>
        {t("botDirectory.privateHistoryHelp")}
      </p>
      {(rows.length > 0 || filter) && (
        <Input
          allowClear
          className={styles.historyFilter}
          prefix={<Search size={14} />}
          placeholder={t("botDirectory.filterHistory")}
          aria-label={t("botDirectory.filterHistory")}
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
      )}
      {error && (
        <Alert
          type="error"
          message={error}
          action={
            <Button
              size="small"
              loading={loading}
              onClick={() => setAttempt((n) => n + 1)}
            >
              {t("octopBot.retry")}
            </Button>
          }
        />
      )}
      <List
        loading={loading && rows.length === 0}
        rowKey="thread_id"
        dataSource={filteredRows}
        locale={{
          emptyText: (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={t(
                needle
                  ? "botDirectory.noFilteredHistory"
                  : "botDirectory.noHistory",
              )}
            />
          ),
        }}
        renderItem={(row) => {
          const isCurrent = Boolean(
            currentThreadId && row.thread_id === currentThreadId,
          );
          const rawTs = row.last_active || row.created_at;
          const timeText =
            typeof rawTs === "number" && Number.isFinite(rawTs) && rawTs > 0
              ? formatMessageTime(rawTs > 1e12 ? rawTs : rawTs * 1000, timezone)
              : "";
          return (
            <List.Item className={styles.historyRow}>
              <div className={styles.historyLine}>
                <Button
                  className={styles.historyItem}
                  data-current={isCurrent || undefined}
                  aria-current={isCurrent ? "page" : undefined}
                  type="text"
                  block
                  onClick={() => {
                    navigate(
                      BOT_HOME +
                        "/bots/" +
                        encodeURIComponent(agentId) +
                        "/" +
                        encodeURIComponent(row.thread_id),
                    );
                    onClose();
                  }}
                >
                  <span className={styles.historyMeta}>
                    <span className={styles.historyTitle}>
                      {row.title || t("chatWelcome.newChat")}
                    </span>
                    {isCurrent && (
                      <span className={styles.historyCurrent}>
                        {t("botDirectory.currentThread")}
                      </span>
                    )}
                  </span>
                  {timeText && (
                    <small className={styles.historyTime}>{timeText}</small>
                  )}
                </Button>
                <Popconfirm
                  title={t("botDirectory.deleteThreadConfirm")}
                  okText={t("botDirectory.deleteThread")}
                  okButtonProps={{ danger: true }}
                  onConfirm={() => deleteThread(row)}
                >
                  <Button
                    className={styles.historyDelete}
                    type="text"
                    size="small"
                    loading={deleting === row.thread_id}
                    disabled={deleting !== null && deleting !== row.thread_id}
                    icon={<Trash2 size={14} />}
                    title={t("botDirectory.deleteThread")}
                    aria-label={t("botDirectory.deleteThreadNamed", {
                      title: row.title || t("chatWelcome.newChat"),
                    })}
                  />
                </Popconfirm>
              </div>
            </List.Item>
          );
        }}
      />
      {hasMore && (
        <Button
          block
          className={styles.historyMore}
          loading={loading}
          onClick={() => setLimit((value) => value + 30)}
        >
          {t("octopBot.more")}
        </Button>
      )}
    </Drawer>
  );
}

interface SideTurn {
  question: string;
  answer?: string;
  error?: string;
}
export default function BotChat({
  bot,
  team,
  roster,
  threadId,
  title,
  motion,
  onOpenList,
  inGroup,
  onChanged,
  onDelete,
  onNewChat,
  composerTop,
}: {
  bot: WorkspaceBot;
  /** Octop theme: this Bot is an Octop team shown as a group chat. */
  team?: TeamProfile;
  roster: WorkspaceBot[];
  threadId?: string;
  title: React.ReactNode;
  motion?: BotMotion;
  onOpenList?: () => void;
  inGroup: boolean;
  onChanged: () => void;
  onDelete: () => void;
  onNewChat?: () => void;
  /** Onboarding guide shown above the composer. */
  composerTop?: React.ReactNode;
}) {
  const { t } = useTranslation();
  const { agents, refresh } = useAgent();
  const user = useCurrentUser();
  const navigate = useNavigate();
  const [details, setDetails] = useState(false);
  const [sharing, setSharing] = useState(false);
  useEffect(() => setDetails(false), [bot.agent_id]);
  const [panel, setPanel] = useState<
    | "side"
    | "appearance"
    | "history"
    | "settings"
    | "reference"
    | "teamMemory"
    | "privacy"
    | null
  >(null);
  const [privacyError, setPrivacyError] = useState("");
  const [editingAppearance, setEditingAppearance] = useState(false);
  const [privacySaving, setPrivacySaving] = useState(false);
  const [draft, setDraft] = useState("");
  const [turns, setTurns] = useState<SideTurn[]>([]);
  const [busy, setBusy] = useState(false);
  const stamp = useRef(0);
  const sideInput = useRef<TextAreaRef>(null);
  const sideEnd = useRef<HTMLDivElement>(null);
  const snapshot = useRef<number>();
  const insertReference = useRef<(text: string) => void>();
  useEffect(() => {
    if (panel === "side" && turns.length > 0) {
      sideEnd.current?.scrollIntoView?.({
        block: "nearest",
        behavior: "smooth",
      });
    }
  }, [panel, turns]);
  // Side answers remain scoped to the thread whose snapshot was used.
  useEffect(() => {
    const generation = ++stamp.current;
    setPanel(null);
    setEditingAppearance(false);
    setDraft("");
    setTurns([]);
    setBusy(false);
    snapshot.current = undefined;
    insertReference.current = undefined;
    return () => {
      stamp.current = generation + 1;
    };
  }, [bot.agent_id, threadId]);
  const ask = useCallback(
    async (question: string) => {
      if (!threadId || !question.trim() || busy) return;
      const text = question.trim(),
        generation = stamp.current;
      setBusy(true);
      setDraft("");
      setTurns((prev) => [...prev, { question: text }]);
      let completed: SideTurn;
      try {
        const previous: SideMessage[] = turns
          .filter((turn) => turn.answer)
          .slice(-6)
          .flatMap((turn) => [
            { role: "user" as const, text: turn.question },
            { role: "assistant" as const, text: turn.answer! },
          ]);
        const { answer, snapshot_seq } = await octopBotApi.side(
          bot.agent_id,
          threadId,
          text,
          snapshot.current,
          previous,
        );
        if (stamp.current === generation) snapshot.current = snapshot_seq;
        completed = { question: text, answer };
      } catch (e) {
        completed = {
          question: text,
          error: apiErrorMessage(e, t("octopBot.failed"), t),
        };
      }
      if (stamp.current === generation) {
        setTurns((prev) => [...prev.slice(0, -1), completed]);
        setBusy(false);
      }
    },
    [bot.agent_id, threadId, busy, t, turns],
  );
  const openSide = useCallback(
    (question: string) => {
      setPanel("side");
      if (question && threadId && !busy) void ask(question);
      else if (question) setDraft(question);
    },
    [ask, threadId, busy],
  );
  const openReference = useCallback((insert: (text: string) => void) => {
    insertReference.current = insert;
    setPanel("reference");
  }, []);
  const callEntry = useVoiceCall({
    agentId: bot.agent_id,
    botName: bot.name,
    botAvatar: <BotCharacter bot={bot} size={42} badges={false} />,
    threadId,
    enabled: isBotClient() && !isOctopTheme() && !bot.preparing,
  });
  const host = useMemo(
    () => ({
      call: callEntry,
      basePath: BOT_HOME + "/bots",
      recipient: { id: bot.agent_id, name: bot.name },
      isChief: bot.is_main,
      openSide,
      openReference,
      renderAvatar: (
        id: string | null | undefined,
        size: number,
        working: boolean,
      ) => {
        const sender = id ? roster.find((b) => b.agent_id === id) : bot;
        return sender ? (
          <BotCharacter
            bot={sender}
            size={size}
            state={
              working
                ? sender.agent_id === bot.agent_id &&
                  motion &&
                  motion !== "idle"
                  ? motion
                  : "working"
                : "idle"
            }
          />
        ) : null;
      },
      composerTop: (
        <>
          {composerTop}
          {!bot.is_private && (
            <BotPlacement
              key={bot.agent_id + (threadId ?? "")}
              bot={bot.agent_id}
            />
          )}
        </>
      ),
    }),
    [
      openSide,
      openReference,
      bot,
      roster,
      motion,
      composerTop,
      threadId,
      callEntry,
    ],
  );
  const standalone = isBotClient();
  const agent = agents.find((a) => a.agent_id === bot.agent_id);
  // Octop Bot cloud: a floating live screen while the Bot works on its cloud computer.
  const serverInfo = useBotServerInfo();
  const showCloudComputer =
    serverInfo?.capabilities.cloud_computer &&
    (bot.computer === "cloud" ||
      (bot.computer === undefined && serverInfo.edition === "cloud"));
  const capabilityLinks = [
    ["/personalization/memory", "nav.memory"],
    ["/workbench/browser", "chat.openBrowser"],
    ["/remote-desktop/desktop", "nav.remoteDesktop"],
    ["/personalization/channels", "nav.channels"],
    ["/connectors", "nav.connectors"],
    ["/skill-packages", "nav.skillPackages"],
    ["/acp", "nav.acp"],
    ["/tasks", "nav.tasks"],
    ["/token-usage", "nav.tokenUsage"],
  ].filter(([path]) => canAccessPath(user, path));
  return (
    <>
      {serverInfo?.edition === "desktop" && (
        <ComputerReverification key={bot.agent_id} />
      )}
      <div
        className={standalone ? directory.chatLayout : directory.transparent}
      >
        <div className={standalone ? directory.column : directory.transparent}>
          {standalone ? (
            <RoomIdentity
              actions={
                <>
                  {showCloudComputer && agent && !agent.is_shared && (
                    <CloudComputerToggle
                      key={bot.agent_id}
                      botId={bot.agent_id}
                    />
                  )}
                  {threadId && publicShareAvailable() ? (
                    <button
                      type="button"
                      className={directory.roomPill}
                      onClick={() => setSharing(true)}
                    >
                      {t("octopBot.share")}
                    </button>
                  ) : null}
                </>
              }
              expanded={details}
              onToggle={() => setDetails((v) => !v)}
              onList={onOpenList}
            >
              {title}
            </RoomIdentity>
          ) : (
            <header className={styles.header}>
              {title}
              <Space size={2}>
                {!standalone &&
                  agent?.kind === "expert" &&
                  !agent.is_shared &&
                  canAccessPath(user, "/remote-desktop/desktop") && (
                    <BotComputerSettings
                      key={bot.agent_id}
                      botId={bot.agent_id}
                    />
                  )}
                {showCloudComputer && agent && !agent.is_shared && (
                  <CloudComputerToggle
                    key={bot.agent_id}
                    botId={bot.agent_id}
                  />
                )}
                <Button
                  type="text"
                  title={t("octopBot.history")}
                  aria-label={t("octopBot.history")}
                  icon={<History size={17} />}
                  onClick={() => setPanel("history")}
                />
                <Button
                  type="text"
                  title={t("octopBot.side")}
                  aria-label={t("octopBot.side")}
                  icon={<MessagesSquare size={17} />}
                  onClick={() => openSide("")}
                />
                <Dropdown
                  trigger={["click"]}
                  menu={{
                    items: [
                      { key: "appearance", label: t("octopBot.avatar.title") },
                      ...(!standalone
                        ? [
                            {
                              key: "edit",
                              label: t("octopBot.botSettings"),
                              disabled: !agent,
                            },
                            { key: "privacy", label: t("octopBot.privacy") },
                            { key: "team", label: t("octopBot.teamMemory") },
                            {
                              key: "capabilities",
                              label: t("octopBot.capabilities"),
                              children: capabilityLinks.map(
                                ([path, label]) => ({
                                  key: path,
                                  label: t(label),
                                }),
                              ),
                            },
                          ]
                        : []),
                    ],
                    onClick: ({ key }) => {
                      if (key === "edit") setPanel("settings");
                      else if (key === "appearance") setPanel("appearance");
                      else if (key === "privacy") {
                        setPrivacyError("");
                        setPanel("privacy");
                      } else if (key === "team") setPanel("teamMemory");
                      else
                        navigate(
                          key === "/workbench/browser"
                            ? key +
                                "?bot_id=" +
                                encodeURIComponent(bot.agent_id)
                            : key,
                        );
                    },
                  }}
                >
                  <Button
                    type="text"
                    title={t("octopBot.botSettings")}
                    aria-label={t("octopBot.botSettings")}
                    icon={<Settings2 size={17} />}
                  />
                </Dropdown>
              </Space>
            </header>
          )}
          <LowCreditsBanner />
          <div className={styles.chat}>
            {bot.preparing ? (
              <Spin tip={t("botDirectory.preparingHint")} />
            ) : (
              <ChatRouteContext.Provider value={host}>
                <ChatPage />
              </ChatRouteContext.Provider>
            )}
          </div>
          {showCloudComputer && !details && agent && !agent.is_shared && (
            <CloudComputerFloat
              key={bot.agent_id}
              botId={bot.agent_id}
              botName={bot.name}
            />
          )}
        </div>
        {standalone && details && (
          <BotDetailsPanel
            onComputerChanged={onChanged}
            key={bot.agent_id}
            bot={bot}
            team={team}
            motion={motion}
            onClose={() => setDetails(false)}
            onHistory={() => setPanel("history")}
            onSide={() => openSide("")}
            onAppearance={() => setPanel("appearance")}
            onEdit={() => setPanel("settings")}
            onDelete={onDelete}
            onMemory={() => setPanel("teamMemory")}
            onPrivacy={() => {
              setPrivacyError("");
              setPanel("privacy");
            }}
          />
        )}
      </div>
      {sharing && threadId && (
        <ShareConversationDialog
          open
          agentId={bot.agent_id}
          threadId={threadId}
          onClose={() => setSharing(false)}
        />
      )}
      {panel === "history" && (
        <ThreadHistory
          key={bot.agent_id}
          agentId={bot.agent_id}
          currentThreadId={threadId}
          onNewChat={onNewChat}
          onClose={() => setPanel(null)}
        />
      )}
      {panel === "appearance" && (
        <AppearanceModal
          bot={bot}
          onClose={() => setPanel(null)}
          onSaved={() => {
            setPanel(null);
            onChanged();
          }}
        />
      )}
      {panel === "reference" && (
        <ReferenceDialog
          onClose={() => setPanel(null)}
          onPick={(value) => insertReference.current?.(value)}
        />
      )}
      {panel === "teamMemory" && <GroupMemory onClose={() => setPanel(null)} />}
      {panel === "privacy" && (
        <Drawer
          open
          title={t("octopBot.privacy")}
          onClose={() => setPanel(null)}
        >
          <Space>
            <Shield size={17} />
            <strong>{t("octopBot.privacy")}</strong>
            <Switch
              checked={bot.is_private}
              loading={privacySaving}
              disabled={
                !bot.is_private &&
                (!agent ||
                  agent.is_shared ||
                  agent.kind === "managed" ||
                  bot.is_main ||
                  inGroup)
              }
              onChange={async (value) => {
                setPrivacyError("");
                setPrivacySaving(true);
                try {
                  await octopBotApi.privacy(bot.agent_id, value);
                  onChanged();
                  setPanel(null);
                } catch (e) {
                  setPrivacyError(apiErrorMessage(e, t("octopBot.failed"), t));
                } finally {
                  setPrivacySaving(false);
                }
              }}
            />
          </Space>
          <p>{t("octopBot.privacyHelp")}</p>
          {privacyError && <Alert type="error" message={privacyError} />}
        </Drawer>
      )}
      {panel === "settings" && (
        <EditAgentDrawer
          avatarEditor={
            <Button
              type="text"
              onClick={() => setEditingAppearance(true)}
              icon={<BotCharacter bot={bot} size={28} />}
            >
              {t("octopBot.avatar.title")}
            </Button>
          }
          open
          agent={agent ?? null}
          onClose={() => setPanel(null)}
          onSaved={() => {
            setPanel(null);
            void refresh({ silent: true, force: true });
            onChanged();
          }}
        />
      )}
      {editingAppearance && panel === "settings" && (
        <AppearanceModal
          bot={bot}
          onClose={() => setEditingAppearance(false)}
          onSaved={() => {
            setEditingAppearance(false);
            onChanged();
          }}
        />
      )}
      {panel === "side" && (
        <Drawer
          open
          title={t("octopBot.side")}
          onClose={() => setPanel(null)}
          width={420}
          mask={false}
          extra={
            turns.length > 0 && (
              <Button
                type="text"
                size="small"
                disabled={busy}
                icon={<Trash2 size={14} />}
                onClick={() => {
                  setTurns([]);
                  snapshot.current = undefined;
                }}
              >
                {t("octopBot.sideClear")}
              </Button>
            )
          }
        >
          {!threadId ? (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={t("octopBot.sideNeedsThread")}
            />
          ) : (
            turns.length === 0 && (
              <p className={styles.sideEmpty}>{t("octopBot.sideEmpty")}</p>
            )
          )}
          {turns.map((turn, index) => (
            <div key={index} className={styles.sideTurn}>
              <div className={styles.sideQuestion}>
                <strong>{turn.question}</strong>
                {turn.answer && <CopyButton text={turn.answer} />}
              </div>
              {turn.error ? (
                <Alert
                  type="error"
                  message={turn.error}
                  action={
                    threadId && (
                      <Button
                        size="small"
                        disabled={busy}
                        onClick={() => {
                          setTurns((prev) => prev.filter((it) => it !== turn));
                          void ask(turn.question);
                        }}
                      >
                        {t("octopBot.retry")}
                      </Button>
                    )
                  }
                />
              ) : turn.answer ? (
                <div className={styles.sideAnswer}>
                  <LazyMarkdown content={turn.answer} />
                </div>
              ) : (
                <Spin size="small" />
              )}
            </div>
          ))}
          <div ref={sideEnd} />
          {threadId && (
            <div className={styles.sideComposer}>
              <Input.TextArea
                ref={sideInput}
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                placeholder={t("octopBot.sidePrompt")}
                aria-label={t("octopBot.sidePrompt")}
                autoSize={{ minRows: 3, maxRows: 8 }}
                onKeyDown={(e) => {
                  // Ctrl/⌘ + Enter sends; plain Enter keeps adding lines.
                  if (
                    e.key === "Enter" &&
                    (e.metaKey || e.ctrlKey) &&
                    !e.nativeEvent.isComposing &&
                    e.nativeEvent.keyCode !== 229
                  ) {
                    e.preventDefault();
                    void ask(draft);
                  }
                }}
              />
              <div className={styles.sideActions}>
                <small className={styles.muted}>
                  {t("octopBot.sideShortcut")}
                </small>
                <Button
                  className={styles.sideSend}
                  type="primary"
                  loading={busy}
                  disabled={!draft.trim()}
                  onClick={() => {
                    sideInput.current?.focus();
                    void ask(draft);
                  }}
                >
                  {t("octopBot.send")}
                </Button>
              </div>
            </div>
          )}
        </Drawer>
      )}
    </>
  );
}

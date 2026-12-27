import {
  Fragment,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import {
  Alert,
  Button,
  Drawer,
  Dropdown,
  Empty,
  Mentions,
  Popconfirm,
  Spin,
  Tag,
} from "antd";
import {
  ArrowUp,
  ArrowDown,
  BookOpen,
  ChevronRight,
  Flag,
  Folder,
  Link2,
  Paperclip,
  Plus,
  RotateCcw,
  X,
  Settings2,
} from "lucide-react";
import { Link } from "react-router-dom";
import type { MentionsRef } from "antd/es/mentions";
import { CopyButton, QuoteButton } from "../Chat/components/MessageTextActions";
import { dragHasFiles } from "../Chat/utils/droppedFiles";
import { useTranslation } from "react-i18next";
import {
  groupPeopleApi,
  octopBotApi,
  type BotGroup,
  type GroupDraft,
  type GroupGoal,
  type GroupMembers,
  type GroupMessage,
  type GroupPerson,
  type WorkspaceBot,
} from "../../api/modules/octopBot";
import { REPORT_REASONS, type Friend } from "../../api/modules/botFriends";
import { message } from "@/utils/antdMessage";
import LazyMarkdown from "../../components/Markdown/LazyMarkdown";
import { useServerTimezone } from "../../hooks/useServerTimezone";
import { apiErrorMessage } from "../../utils/apiError";
import {
  formatMessageTime,
  formatServerHourMinute,
  formatServerYmd,
} from "../../utils/formatMessageTime";
import { saveBlobAsFile } from "../../utils/saveBlobAsFile";
import { BOT_HOME } from "../../utils/botClientRoute";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import { roomDraft, type RoomRequest } from "./GroupRoomDraft";
import { resolveMentions } from "./groupMentions";
import { groupPollDelay } from "./groupRoomPolling";
import { goalCallEstimate } from "./goalEstimate";
import { memberErrorText } from "./memberError";
import groupStyles from "./GroupRoom.module.less";
import RoomIdentity from "./RoomIdentity";
import directory from "./directory.module.less";
import conversation from "./botConversation.module.less";
import {
  appearanceOf,
  colorStyle,
  BotCharacter,
  GroupCharacter,
} from "./BotCharacter";
import ExpertAgentAvatar from "../Chat/components/ExpertAgentAvatar";
import { GoalForm } from "./GroupForms";
import GroupMemory from "./GroupMemory";
import GroupFiles from "./GroupFiles";
import { GroupMembersSection, PersonAvatar, roomBot } from "./GroupPeople";
import ReferenceDialog from "./ReferenceDialog";
import styles from "./index.module.less";
import emptyGroupArt from "../../assets/bot/empty-group.webp";

export function mergeMessages(
  previous: GroupMessage[],
  incoming: GroupMessage[],
): GroupMessage[] {
  const known = new Set(previous.map((item) => item.message_id));
  const added = incoming.filter((item) => !known.has(item.message_id));
  return added.length ? [...previous, ...added] : previous;
}

function newRoomRequestId() {
  return Array.from(crypto.getRandomValues(new Uint32Array(4)), (word) =>
    word.toString(16).padStart(8, "0"),
  ).join("");
}

function GroupRoomView({
  group,
  bots,
  title,
  onOpenList,
  onOpenSettings,
  onNewGroup,
  onMember,
  onTimeline,
  onPreview,
  guide,
  onSent,
  friends,
  onLeft,
}: {
  group: BotGroup;
  /** My own Bots. */
  bots: WorkspaceBot[];
  title?: React.ReactNode;
  onOpenList?: () => void;
  onOpenSettings?: () => void;
  onNewGroup?: () => void;
  onMember?: (id: string) => void;
  onTimeline?: (id: string, rows: GroupMessage[]) => void;
  onPreview?: (key: string, text: string) => void;
  /** Onboarding guide shown above the composer. */
  guide?: React.ReactNode;
  /** A message from the composer reached the group. */
  onSent?: () => void;
  /** My Lynxce friends, when inviting them is possible here. */
  friends?: Friend[];
  /** I left this group. */
  onLeft?: () => void;
}) {
  const { t } = useTranslation();
  const standalone = Boolean(title);
  const mobile = Boolean(onOpenList);
  const [details, setDetails] = useState(false);
  const timezone = useServerTimezone();
  const [rows, setRows] = useState<GroupMessage[]>([]);
  const [drafts, setDrafts] = useState<GroupDraft[]>([]);
  const [goal, setGoal] = useState<GroupGoal | null>(null);
  const [goalOpen, setGoalOpen] = useState(false);
  const [memoryOpen, setMemoryOpen] = useState(false);
  const [filesOpen, setFilesOpen] = useState(false);
  const [referenceOpen, setReferenceOpen] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const [error, setError] = useState("");
  const [ready, setReady] = useState(false);
  const user = useCurrentUser();
  const composer = roomDraft(user?.id ?? null, group.group_id);
  const { text, attachments, sending, uploading, outbox, uploadError } =
    useSyncExternalStore(composer.subscribe, composer.read);
  const [historyError, setHistoryError] = useState("");
  const [newMessages, setNewMessages] = useState(0);
  const [away, setAway] = useState(false);
  const input = useRef<MentionsRef>(null);
  const previousCount = useRef(0);
  const setText = (value: string) => composer.patch({ text: value });
  const attach = (path: string) => {
    const state = composer.read();
    if (state.attachments.includes(path)) return;
    if (state.attachments.length >= 16) {
      composer.patch({ uploadError: t("octopBot.attachmentLimit") });
      return;
    }
    composer.patch({ attachments: [...state.attachments, path] });
  };
  const fileInput = useRef<HTMLInputElement>(null);
  const [reload, setReload] = useState(0);
  const list = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const cursor = useRef<string>();
  const active = useRef(true);
  const [roster, setRoster] = useState<GroupMembers | null>(null);
  const [rosterTick, setRosterTick] = useState(0);
  const owner = group.is_owner !== false;
  // Goals run on the owner's account; groups with friends get them later.
  const canGoal = owner && !group.collaborative;
  const memberKey = group.member_ids.join(",");
  const peopleEvents = rows.filter(
    (row) =>
      row.role === "event" && (row.event === "people" || row.event === "bots"),
  ).length;
  useEffect(() => {
    let live = true;
    void groupPeopleApi
      .members(group.group_id)
      .then((value) => live && setRoster(value))
      // Older servers have no members endpoint: the room shows my Bots only.
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [group.group_id, memberKey, peopleEvents, rosterTick]);
  const members = useMemo(
    () =>
      roster
        ? roster.bots
            .map((bot) =>
              roomBot(
                bot,
                bots.find((mine) => mine.agent_id === bot.agent_id),
              ),
            )
            .sort((a, b) => Number(bots.includes(b)) - Number(bots.includes(a)))
        : bots.filter((bot) => group.member_ids.includes(bot.agent_id)),
    [roster, bots, group.member_ids],
  );
  /** Every Bot that may speak here: the group's, then my others (past members). */
  const roomBots = useMemo(
    () => [
      ...members,
      ...bots.filter(
        (bot) => !members.some((m) => m.agent_id === bot.agent_id),
      ),
    ],
    [members, bots],
  );
  const groupBot = new Map(roster?.bots.map((bot) => [bot.agent_id, bot]));
  const people = new Map<string, GroupPerson>(
    roster?.people.map((person) => [person.lynxce_id, person]),
  );
  /** "<owner>'s · <Bot>" for a Bot someone else brought. */
  const botLabel = (id: string | null, fallback: string) => {
    const name = roomBots.find((bot) => bot.agent_id === id)?.name ?? fallback;
    const info = id ? groupBot.get(id) : undefined;
    const ownerName =
      info && !info.mine && info.owner_id
        ? people.get(info.owner_id)?.display_name
        : undefined;
    return ownerName
      ? t("botGroupPeople.botOf", { owner: ownerName, name })
      : name;
  };
  const mentionPeople = (roster?.people ?? []).filter(
    (person) => !person.is_me && person.state === "active" && person.lynxce_id,
  );
  const botNames = new Set(members.map((bot) => bot.name));
  const personToken = (person: GroupPerson) =>
    !person.display_name ||
    botNames.has(person.display_name) ||
    mentionPeople.some(
      (other) => other !== person && other.display_name === person.display_name,
    )
      ? person.lynxce_id
      : person.display_name;
  const report = async (row: GroupMessage, reason: string) => {
    try {
      await groupPeopleApi.reportMessage(
        group.group_id,
        row.message_id,
        reason,
      );
      void message.success(t("botFriends.reported"));
    } catch (e) {
      if (active.current) setError(describeError(e));
    }
  };
  const describeError = useCallback(
    (e: unknown) => apiErrorMessage(e, t("octopBot.failed"), t),
    [t],
  );
  useEffect(() => {
    let disposed = false;
    active.current = true;
    let quietPolls = 0;
    let busy = false;
    const live = () => busy || Boolean(composer.read().sending);
    const normalDelay = () => groupPollDelay(live(), quietPolls);
    const errors = new Map<string, string>();
    const poll = (
      name: string,
      read: () => Promise<void>,
      delay = normalDelay,
    ) => {
      let timer: ReturnType<typeof setTimeout>;
      let loading = false;
      const schedule = () => {
        clearTimeout(timer);
        if (!loading && !disposed && document.visibilityState !== "hidden")
          timer = setTimeout(load, delay());
      };
      const load = async () => {
        if (loading || disposed) return;
        clearTimeout(timer);
        loading = true;
        try {
          await read();
          errors.delete(name);
        } catch (e) {
          errors.set(name, describeError(e));
        } finally {
          loading = false;
          if (!disposed) {
            setHistoryError(Array.from(errors.values())[0] ?? "");
            if (name === "messages") setReady(true);
            schedule();
          }
        }
      };
      void load();
      return { load, schedule, stop: () => clearTimeout(timer) };
    };
    const timeline = poll("messages", async () => {
      const newRows = await octopBotApi.messages(
        group.group_id,
        cursor.current,
      );
      if (disposed) return;
      if (newRows.length)
        cursor.current = newRows[newRows.length - 1].message_id;
      quietPolls = live() || newRows.length ? 0 : quietPolls + 1;
      setRows((prev) => mergeMessages(prev, newRows));
    });
    const goalPoll = poll("goal", async () => {
      const value = await octopBotApi.goal(group.group_id);
      if (!disposed) setGoal(value);
    });
    const draftPoll = poll(
      "drafts",
      async () => {
        const value = await octopBotApi.drafts(group.group_id);
        if (disposed) return;
        const wasBusy = busy;
        busy = value.length > 0;
        if (busy && !wasBusy) timeline.schedule();
        if (wasBusy && !busy) void timeline.load();
        setDrafts(value);
      },
      () => (live() ? 500 : normalDelay()),
    );
    const polls = [timeline, goalPoll, draftPoll];
    const onVisibility = () => {
      for (const p of polls) {
        if (document.visibilityState === "visible") void p.load();
        else p.stop();
      }
    };
    let sending = composer.read().sending;
    const unsubscribe = composer.subscribe(() => {
      const next = composer.read().sending;
      if (next && next !== sending) {
        quietPolls = 0;
        void timeline.load();
        void draftPoll.load();
      }
      sending = next;
    });
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      disposed = true;
      active.current = false;
      polls.forEach((p) => p.stop());
      document.removeEventListener("visibilitychange", onVisibility);
      unsubscribe();
    };
  }, [group.group_id, describeError, reload, composer]);
  // The POST waits for the members to finish. Its connection can disappear
  // after the server has already committed the user's message.
  useEffect(() => {
    const state = composer.read();
    if (!state.outbox.length) return;
    const received = new Set(
      rows.filter((row) => row.role === "user").map((row) => row.request_id),
    );
    const confirmed = state.outbox.filter(
      (item) => item.id !== state.sending && received.has(item.id),
    );
    if (!confirmed.length) return;
    const restored = confirmed.some(
      (item) =>
        item.fromComposer &&
        !!item.error &&
        item.text === state.text &&
        JSON.stringify(item.paths) === JSON.stringify(state.attachments),
    );
    composer.patch({
      outbox: state.outbox.filter((item) => !confirmed.includes(item)),
      ...(restored ? { text: "", attachments: [] } : {}),
    });
    if (confirmed.some((item) => item.fromComposer)) onSent?.();
  }, [composer, rows, outbox, onSent]);
  useEffect(() => {
    if (ready && (rows.length || !historyError))
      onTimeline?.(group.group_id, rows);
  }, [group.group_id, ready, rows, historyError, onTimeline]);
  useEffect(() => {
    const added = rows.length - previousCount.current;
    previousCount.current = rows.length;
    if (follow.current && list.current)
      list.current.scrollTop = list.current.scrollHeight;
    else if (added > 0) setNewMessages((n) => n + added);
  }, [rows, drafts]);
  useEffect(() => {
    const timeline = list.current;
    if (!timeline || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => {
      if (follow.current && list.current)
        list.current.scrollTop = list.current.scrollHeight;
    });
    for (const item of timeline.querySelectorAll(
      "article[data-streaming], article:last-child",
    )) {
      observer.observe(item);
    }
    return () => observer.disconnect();
  }, [rows, drafts]);
  const jumpToLatest = () => {
    follow.current = true;
    if (list.current) list.current.scrollTop = list.current.scrollHeight;
    setAway(false);
    setNewMessages(0);
  };
  useEffect(() => {
    const last = rows.at(-1);
    if (standalone && last) {
      const speaker =
        roomBots.find((bot) => bot.agent_id === last.agent_id)?.name ??
        (last.role !== "user"
          ? ""
          : last.from_me === false
          ? roster?.people.find((p) => p.lynxce_id === last.sender_id)
              ?.display_name ?? ""
          : t("octopBot.you"));
      const text =
        last.text.trim() || last.attachment_paths?.at(-1)?.split("/").pop();
      if (text)
        onPreview?.(
          "group:" + group.group_id,
          (speaker ? speaker + " · " : "") + text,
        );
    }
  }, [rows, standalone, onPreview, group.group_id, roomBots, roster, t]);
  const deliver = async (request: RoomRequest) => {
    const state = composer.read();
    if (state.sending || state.uploading) return;
    const sameDraft =
      request.fromComposer &&
      state.text.trim() === request.text &&
      JSON.stringify(state.attachments) === JSON.stringify(request.paths);
    const pending = { ...request, error: undefined };
    composer.patch({
      sending: request.id,
      outbox: [...state.outbox.filter((it) => it.id !== request.id), pending],
      ...(sameDraft ? { text: "", attachments: [] } : {}),
    });
    jumpToLatest();
    try {
      const completed = await octopBotApi.send(
        group.group_id,
        request.text,
        request.mentions,
        request.id,
        request.paths,
        ...(request.people?.length ? ([request.people] as const) : []),
      );
      composer.patch({
        sending: null,
        outbox: composer.read().outbox.filter((it) => it.id !== request.id),
      });
      if (request.fromComposer) onSent?.();
      if (active.current) {
        setRows((prev) => mergeMessages(prev, completed));
        setReload((value) => value + 1);
      }
    } catch (e) {
      const current = composer.read();
      const restore = sameDraft && !current.text && !current.attachments.length;
      composer.patch({
        sending: null,
        outbox: current.outbox.map((it) =>
          it.id === request.id
            ? {
                ...it,
                error:
                  e instanceof TypeError
                    ? t("botGroupChat.unconfirmed")
                    : describeError(e),
              }
            : it,
        ),
        ...(restore ? { text: request.text, attachments: request.paths } : {}),
      });
      if (active.current) setReload((value) => value + 1);
    }
  };
  const send = () => {
    const state = composer.read(),
      message = state.text.trim();
    if (
      (!message && !state.attachments.length) ||
      state.sending ||
      state.uploading
    )
      return;
    const prior = state.outbox.find(
      (it) =>
        it.fromComposer &&
        it.text === message &&
        JSON.stringify(it.paths) === JSON.stringify(state.attachments),
    );
    if (prior) return deliver(prior);
    const addressedText = message
      .split("\n")
      .filter((line) => !line.trimStart().startsWith(">"))
      .join("\n");
    return deliver({
      id: newRoomRequestId(),
      text: message,
      paths: state.attachments,
      mentions: resolveMentions(addressedText, members),
      people: resolveMentions(
        addressedText,
        mentionPeople.map((person) => ({
          agent_id: person.lynxce_id,
          // A name shared with a Bot calls the Bot; the person needs @id.
          name: botNames.has(person.display_name) ? "" : person.display_name,
        })),
      ),
      fromComposer: true,
    });
  };
  const upload = async (files: File[]) => {
    const state = composer.read();
    if (!files.length || state.uploading || state.sending) return;
    if (files.length + state.attachments.length > 16) {
      composer.patch({ uploadError: t("octopBot.attachmentLimit") });
      return;
    }
    const failures: string[] = [];
    for (const [index, file] of files.entries()) {
      composer.patch({
        uploadError: "",
        uploading: t("botGroupChat.uploading", {
          name: file.name,
          index: index + 1,
          total: files.length,
        }),
      });
      try {
        const saved = await octopBotApi.upload(group.group_id, file);
        attach(saved.path);
      } catch (e) {
        failures.push(
          t("botGroupChat.uploadFailed", {
            name: file.name,
            reason: describeError(e),
          }),
        );
      }
    }
    composer.patch({ uploading: null, uploadError: failures.join("\n") });
  };
  const handleFileDrag = (event: React.DragEvent) => {
    if (!dragHasFiles(event.dataTransfer)) return;
    event.preventDefault();
    event.stopPropagation();
    const available = !sending && !uploading;
    event.dataTransfer.dropEffect = available ? "copy" : "none";
    setDragOver(available);
  };
  const handleFileDrop = (event: React.DragEvent) => {
    const transfer = event.dataTransfer;
    if (!dragHasFiles(transfer) && !transfer.files.length) return;
    event.preventDefault();
    event.stopPropagation();
    setDragOver(false);
    if (sending || uploading) return;
    if (
      Array.from(transfer.items ?? []).some(
        (item) => item.webkitGetAsEntry?.()?.isDirectory,
      )
    ) {
      composer.patch({ uploadError: t("botGroupChat.folderDrop") });
      return;
    }
    if (!transfer.files.length) {
      composer.patch({ uploadError: t("upload.emptyDrop") });
      return;
    }
    void upload(Array.from(transfer.files));
  };
  const handlePaste = (event: React.ClipboardEvent) => {
    if (sending || uploading) return;
    const clipboard = event.clipboardData;
    if (!clipboard) return;
    const files: File[] = [];
    if (clipboard.files && clipboard.files.length > 0) {
      files.push(...Array.from(clipboard.files));
    } else if (clipboard.items) {
      for (const item of Array.from(clipboard.items)) {
        if (item.kind === "file") {
          const file = item.getAsFile();
          if (file) files.push(file);
        }
      }
    }
    if (!files.length) return;
    event.preventDefault();
    void upload(files);
  };
  const mentionTokenFor = (bot: WorkspaceBot) =>
    members.some(
      (other) => other.agent_id !== bot.agent_id && other.name === bot.name,
    )
      ? bot.agent_id
      : bot.name;
  const insertMemberMention = (bot: WorkspaceBot) => {
    const token = "@" + mentionTokenFor(bot) + " ";
    const current = composer.read().text;
    const next = current
      ? current + (/\s$/.test(current) ? "" : " ") + token
      : token;
    setText(next);
    input.current?.focus();
  };
  const inputs = new Map(
    rows
      .filter((row) => row.role === "user")
      .map((row) => [row.request_id, row]),
  );
  const retryMember = (errorRow: GroupMessage, original: GroupMessage) => {
    if (!errorRow.agent_id) return;
    return deliver({
      id: "retry-" + errorRow.message_id,
      text: original.text,
      paths: original.attachment_paths ?? [],
      mentions: [errorRow.agent_id],
      fromComposer: false,
    });
  };
  const [continuing, setContinuing] = useState(false);
  const [goalBusy, setGoalBusy] = useState(false);
  const decideRevision = async (accept: boolean) => {
    setGoalBusy(true);
    try {
      const saved = await octopBotApi.decideRevision(group.group_id, accept);
      if (active.current) setGoal(saved);
    } catch (e) {
      if (active.current) setError(describeError(e));
    } finally {
      if (active.current) setGoalBusy(false);
    }
  };
  const setGoalStatus = async (status: GroupGoal["status"]) => {
    if (!goal) return;
    setGoalBusy(true);
    try {
      const saved = await octopBotApi.saveGoal(group.group_id, {
        ...goal,
        status,
      });
      if (active.current) setGoal(saved);
    } catch (e) {
      if (active.current) setError(describeError(e));
    } finally {
      if (active.current) setGoalBusy(false);
    }
  };
  const [stopping, setStopping] = useState(false);
  const resume = async () => {
    setContinuing(true);
    try {
      const done = await octopBotApi.continueRoom(group.group_id);
      if (active.current) setRows((prev) => mergeMessages(prev, done));
    } catch (e) {
      if (active.current) setError(describeError(e));
    } finally {
      if (active.current) setContinuing(false);
    }
  };
  const stopAll = async () => {
    setStopping(true);
    try {
      await octopBotApi.stopRoom(group.group_id);
      setReload((n) => n + 1);
    } catch (e) {
      if (active.current) setError(describeError(e));
    } finally {
      if (active.current) setStopping(false);
    }
  };
  const fileName = (path: string) => path.split("/").pop() || path;
  const download = async (path: string) => {
    try {
      await saveBlobAsFile(
        await octopBotApi.download(group.group_id, path),
        fileName(path),
      );
    } catch (e) {
      if (active.current) setError(describeError(e));
    }
  };
  const info = details && (
    <div className={directory.groupInfo}>
      <div className={directory.panelActions}>
        {owner && (
          <button
            type="button"
            title={t("octopBot.groupSettings")}
            aria-label={t("octopBot.groupSettings")}
            onClick={onOpenSettings}
          >
            <Settings2 size={16} />
          </button>
        )}
        <button
          type="button"
          title={t("common.close")}
          aria-label={t("common.close")}
          onClick={() => setDetails(false)}
        >
          <X size={16} />
        </button>
      </div>
      <GroupCharacter members={members} size={62} />
      <h2>{group.name}</h2>
      <small>
        {t("octopBot.memberCount", {
          count:
            members.length +
            (group.collaborative ? roster?.people.length ?? 0 : 0),
        })}
      </small>
      <p>{t("botDirectory.groupHistoryHelp")}</p>
      {onNewGroup && owner && (
        <Button icon={<Plus size={15} />} onClick={onNewGroup}>
          {t("botDirectory.newGroupWithMembers")}
        </Button>
      )}
      {roster ? (
        <GroupMembersSection
          group={group}
          roster={roster}
          bots={bots}
          friends={friends}
          onMember={onMember}
          onChanged={(value) =>
            value ? setRoster(value) : setRosterTick((n) => n + 1)
          }
          onLeft={onLeft}
        />
      ) : (
        <div className={directory.infoSection}>
          <h3>{t("octopBot.members")}</h3>
          {members.map((bot) => (
            <button
              type="button"
              key={bot.agent_id}
              onClick={() => onMember?.(bot.agent_id)}
            >
              <BotCharacter bot={bot} size={26} />
              <span>{bot.name}</span>
              {bot.agent_id === group.admin_id && (
                <small>{t("octopBot.admin")}</small>
              )}
              <ChevronRight size={14} className={groupStyles.memberArrow} />
            </button>
          ))}
        </div>
      )}
      <div className={directory.infoSection}>
        {canGoal && (
          <button type="button" onClick={() => setGoalOpen(true)}>
            <Flag size={15} />
            <span>{goal?.title || t("octopBot.setGoal")}</span>
            {goal && <small>{t("octopBot." + goal.status)}</small>}
          </button>
        )}
        {owner && (
          <button type="button" onClick={() => setMemoryOpen(true)}>
            <BookOpen size={15} />
            <span>{t("octopBot.groupMemory")}</span>
          </button>
        )}
        <button type="button" onClick={() => setFilesOpen(true)}>
          <Folder size={15} />
          <span>{t("octopBot.groupFiles")}</span>
        </button>
      </div>
    </div>
  );
  return (
    <div className={standalone ? directory.chatLayout : directory.transparent}>
      <section className={standalone ? directory.groupRoom : styles.room}>
        {standalone ? (
          <RoomIdentity
            expanded={details}
            onToggle={() => setDetails((v) => !v)}
            onList={onOpenList}
          >
            {title}
          </RoomIdentity>
        ) : (
          <div className={styles.roomTools}>
            {canGoal && (
              <Button
                type="text"
                size="small"
                icon={<Flag size={15} />}
                onClick={() => setGoalOpen(true)}
              >
                {goal?.title || t("octopBot.setGoal")}
              </Button>
            )}
            {goal && (
              <>
                <Tag>{t("octopBot." + goal.status)}</Tag>
                <span className={styles.muted}>
                  {
                    goal.stages.filter((stage) => stage.status === "passed")
                      .length
                  }
                  /{goal.stages.length}
                </span>
              </>
            )}
            {owner && (
              <Button
                size="small"
                type="text"
                icon={<BookOpen size={15} />}
                onClick={() => setMemoryOpen(true)}
              >
                {t("octopBot.groupMemory")}
              </Button>
            )}
            <Button
              size="small"
              type="text"
              icon={<Folder size={15} />}
              onClick={() => setFilesOpen(true)}
            >
              {t("octopBot.groupFiles")}
            </Button>
          </div>
        )}
        <div className={groupStyles.timelineArea}>
          <div
            className={standalone ? directory.timeline : styles.timeline}
            role="region"
            aria-label={group.name}
            ref={list}
            onScroll={(e) => {
              const el = e.currentTarget;
              follow.current =
                el.scrollHeight - el.scrollTop - el.clientHeight < 80;
              setAway(!follow.current);
              if (follow.current) setNewMessages(0);
            }}
          >
            {!ready ? (
              <Spin />
            ) : (
              // A failed first load is not an empty room: the retry alert explains it.
              !rows.length &&
              !historyError && (
                <Empty
                  className={styles.illustratedEmpty}
                  image={<img src={emptyGroupArt} alt="" />}
                  description={t("octopBot.groupWelcome")}
                >
                  {members.length > 0 && (
                    <div className={groupStyles.quickStart}>
                      <small>{t("botGroupChat.quickMentionHint")}</small>
                      <div className={groupStyles.quickChips}>
                        {members.map((bot) => (
                          <button
                            key={bot.agent_id}
                            type="button"
                            className={groupStyles.quickChip}
                            onClick={() => insertMemberMention(bot)}
                          >
                            <BotCharacter bot={bot} size={20} badges={false} />
                            <span>@{bot.name}</span>
                          </button>
                        ))}
                        {!goal && canGoal && (
                          <button
                            type="button"
                            className={groupStyles.quickChip}
                            onClick={() => setGoalOpen(true)}
                          >
                            <Flag size={14} aria-hidden />
                            <span>{t("octopBot.setGoal")}</span>
                          </button>
                        )}
                      </div>
                    </div>
                  )}
                </Empty>
              )
            )}
            {rows.map((row, index) => {
              const speaker = roomBots.find(
                (bot) => bot.agent_id === row.agent_id,
              );
              const activity = row.stage_number
                ? t(
                    row.is_wrap_up
                      ? "botGroupChat.stageReview"
                      : "botGroupChat.stageWork",
                    { stage: row.stage_number },
                  )
                : row.is_wrap_up
                ? t("botGroupChat.wrapUp")
                : null;
              const original =
                row.role === "error" &&
                speaker &&
                group.member_ids.includes(speaker.agent_id) &&
                !inputs.has("retry-" + row.message_id)
                  ? inputs.get(row.request_id)
                  : undefined;
              const stamp = row.created_at * 1000;
              const date =
                standalone &&
                (!index ||
                  formatServerYmd(stamp, timezone) !==
                    formatServerYmd(
                      rows[index - 1].created_at * 1000,
                      timezone,
                    ));
              if (row.role === "event")
                return (
                  <div
                    key={row.message_id}
                    role="status"
                    className={groupStyles.eventLine}
                  >
                    <span>{row.text}</span>
                    {(row.event === "limit" || row.event === "no_progress") &&
                      index === rows.length - 1 && (
                        <Button
                          size="small"
                          type="primary"
                          loading={continuing}
                          disabled={Boolean(sending || uploading)}
                          onClick={() => void resume()}
                        >
                          {t("botGroupChat.continue")}
                        </Button>
                      )}
                  </div>
                );
              const handedBy = row.reply_to
                ? roomBots.find(
                    (bot) => bot.agent_id === row.reply_to?.from_agent,
                  )
                : undefined;
              // Someone else in the group wrote this (older servers: always me).
              const person =
                row.role === "user" && row.from_me === false
                  ? people.get(row.sender_id ?? "") ?? {
                      lynxce_id: row.sender_id ?? "",
                      display_name: row.sender_id ?? "",
                      avatar_url: "",
                      role: "member" as const,
                      state: "active" as const,
                      is_me: false,
                    }
                  : undefined;
              const info = row.agent_id
                ? groupBot.get(row.agent_id)
                : undefined;
              const caller = inputs.get(row.request_id)?.sender_id;
              // A Bot ran for someone other than its owner: a guest turn.
              const guest =
                row.role === "assistant" &&
                Boolean(group.collaborative) &&
                !!info &&
                (caller && info.owner_id
                  ? caller !== info.owner_id
                  : !info.mine);
              const article = (
                <article
                  data-quotable-message=""
                  className={standalone ? directory.message : styles.message}
                  data-role={person ? "person" : row.role}
                  data-wrap-up={(standalone && row.is_wrap_up) || undefined}
                  style={
                    standalone && speaker
                      ? colorStyle(appearanceOf(speaker).color)
                      : undefined
                  }
                >
                  {person ? (
                    <PersonAvatar person={person} size={30} />
                  ) : row.role === "user" ? (
                    standalone ? null : (
                      <ExpertAgentAvatar iconName="user" size={30} />
                    )
                  ) : (
                    <BotCharacter
                      bot={speaker}
                      size={30}
                      admin={row.agent_id === group.admin_id}
                    />
                  )}
                  <div
                    className={
                      standalone ? directory.messageBody : styles.messageBody
                    }
                  >
                    <header>
                      <strong>
                        {person
                          ? person.display_name
                          : row.role === "user"
                          ? t("octopBot.you")
                          : botLabel(
                              row.agent_id,
                              speaker?.name || row.agent_id || group.name,
                            )}
                      </strong>
                      {guest && (
                        <small
                          className={groupStyles.guestTag}
                          title={t("botGroupPeople.guestHint")}
                        >
                          {t("botGroupPeople.guest")}
                        </small>
                      )}
                      {activity ? (
                        <small className={directory.admin}>{activity}</small>
                      ) : (
                        standalone &&
                        speaker &&
                        row.agent_id === group.admin_id && (
                          <small className={directory.admin}>
                            {t("octopBot.admin")}
                          </small>
                        )
                      )}
                      {row.reply_to && (
                        <small
                          className={groupStyles.replyTo}
                          title={row.reply_to.task}
                        >
                          {t("botGroupChat.replyTo", {
                            name:
                              handedBy?.name ?? row.reply_to.from_agent ?? "",
                            task: row.reply_to.task,
                          })}
                        </small>
                      )}
                      <small>
                        {standalone
                          ? formatServerHourMinute(stamp, timezone)
                          : formatMessageTime(stamp, timezone)}
                      </small>
                      {standalone && row.text.trim() && (
                        <span className={directory.messageActions}>
                          <CopyButton text={row.text} />
                          <QuoteButton
                            text={row.text}
                            onQuote={(quote) => {
                              setText(quote + composer.read().text);
                              input.current?.focus();
                            }}
                          />
                        </span>
                      )}
                    </header>
                    <div
                      data-quote-body=""
                      className={
                        standalone
                          ? [
                              directory.bubble,
                              row.role === "error"
                                ? ""
                                : row.role === "user" && !person
                                ? conversation.outgoing
                                : conversation.incoming,
                            ].join(" ")
                          : directory.transparent
                      }
                    >
                      {row.role === "error" ? (
                        <Alert
                          type="error"
                          className={groupStyles.memberError}
                          message={memberErrorText(row.text, t)}
                          action={
                            original && (
                              <Button
                                size="small"
                                icon={<RotateCcw size={13} />}
                                disabled={Boolean(sending || uploading)}
                                onClick={() => void retryMember(row, original)}
                              >
                                {t("botGroupChat.retryMember")}
                              </Button>
                            )
                          }
                        />
                      ) : (
                        <LazyMarkdown content={row.text} />
                      )}
                      {row.thread_id && row.agent_id && (
                        <Link
                          className={groupStyles.memberLink}
                          to={
                            BOT_HOME +
                            "/bots/" +
                            encodeURIComponent(row.agent_id) +
                            "/" +
                            encodeURIComponent(row.thread_id)
                          }
                        >
                          {t("octopBot.openApproval")}
                          <ChevronRight size={13} aria-hidden="true" />
                        </Link>
                      )}
                      {row.attachment_paths?.map((path) => (
                        <Button
                          key={path}
                          className={groupStyles.fileLink}
                          title={fileName(path)}
                          type="link"
                          icon={<Paperclip size={14} />}
                          onClick={() => void download(path)}
                        >
                          {fileName(path)}
                        </Button>
                      ))}
                    </div>
                  </div>
                </article>
              );
              return (
                <Fragment key={row.message_id}>
                  {date && (
                    <time
                      className={conversation.date}
                      dateTime={new Date(stamp).toISOString()}
                    >
                      {formatServerYmd(stamp, timezone)}
                    </time>
                  )}
                  {standalone &&
                    newMessages > 0 &&
                    index === rows.length - newMessages && (
                      <div className={conversation.date}>
                        {t("botGroupChat.newMessages", {
                          count: newMessages,
                        })}
                      </div>
                    )}
                  {person ? (
                    <Dropdown
                      trigger={["contextMenu"]}
                      menu={{
                        items: [
                          {
                            type: "group",
                            key: "report",
                            label: t("botGroupPeople.reportTitle"),
                            children: REPORT_REASONS.map((reason, i) => ({
                              key: reason,
                              label: t("botFriends.reasons." + i),
                            })),
                          },
                        ],
                        onClick: ({ key }) => void report(row, key),
                      }}
                    >
                      {article}
                    </Dropdown>
                  ) : (
                    article
                  )}
                </Fragment>
              );
            })}
            {drafts
              .filter(
                (draft) =>
                  draft.text &&
                  !rows.some(
                    (row) =>
                      row.agent_id === draft.agent_id &&
                      row.request_id === draft.request_id &&
                      row.text === draft.text,
                  ),
              )
              .map((draft) => {
                const speaker = roomBots.find(
                  (bot) => bot.agent_id === draft.agent_id,
                );
                return (
                  <article
                    key={draft.request_id + ":" + draft.agent_id}
                    className={standalone ? directory.message : styles.message}
                    data-role="assistant"
                    data-streaming=""
                    style={
                      standalone && speaker
                        ? colorStyle(appearanceOf(speaker).color)
                        : undefined
                    }
                  >
                    <BotCharacter
                      bot={speaker}
                      size={30}
                      admin={draft.agent_id === group.admin_id}
                      state="working"
                    />
                    <div
                      className={
                        standalone ? directory.messageBody : styles.messageBody
                      }
                    >
                      <header>
                        <strong>
                          {botLabel(draft.agent_id, draft.agent_id)}
                        </strong>
                        {standalone ? (
                          <span
                            role="status"
                            className={conversation.liveStatus}
                          >
                            {t("chat.generating")}
                          </span>
                        ) : (
                          <Spin size="small" />
                        )}
                      </header>
                      <div
                        className={
                          standalone
                            ? [directory.bubble, conversation.incoming].join(
                                " ",
                              )
                            : directory.transparent
                        }
                      >
                        {draft.text.trim() ? (
                          <LazyMarkdown content={draft.text} isStreaming />
                        ) : (
                          <Spin size="small" />
                        )}
                      </div>
                    </div>
                  </article>
                );
              })}
          </div>
          {away && (
            <Button
              className={groupStyles.jump}
              icon={<ArrowDown size={14} />}
              size="small"
              onClick={jumpToLatest}
            >
              {newMessages
                ? t("botGroupChat.newMessages", { count: newMessages })
                : t("botGroupChat.latest")}
            </Button>
          )}
        </div>
        {drafts.length > 0 && (
          <div className={groupStyles.stopBar}>
            <Button
              size="small"
              danger
              loading={stopping}
              title={t("botGroupChat.stopAllHint")}
              onClick={() => void stopAll()}
            >
              {t("botGroupChat.stopAll")}
            </Button>
          </div>
        )}
        {standalone &&
          owner &&
          goal &&
          goal.status !== "done" &&
          goal.status !== "stopped" && (
            <div className={groupStyles.goalBar}>
              <button type="button" onClick={() => setGoalOpen(true)}>
                <Flag size={15} aria-hidden />
                <span>{goal.title}</span>
                <small>
                  {goal.status === "draft"
                    ? t("octopBot.draft")
                    : t("botGroupChat.goalProgress", {
                        done: goal.stages.filter((s) => s.status === "passed")
                          .length,
                        total: goal.stages.length,
                      })}
                </small>
                {goal.status !== "draft" && goal.stages.length > 0 && (
                  <span className={groupStyles.goalTrack} aria-hidden="true">
                    <span
                      className={groupStyles.goalFill}
                      style={{
                        width: `${Math.round(
                          (goal.stages.filter((s) => s.status === "passed")
                            .length /
                            goal.stages.length) *
                            100,
                        )}%`,
                      }}
                    />
                  </span>
                )}
              </button>
              {goal.revision && (
                <>
                  <small title={goal.revision.reason}>
                    {t("botGoal.revisionPending", {
                      reason: goal.revision.reason,
                    })}
                  </small>
                  <Button
                    size="small"
                    type="primary"
                    loading={goalBusy}
                    onClick={() => void decideRevision(true)}
                  >
                    {t("botGoal.acceptRevision")}
                  </Button>
                  <Button
                    size="small"
                    loading={goalBusy}
                    onClick={() => void decideRevision(false)}
                  >
                    {t("botGoal.rejectRevision")}
                  </Button>
                </>
              )}
              {goal.status === "draft" &&
                goal.criteria.trim() &&
                goal.stages.length > 0 && (
                  <>
                    <small>
                      {t("botGoal.estimate", { count: goalCallEstimate(goal) })}
                    </small>
                    <Button
                      size="small"
                      type="primary"
                      disabled={Boolean(sending || uploading || drafts.length)}
                      onClick={() =>
                        void deliver({
                          id: newRoomRequestId(),
                          text: t("botGroupChat.activateCommand"),
                          mentions: [],
                          paths: [],
                          fromComposer: false,
                        })
                      }
                    >
                      {t("botGroupChat.activateGoal")}
                    </Button>
                  </>
                )}
              {goal.status === "active" && (
                <>
                  <Button
                    size="small"
                    disabled={Boolean(sending || uploading || drafts.length)}
                    onClick={() =>
                      void deliver({
                        id: newRoomRequestId(),
                        text: t("botGroupChat.resumeCommand"),
                        mentions: [],
                        paths: [],
                        fromComposer: false,
                      })
                    }
                  >
                    {t("botGroupChat.resumeGoal")}
                  </Button>
                  <Button
                    size="small"
                    loading={goalBusy}
                    onClick={() => void setGoalStatus("paused")}
                  >
                    {t("botGoal.pause")}
                  </Button>
                </>
              )}
              {(goal.status === "paused" || goal.status === "waiting_user") &&
                !goal.revision && (
                  <Button
                    size="small"
                    type="primary"
                    loading={goalBusy}
                    onClick={() => void setGoalStatus("active")}
                  >
                    {t("botGoal.resume")}
                  </Button>
                )}
              {goal.status !== "draft" && (
                <Popconfirm
                  title={t("botGoal.stopConfirm")}
                  okText={t("botGoal.stop")}
                  cancelText={t("common.cancel")}
                  onConfirm={() => void setGoalStatus("stopped")}
                >
                  <Button size="small" danger loading={goalBusy}>
                    {t("botGoal.stop")}
                  </Button>
                </Popconfirm>
              )}
            </div>
          )}
        {guide}
        <div
          className={[
            standalone
              ? [directory.compose, conversation.composerShell].join(" ")
              : styles.compose,
            dragOver ? groupStyles.dropActive : "",
          ].join(" ")}
          onDragEnter={handleFileDrag}
          onDragOver={handleFileDrag}
          onDragLeave={(event) => {
            const next = event.relatedTarget;
            if (!(next instanceof Node && event.currentTarget.contains(next)))
              setDragOver(false);
          }}
          onDrop={handleFileDrop}
          onPaste={handlePaste}
        >
          {dragOver && (
            <span className={groupStyles.dropHint} role="status">
              {t("botGroupChat.dropFiles")}
            </span>
          )}
          {standalone && (
            <Dropdown
              trigger={["click"]}
              menu={{
                items: [
                  {
                    key: "upload",
                    label: t("common.upload"),
                    icon: <Paperclip size={15} />,
                    disabled:
                      Boolean(sending || uploading) || attachments.length >= 16,
                  },
                  {
                    key: "reference",
                    label: t("octopBot.reference"),
                    icon: <Link2 size={15} />,
                    disabled: Boolean(sending),
                  },
                  {
                    key: "files",
                    label: t("octopBot.groupFiles"),
                    icon: <Folder size={15} />,
                  },
                ],
                onClick: ({ key }) => {
                  if (key === "upload") fileInput.current?.click();
                  else if (key === "reference") setReferenceOpen(true);
                  else setFilesOpen(true);
                },
              }}
            >
              <Button
                type="text"
                loading={Boolean(uploading)}
                className={directory.composePlus}
                title={t("chat.composerMore")}
                aria-label={t("chat.composerMore")}
                icon={<Plus size={17} />}
              />
            </Dropdown>
          )}
          {attachments.length > 0 && (
            <div
              className={[styles.attachments, groupStyles.attachments].join(
                " ",
              )}
            >
              {attachments.map((path) => (
                <Tag
                  key={path}
                  closable={!sending && !uploading}
                  onClose={() =>
                    composer.patch({
                      attachments: composer
                        .read()
                        .attachments.filter((p) => p !== path),
                    })
                  }
                >
                  <span title={fileName(path)}>{fileName(path)}</span>
                </Tag>
              ))}
            </div>
          )}
          {outbox.some((it) => it.id !== sending) && (
            <div className={groupStyles.failures}>
              {outbox
                .filter((it) => it.id !== sending)
                .map((it) => (
                  <Alert
                    key={it.id}
                    className={groupStyles.failure}
                    type="error"
                    showIcon
                    message={it.error || t("botGroupChat.unconfirmed")}
                    description={it.text || it.paths.map(fileName).join(", ")}
                    closable
                    onClose={() =>
                      composer.patch({
                        outbox: composer
                          .read()
                          .outbox.filter((item) => item.id !== it.id),
                      })
                    }
                    action={
                      <Button
                        size="small"
                        disabled={Boolean(sending || uploading)}
                        onClick={() => void deliver(it)}
                      >
                        {t("botGroupChat.retrySend")}
                      </Button>
                    }
                  />
                ))}
            </div>
          )}
          {historyError && (
            <Alert
              type="warning"
              message={historyError}
              action={
                <Button size="small" onClick={() => setReload((n) => n + 1)}>
                  {t("octopBot.retry")}
                </Button>
              }
            />
          )}
          {uploadError && (
            <Alert
              type="error"
              showIcon
              message={uploadError}
              closable
              onClose={() => composer.patch({ uploadError: "" })}
            />
          )}
          {(sending || uploading) && (
            <div className={groupStyles.status} role="status">
              <Spin size="small" />
              {uploading || t("botGroupChat.sending")}
            </div>
          )}
          {error && (
            <Alert
              type="error"
              showIcon
              message={error}
              closable
              onClose={() => setError("")}
            />
          )}
          <Mentions
            ref={input}
            value={text}
            onChange={setText}
            aria-label={t("octopBot.message")}
            placeholder={
              standalone
                ? t("botDirectory.messageTo", { name: group.name })
                : t("octopBot.groupPrompt")
            }
            autoSize={{ minRows: standalone ? 1 : 2, maxRows: 6 }}
            options={[
              ...mentionPeople.map((person) => ({
                key: "person:" + person.lynxce_id,
                value: personToken(person),
                label: (
                  <span className={groupStyles.mentionOption}>
                    <PersonAvatar person={person} size={20} />
                    <span>{person.display_name}</span>
                    <small>{t("botGroupPeople.mentionPerson")}</small>
                  </span>
                ),
              })),
              ...members.map((bot) => {
                const info = groupBot.get(bot.agent_id);
                const theirs = Boolean(info && !info.mine);
                const closed = theirs && !info?.accepts_guests;
                return {
                  key: bot.agent_id,
                  value: mentionTokenFor(bot),
                  disabled: closed,
                  label: (
                    <span className={groupStyles.mentionOption}>
                      <BotCharacter bot={bot} size={20} badges={false} />
                      <span>{botLabel(bot.agent_id, bot.name)}</span>
                      {bot.agent_id === group.admin_id && (
                        <small>{t("octopBot.admin")}</small>
                      )}
                      {group.collaborative && (
                        <small>
                          {t(
                            closed
                              ? "botGroupPeople.mentionClosed"
                              : theirs
                              ? "botGroupPeople.mentionGuest"
                              : "botGroupPeople.mentionMine",
                          )}
                        </small>
                      )}
                    </span>
                  ),
                };
              }),
            ]}
            onPressEnter={(event) => {
              if (
                event.nativeEvent.isComposing ||
                event.nativeEvent.keyCode === 229
              )
                return;
              if (
                (standalone && !event.shiftKey) ||
                event.metaKey ||
                event.ctrlKey
              ) {
                event.preventDefault();
                void send();
              }
            }}
          />
          {!standalone && (
            <Button
              type="text"
              title={t("common.upload")}
              aria-label={t("common.upload")}
              icon={<Paperclip size={16} />}
              loading={Boolean(uploading)}
              disabled={
                Boolean(sending || uploading) || attachments.length >= 16
              }
              onClick={() => fileInput.current?.click()}
            />
          )}
          <input
            type="file"
            multiple
            hidden
            ref={fileInput}
            onChange={(e) => {
              const files = Array.from(e.currentTarget.files ?? []);
              e.currentTarget.value = "";
              void upload(files);
            }}
          />
          {!standalone && (
            <Button
              type="text"
              disabled={Boolean(sending)}
              icon={<Link2 size={15} />}
              onClick={() => setReferenceOpen(true)}
            >
              {t("octopBot.reference")}
            </Button>
          )}
          <Button
            type="primary"
            className={
              standalone
                ? [directory.send, conversation.send].join(" ")
                : undefined
            }
            aria-label={t("octopBot.send")}
            loading={Boolean(sending)}
            disabled={
              Boolean(uploading || sending) ||
              (!text.trim() && !attachments.length)
            }
            icon={<ArrowUp size={16} />}
            onClick={() => {
              // Keep typing flow: the button disables itself once the draft clears.
              input.current?.focus();
              void send();
            }}
          >
            {!standalone && t("octopBot.send")}
          </Button>
        </div>
        {goalOpen && owner && (
          <GoalForm
            group={group}
            bots={bots}
            goal={goal}
            onClose={() => setGoalOpen(false)}
            onSaved={(value) => {
              setGoal(value);
              setGoalOpen(false);
            }}
          />
        )}
        {memoryOpen && owner && (
          <GroupMemory
            id={group.group_id}
            onClose={() => setMemoryOpen(false)}
          />
        )}
        {filesOpen && (
          <GroupFiles
            id={group.group_id}
            onClose={() => setFilesOpen(false)}
            onAttach={
              sending || uploading
                ? undefined
                : (path) => {
                    attach(path);
                    setFilesOpen(false);
                  }
            }
          />
        )}
        {referenceOpen && (
          <ReferenceDialog
            onClose={() => setReferenceOpen(false)}
            onPick={(value) =>
              setText(
                [composer.read().text, value].filter(Boolean).join("\n\n"),
              )
            }
          />
        )}
      </section>
      {standalone &&
        details &&
        (mobile ? (
          <Drawer
            placement="right"
            width={292}
            open
            closable={false}
            onClose={() => setDetails(false)}
            styles={{ body: { padding: 0 } }}
          >
            {info}
          </Drawer>
        ) : (
          <aside
            className={directory.infoPanel}
            onKeyDown={(event) => {
              if (event.key === "Escape" && !event.defaultPrevented) {
                event.stopPropagation();
                setDetails(false);
              }
            }}
          >
            {info}
          </aside>
        ))}
    </div>
  );
}

export default function GroupRoom(
  props: React.ComponentProps<typeof GroupRoomView>,
) {
  const user = useCurrentUser();
  return (
    <GroupRoomView
      key={JSON.stringify([user?.id, props.group.group_id])}
      {...props}
    />
  );
}

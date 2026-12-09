import {
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import {
  ChevronDown,
  ChevronUp,
  CircleCheck,
  CircleHelp,
  CircleStop,
  Loader2,
  Mic,
  MicOff,
  Phone,
  PhoneOff,
  PictureInPicture2,
  RotateCcw,
  Settings2,
  Coins,
  TriangleAlert,
  X,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import {
  voiceAvatarUrl,
  type VoiceCallVoice,
} from "../../api/modules/voiceCall";
import {
  formatCallDuration,
  networkQuality,
  type NetworkQuality,
} from "../../utils/voiceCall/audio";
import {
  callErrorAction,
  callErrorKey,
  type MicProblem,
} from "../../utils/voiceCall/errors";
import { floatingWindowEnabled } from "../../utils/voiceCall/floatPref";
import type { CallSnapshot, CallTask, VoiceCallEngine } from "./callEngine";
import CallDock from "./CallDock";
import CallMini from "./CallMini";
import { useDesktopCallFloat } from "./useDesktopCallFloat";
import { pipSupported, usePictureInPicture } from "./usePictureInPicture";
import { getDesktopBridge } from "../../utils/desktopBridge";
import { VoiceAvatar } from "./VoicePicker";
import styles from "./voiceCall.module.less";

export type VoiceCallView =
  | { kind: "preparing" }
  | { kind: "mic"; problem: MicProblem }
  | { kind: "engine"; engine: VoiceCallEngine };

export interface VoiceCallOverlayProps {
  view: VoiceCallView;
  botName: string;
  /** The Bot's own avatar, shown as a small badge on the voice portrait. */
  botAvatar: ReactNode;
  /** The voice the call starts with (until ``ready`` names it). */
  initialVoice?: VoiceCallVoice;
  findVoice: (id: string | null | undefined) => VoiceCallVoice | undefined;
  onClose: () => void;
  onRetry: () => void;
  onOpenSettings: () => void;
  onTopUp?: () => void;
  topUpLoading?: boolean;
}

const idleStore = {
  subscribe: () => () => {},
  getSnapshot: () => null,
};

const ENDED_CLOSE_MS = 1800;

/** Full screen on phones, a large panel on desktop: the live call. */
export default function VoiceCallOverlay(props: VoiceCallOverlayProps) {
  const {
    view,
    botName,
    botAvatar,
    initialVoice,
    findVoice,
    onClose,
    onRetry,
    onOpenSettings,
    onTopUp,
    topUpLoading,
  } = props;
  const { t } = useTranslation();
  const engine = view.kind === "engine" ? view.engine : null;
  const snapshot = useSyncExternalStore<CallSnapshot | null>(
    engine?.subscribe ?? idleStore.subscribe,
    engine?.getSnapshot ?? idleStore.getSnapshot,
  );
  const phase = snapshot?.phase;
  const voice = findVoice(snapshot?.voice) ?? initialVoice;
  const [now, setNow] = useState(() => performance.now());
  const [captionsOpen, setCaptionsOpen] = useState(false);
  const [flash, setFlash] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const hangupButton = useRef<HTMLButtonElement>(null);
  const captionsScroll = useRef<HTMLDivElement>(null);

  // Display clock (the call itself never depends on timers).
  useEffect(() => {
    if (phase === "ended" || phase === "failed") return;
    const timer = setInterval(() => setNow(performance.now()), 500);
    return () => clearInterval(timer);
  }, [phase]);
  // Timers slow down in a background tab; the microphone keeps this one going.
  useEffect(() => {
    if (!engine) return;
    return engine.subscribeClock(() => setNow(performance.now()));
  }, [engine]);

  // Orb: write the audio level straight into a CSS variable every frame.
  useEffect(() => {
    if (!engine) return;
    let frame = 0;
    let smooth = 0;
    const tick = () => {
      const { mic, bot } = engine.levels();
      const state = engine.getSnapshot().botState;
      const target = state === "bot_speaking" ? bot : mic;
      smooth += (target - smooth) * 0.35;
      stage.current?.style.setProperty("--level", smooth.toFixed(3));
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [engine]);

  // A quick ripple whenever the Bot is cut off.
  const interruptions = snapshot?.interruptions ?? 0;
  useEffect(() => {
    if (!interruptions) return;
    setFlash(true);
    const timer = setTimeout(() => setFlash(false), 650);
    return () => clearTimeout(timer);
  }, [interruptions]);

  // Ended normally: show the summary briefly, then close.
  useEffect(() => {
    if (phase !== "ended") return;
    const timer = setTimeout(onClose, ENDED_CLOSE_MS);
    return () => clearTimeout(timer);
  }, [phase, onClose]);

  useEffect(() => {
    hangupButton.current?.focus();
  }, [view.kind]);

  const captionList = snapshot?.captions;
  const captions = captionList ?? [];
  useLayoutEffect(() => {
    const scroller = captionsScroll.current;
    if (scroller) scroller.scrollTop = scroller.scrollHeight;
  }, [captionList, captionsOpen]);

  // Media Session: the OS shows the call (title, Bot, voice portrait, hang up).
  const voiceAvatar = voice?.avatar;
  useEffect(() => {
    if (!engine || !("mediaSession" in navigator)) return;
    const session = navigator.mediaSession;
    try {
      const artwork = voiceAvatarUrl(voiceAvatar);
      session.metadata = new MediaMetadata({
        title: t("voiceCall.title"),
        artist: botName,
        artwork: artwork
          ? [
              {
                src: new URL(artwork, window.location.href).href,
                sizes: "512x512",
                type: "image/webp",
              },
            ]
          : [],
      });
      session.playbackState = "playing";
    } catch {
      /* Media Session is best effort. */
    }
    const actions: [string, () => void][] = [
      ["hangup", () => engine.hangup()],
      ["pause", () => engine.hangup()],
      ["togglemicrophone", () => engine.setMuted(!engine.getSnapshot().muted)],
    ];
    for (const [action, handler] of actions) {
      try {
        session.setActionHandler(action as MediaSessionAction, handler);
      } catch {
        /* Not every browser knows every action. */
      }
    }
    return () => {
      for (const [action] of actions) {
        try {
          session.setActionHandler(action as MediaSessionAction, null);
        } catch {
          /* ignore */
        }
      }
      try {
        session.metadata = null;
        session.playbackState = "none";
      } catch {
        /* ignore */
      }
    };
  }, [engine, botName, voiceAvatar, t]);

  const elapsed = engine && snapshot ? engine.elapsed(now) : 0;
  const quality: NetworkQuality | null =
    phase === "live" && snapshot
      ? networkQuality(snapshot.rtt, now - snapshot.lastPongAt)
      : null;
  const muted = snapshot?.muted ?? false;
  const botState = snapshot?.botState ?? "listening";
  const finished = phase === "ended" || phase === "failed";
  const ending = !!snapshot?.ending && !finished;

  const statusLine =
    view.kind === "preparing"
      ? t("voiceCall.status.preparing")
      : view.kind === "mic"
      ? t(`voiceCall.mic.title.${view.problem}`)
      : ending
      ? t("voiceCall.status.ending")
      : phase === "live"
      ? t(`voiceCall.state.${botState}`)
      : t(`voiceCall.status.${phase ?? "connecting"}`);

  const notice = snapshot?.notice;
  // A code this build has no words for shows nothing, not an empty pill.
  const noticeText = notice
    ? t(`voiceCall.notice.${notice.code}`, {
        minutes: notice.minutesLeft ?? "",
        seconds: notice.secondsLeft ?? "",
        defaultValue: "",
      })
    : "";
  const noticeVisible =
    !!noticeText && !!notice && now - notice.at < 6000 && phase === "live";

  const toggleMute = () => engine?.setMuted(!muted);

  const onKeyDown = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    if (event.key === "Tab") {
      // Keep focus inside the call.
      const focusable = root.current?.querySelectorAll<HTMLElement>(
        "button:not([disabled]), a[href]",
      );
      if (!focusable?.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    } else if (
      (event.key === "m" || event.key === "M") &&
      !event.metaKey &&
      !event.ctrlKey &&
      phase === "live"
    ) {
      event.preventDefault();
      toggleMute();
    } else if (event.key === "Escape" && (finished || view.kind === "mic")) {
      onClose();
    }
  };

  // Away from the call: the tab title, a Picture-in-Picture window (browsers),
  // or the shell's always-on-top window (desktop) keep it in view.
  const [floatOn] = useState(floatingWindowEnabled);
  const clock = formatCallDuration(elapsed);
  const active = !!engine && !finished;
  const docTitle = active
    ? t("voiceCall.pip.docTitle", { time: clock, name: voice?.name ?? botName })
    : null;
  const savedTitle = useRef<string | null>(null);
  useEffect(() => {
    if (docTitle) {
      savedTitle.current ??= document.title;
      document.title = docTitle;
    } else if (savedTitle.current != null) {
      document.title = savedTitle.current;
      savedTitle.current = null;
    }
  }, [docTitle]);
  useEffect(
    () => () => {
      if (savedTitle.current != null) document.title = savedTitle.current;
    },
    [],
  );

  const pip = usePictureInPicture(docTitle ?? t("voiceCall.title"));
  const desktopFloat = !!getDesktopBridge()?.callFloat;
  const canPip = active && pipSupported() && !desktopFloat;
  const openPip = pip.open;
  useEffect(() => {
    // The shell has its own floating window; a second one would be noise.
    if (!engine || !floatOn || desktopFloat || !pipSupported()) return;
    const onVisibility = () => {
      // Allowed only where the browser grants it (otherwise a no-op).
      if (document.visibilityState === "hidden") void openPip();
    };
    document.addEventListener("visibilitychange", onVisibility);
    // Chrome opens it on its own when a page using the microphone is left.
    const action = "enterpictureinpicture" as MediaSessionAction;
    let registered = false;
    try {
      navigator.mediaSession?.setActionHandler(action, () => void openPip());
      registered = true;
    } catch {
      /* Not supported: the 小窗 button stays. */
    }
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      if (registered) {
        try {
          navigator.mediaSession.setActionHandler(action, null);
        } catch {
          /* ignore */
        }
      }
    };
  }, [engine, floatOn, desktopFloat, openPip]);
  const closePip = pip.close;
  // Where the browser has no Picture-in-Picture (or refuses it), the small
  // window lives in the page instead.
  const [docked, setDocked] = useState(false);
  useEffect(() => {
    if (!finished) return;
    closePip();
    setDocked(false);
  }, [finished, closePip]);
  const minimize = () => {
    if (!canPip) {
      setDocked(true);
      return;
    }
    void openPip().then((opened) => {
      if (!opened) setDocked(true);
    });
  };
  const restore = () => {
    window.focus();
    closePip();
    setDocked(false);
  };
  // The small window stands in for the panel; back from it, focus returns here.
  const minimized = !!pip.win || docked;
  useEffect(() => {
    if (!minimized) hangupButton.current?.focus();
  }, [minimized]);

  // Wall-clock start of the call, fixed per live stretch (for the shell's own clock).
  const elapsedBase = snapshot?.elapsedBase ?? 0;
  const liveSince = snapshot?.liveSince ?? null;
  const startedAt = useMemo(
    () =>
      liveSince == null
        ? null
        : Date.now() - elapsedBase * 1000 - (performance.now() - liveSince),
    [elapsedBase, liveSince],
  );
  const miniState = phase === "live" ? botState : phase ?? "connecting";
  const miniStatus = ending
    ? t("voiceCall.status.ending")
    : phase === "live"
    ? t(`voiceCall.pip.state.${botState}`)
    : t(`voiceCall.status.${phase ?? "connecting"}`);
  useDesktopCallFloat(
    active && floatOn
      ? {
          voice,
          name: botName,
          state: miniState,
          status: muted && !ending ? t("voiceCall.muted") : miniStatus,
          muted,
          canMute: phase === "live" && !ending,
          startedAt: phase === "live" ? startedAt : null,
        }
      : null,
    engine,
  );

  const lastFinal = [...captions].reverse().find((c) => c.final);
  const errorCode = snapshot?.error?.code;
  const errorAction = callErrorAction(errorCode);

  const mini = (
    <CallMini
      voice={voice}
      botName={botName}
      state={miniState}
      statusText={miniStatus}
      clock={clock}
      muted={muted}
      canMute={phase === "live" && !ending}
      ending={ending}
      onMute={toggleMute}
      onHangup={() => engine?.hangup()}
      onRestore={restore}
    />
  );

  const content = (
    <div
      className={styles.backdrop}
      // A click beside the panel must not take focus out of the call.
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) event.preventDefault();
      }}
    >
      <div
        ref={root}
        className={styles.panel}
        role="dialog"
        aria-modal="true"
        aria-label={t("voiceCall.dialogLabel", { name: botName })}
        data-phase={phase ?? view.kind}
        onKeyDown={onKeyDown}
      >
        <header className={styles.top}>
          <span className={styles.network} data-quality={quality ?? undefined}>
            {quality && (
              <>
                <span className={styles.bars} aria-hidden="true">
                  <i />
                  <i />
                  <i />
                </span>
                <span
                  className={
                    quality === "poor" ? styles.networkLabel : styles.srOnly
                  }
                >
                  {t(`voiceCall.network.${quality}`)}
                </span>
              </>
            )}
          </span>
          <div className={styles.heading}>
            <h2>{botName}</h2>
            <p className={styles.meta}>
              {phase === "live" || phase === "reconnecting" || finished ? (
                <span className={styles.timer}>{clock}</span>
              ) : (
                <span>{t("voiceCall.title")}</span>
              )}
            </p>
          </div>
          <span className={styles.topEnd}>
            {active && (
              <button
                type="button"
                className={styles.iconButton}
                onClick={minimize}
                aria-label={t("voiceCall.pip.open")}
                title={t("voiceCall.pip.open")}
                data-testid="voice-call-pip"
              >
                <PictureInPicture2 size={18} />
              </button>
            )}
            {(finished || view.kind === "mic") && (
              <button
                type="button"
                className={styles.iconButton}
                onClick={onClose}
                aria-label={t("voiceCall.actions.close")}
                title={t("voiceCall.actions.close")}
              >
                <X size={18} />
              </button>
            )}
          </span>
        </header>

        {noticeVisible && (
          <div className={styles.notice} role="status">
            {noticeText}
          </div>
        )}

        <div
          ref={stage}
          className={styles.stage}
          data-state={phase === "live" ? botState : phase ?? view.kind}
          data-flash={flash || undefined}
          data-muted={muted || undefined}
        >
          <span className={styles.ring} data-ring="3" aria-hidden="true" />
          <span className={styles.ring} data-ring="2" aria-hidden="true" />
          <span className={styles.ring} data-ring="1" aria-hidden="true" />
          <span className={styles.arc} aria-hidden="true" />
          <button
            type="button"
            className={styles.portrait}
            onClick={() => engine?.interrupt()}
            disabled={phase !== "live"}
            aria-label={
              voice
                ? t("voiceCall.interrupt", { name: botName }) +
                  " · " +
                  t("voiceCall.voiceAvatar", { name: voice.name })
                : t("voiceCall.interrupt", { name: botName })
            }
            title={
              botState === "bot_speaking"
                ? t("voiceCall.interrupt", { name: botName })
                : undefined
            }
          >
            <VoiceAvatar
              voice={voice}
              size={168}
              className={styles.bigAvatar}
            />
            <span className={styles.badge}>{botAvatar}</span>
          </button>
          {flash && (
            <span className={styles.flashLabel} aria-hidden="true">
              {t("voiceCall.interrupted")}
            </span>
          )}
        </div>

        <p className={styles.status} data-phase={phase ?? view.kind}>
          {muted && phase === "live" && !ending ? (
            <>
              <MicOff size={14} aria-hidden="true" /> {t("voiceCall.muted")}
            </>
          ) : (
            statusLine
          )}
        </p>

        {view.kind === "preparing" && (
          <p className={styles.hint}>{t("voiceCall.mic.preparingHint")}</p>
        )}

        {view.kind === "mic" && (
          <div className={styles.problem} role="alert">
            <p>{t(`voiceCall.mic.body.${view.problem}`)}</p>
            <div className={styles.problemActions}>
              {view.problem !== "insecure" &&
                view.problem !== "unsupported" && (
                  <button
                    type="button"
                    className={styles.pill}
                    onClick={onRetry}
                  >
                    <RotateCcw size={15} /> {t("voiceCall.mic.retry")}
                  </button>
                )}
              <button type="button" className={styles.pill} onClick={onClose}>
                {t("voiceCall.actions.close")}
              </button>
            </div>
          </div>
        )}

        {phase === "failed" && snapshot?.error && (
          <div className={styles.problem} role="alert">
            <p>{snapshot.error.message || t(callErrorKey(errorCode))}</p>
            <div className={styles.problemActions}>
              {errorAction === "topup" && onTopUp && (
                <button
                  type="button"
                  className={styles.pill}
                  data-primary
                  disabled={topUpLoading}
                  onClick={onTopUp}
                >
                  <Coins size={15} /> {t("voiceCall.actions.topUp")}
                </button>
              )}
              {errorAction === "settings" && (
                <button
                  type="button"
                  className={styles.pill}
                  data-primary
                  onClick={onOpenSettings}
                >
                  <Settings2 size={15} /> {t("voiceCall.actions.settings")}
                </button>
              )}
              {errorAction === "retry" && (
                <button
                  type="button"
                  className={styles.pill}
                  data-primary
                  onClick={onRetry}
                >
                  <Phone size={15} /> {t("voiceCall.actions.retry")}
                </button>
              )}
              <button type="button" className={styles.pill} onClick={onClose}>
                {t("voiceCall.actions.close")}
              </button>
            </div>
          </div>
        )}

        {phase === "ended" &&
          snapshot?.ended &&
          snapshot.ended.reason !== "hangup" && (
            <p className={styles.hint} role="status">
              {t(`voiceCall.ended.reason.${snapshot.ended.reason}`, {
                defaultValue: "",
              })}
            </p>
          )}

        {view.kind === "engine" && !finished && (
          <section
            className={styles.captions}
            data-open={captionsOpen}
            aria-label={t("voiceCall.captions")}
          >
            <div ref={captionsScroll} className={styles.captionScroll}>
              {captions.length === 0 ? (
                <p className={styles.captionEmpty}>
                  {t("voiceCall.captionsEmpty")}
                </p>
              ) : (
                (captionsOpen ? captions : captions.slice(-2)).map((c) => (
                  <p
                    key={c.role + c.id}
                    className={styles.caption}
                    data-role={c.role}
                    data-final={c.final}
                  >
                    <b>{c.role === "user" ? t("voiceCall.you") : botName}</b>
                    <span>{c.text}</span>
                  </p>
                ))
              )}
            </div>
          </section>
        )}

        {view.kind === "engine" && !finished && snapshot?.task && (
          <CallTaskChip
            key={snapshot.task.id}
            task={snapshot.task}
            answered={snapshot.taskAnswered}
            onCancel={() => engine?.cancelTask()}
            onConfirm={(approve) => engine?.confirmTask(approve)}
          />
        )}

        <div className={styles.srOnly} role="status" aria-live="polite">
          {statusLine}
        </div>
        <div className={styles.srOnly} aria-live="polite">
          {lastFinal
            ? `${lastFinal.role === "user" ? t("voiceCall.you") : botName}: ${
                lastFinal.text
              }`
            : ""}
        </div>

        <footer className={styles.controls}>
          {view.kind === "engine" && !finished ? (
            <>
              <button
                type="button"
                className={styles.control}
                aria-pressed={muted}
                aria-label={muted ? t("voiceCall.unmute") : t("voiceCall.mute")}
                title={`${
                  muted ? t("voiceCall.unmute") : t("voiceCall.mute")
                } (M)`}
                onClick={toggleMute}
                disabled={phase !== "live" || ending}
                data-active={muted || undefined}
              >
                {muted ? <MicOff size={22} /> : <Mic size={22} />}
                <span>
                  {muted ? t("voiceCall.unmute") : t("voiceCall.mute")}
                </span>
              </button>
              <button
                ref={hangupButton}
                type="button"
                className={styles.hangup}
                aria-label={t("voiceCall.hangup")}
                title={t("voiceCall.hangup")}
                onClick={() => engine?.hangup()}
                disabled={ending}
              >
                <PhoneOff size={26} />
              </button>
              <button
                type="button"
                className={styles.control}
                aria-expanded={captionsOpen}
                aria-label={
                  captionsOpen
                    ? t("voiceCall.captionsCollapse")
                    : t("voiceCall.captionsExpand")
                }
                onClick={() => setCaptionsOpen((open) => !open)}
                data-active={captionsOpen || undefined}
              >
                {captionsOpen ? (
                  <ChevronDown size={22} />
                ) : (
                  <ChevronUp size={22} />
                )}
                <span>{t("voiceCall.captions")}</span>
              </button>
            </>
          ) : view.kind === "preparing" ? (
            <button
              ref={hangupButton}
              type="button"
              className={styles.hangup}
              aria-label={t("voiceCall.hangup")}
              title={t("voiceCall.hangup")}
              onClick={onClose}
            >
              <PhoneOff size={26} />
            </button>
          ) : null}
        </footer>
      </div>
    </div>
  );
  return (
    <>
      {!minimized && createPortal(content, document.body)}
      {pip.win
        ? createPortal(mini, pip.win.document.body)
        : docked && createPortal(<CallDock>{mini}</CallDock>, document.body)}
    </>
  );
}

/** The one Bot task the call handed over: progress, approval, then the outcome. */
function CallTaskChip({
  task,
  answered,
  onCancel,
  onConfirm,
}: {
  task: CallTask;
  /** A button was pressed; wait for the server's next frame. */
  answered: boolean;
  onCancel: () => void;
  onConfirm: (approve: boolean) => void;
}) {
  const { t } = useTranslation();
  const { status, title, step, summary } = task;
  const icon =
    status === "running" ? (
      <Loader2 size={18} className={styles.spin} />
    ) : status === "confirm" ? (
      <CircleHelp size={18} />
    ) : status === "done" ? (
      <CircleCheck size={18} />
    ) : status === "failed" ? (
      <TriangleAlert size={18} />
    ) : (
      <CircleStop size={18} />
    );
  const line =
    status === "running"
      ? step || t("voiceCall.task.working")
      : status === "confirm"
      ? summary
        ? t("voiceCall.task.needsOk", { summary })
        : t("voiceCall.task.needsOkShort")
      : status === "done"
      ? summary || t("voiceCall.task.done")
      : status === "failed"
      ? summary
        ? t("voiceCall.task.failedWithSummary", { summary })
        : t("voiceCall.task.failed")
      : t("voiceCall.task.cancelled");
  return (
    <section
      className={styles.task}
      data-status={status}
      role="status"
      aria-label={t("voiceCall.task.label")}
      data-testid="voice-call-task"
    >
      <span className={styles.taskIcon} aria-hidden="true">
        {icon}
      </span>
      <div className={styles.taskBody}>
        <p className={styles.taskTitle} title={title}>
          {title}
        </p>
        <p className={styles.taskLine}>{line}</p>
      </div>
      {status === "running" && (
        <button
          type="button"
          className={styles.taskButton}
          disabled={answered}
          onClick={onCancel}
        >
          {t("voiceCall.task.stop")}
        </button>
      )}
      {status === "confirm" && (
        <span className={styles.taskActions}>
          <button
            type="button"
            className={styles.taskButton}
            disabled={answered}
            onClick={() => onConfirm(false)}
          >
            {t("voiceCall.task.refuse")}
          </button>
          <button
            type="button"
            className={styles.taskButton}
            data-primary
            disabled={answered}
            onClick={() => onConfirm(true)}
          >
            {t("voiceCall.task.approve")}
          </button>
        </span>
      )}
    </section>
  );
}

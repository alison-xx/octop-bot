import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { Button, Modal } from "antd";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import {
  voiceCallApi,
  type BotVoiceCallSettings,
} from "../../api/modules/voiceCall";
import { message } from "@/utils/antdMessage";
import { apiErrorMessage } from "../../utils/apiError";
import { BOT_HOME, botSettingsPath } from "../../utils/botClientRoute";
import { canAffordCall } from "../../utils/voiceCall/audio";
import {
  callErrorKey,
  micErrorKind,
  micPrecheck,
} from "../../utils/voiceCall/errors";
import { VoiceCallEngine } from "../../components/VoiceCall/callEngine";
import VoiceCallOverlay, {
  type VoiceCallView,
} from "../../components/VoiceCall/VoiceCallOverlay";
import { useVoiceCallVoices } from "../../components/VoiceCall/useVoiceCallVoices";
import { emitSessionEvent, invalidateHistory } from "../Chat/hooks/chatStore";
import { formatCredits } from "./useLynxceCredits";
import { useRecharge } from "./CreditsWidgets";

/** Fallback when the server could not say where to get a key. */
const BAILIAN_CONSOLE = "https://bailian.console.aliyun.com/";

type Dialog =
  | { kind: "key"; helpUrl: string }
  | { kind: "credits"; rate: number; left: number }
  | { kind: "unavailable"; code: string };

export interface VoiceCallEntry {
  available: boolean;
  active: boolean;
  onClick: () => void;
}

/**
 * The composer's call button and everything behind it: pre-dial checks
 * (microphone support, availability, credits), the live call, and refreshing
 * the chat once the call's transcript is saved.
 */
export function useVoiceCall({
  agentId,
  botName,
  botAvatar,
  threadId,
  enabled,
}: {
  agentId: string;
  botName: string;
  botAvatar: ReactNode;
  threadId?: string;
  enabled: boolean;
}): { entry: VoiceCallEntry | undefined; element: ReactNode } {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const [settings, setSettings] = useState<BotVoiceCallSettings | null>(null);
  const [view, setView] = useState<VoiceCallView | null>(null);
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const voices = useVoiceCallVoices();
  const { recharge, opening } = useRecharge();
  const attempt = useRef(0);
  const engine = view?.kind === "engine" ? view.engine : null;

  useEffect(() => {
    setSettings(null);
    if (!enabled) return;
    let live = true;
    voiceCallApi.botSettings(agentId).then(
      (value) => live && setSettings(value),
      () => live && setSettings(null),
    );
    return () => {
      live = false;
    };
  }, [agentId, enabled]);

  // Leaving the chat ends the call.
  const current = useRef(engine);
  current.current = engine;
  useEffect(() => () => current.current?.dispose(), []);

  const begin = useCallback(
    async (ctx: AudioContext, ticket: number) => {
      setView({ kind: "preparing" });
      let stream: MediaStream;
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          audio: {
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true,
            channelCount: 1,
          },
        });
      } catch (error) {
        void ctx.close().catch(() => {});
        if (ticket === attempt.current)
          setView({ kind: "mic", problem: micErrorKind(error) });
        return;
      }
      if (ticket !== attempt.current) {
        for (const track of stream.getTracks()) track.stop();
        void ctx.close().catch(() => {});
        return;
      }
      const call = new VoiceCallEngine({ agentId, threadId, ctx, stream });
      setView({ kind: "engine", engine: call });
      try {
        await call.start();
      } catch {
        call.dispose();
        if (ticket === attempt.current)
          setView({ kind: "mic", problem: "unsupported" });
      }
    },
    [agentId, threadId],
  );

  const dial = useCallback(
    (again = false) => {
      if (view && view.kind !== "mic" && !again) return;
      const ticket = ++attempt.current;
      // Without the catalog the call has no voice portrait, only a letter.
      if (!voices.data) voices.reload();
      const problem = micPrecheck({
        isSecureContext: window.isSecureContext,
        hasMediaDevices: !!navigator.mediaDevices?.getUserMedia,
        hasAudioWorklet:
          typeof AudioWorkletNode !== "undefined" &&
          typeof AudioContext !== "undefined",
      });
      if (problem) {
        setView({ kind: "mic", problem });
        return;
      }
      // Created inside the click, so the browser lets it play sound.
      const ctx = new AudioContext({ latencyHint: "interactive" });
      void ctx.resume().catch(() => {});
      void (async () => {
        let fresh = settings;
        try {
          fresh = await voiceCallApi.botSettings(agentId);
          setSettings(fresh);
        } catch (error) {
          if (!fresh) {
            void ctx.close().catch(() => {});
            message.error(apiErrorMessage(error, t(callErrorKey(null)), t));
            return;
          }
        }
        if (ticket !== attempt.current) {
          void ctx.close().catch(() => {});
          return;
        }
        if (!fresh.available) {
          void ctx.close().catch(() => {});
          setView(null);
          const code = fresh.unavailable_code ?? "VOICE_CALL_UNAVAILABLE";
          if (code === "VOICE_CALL_KEY_REQUIRED") {
            const helpUrl = await voiceCallApi
              .preferences()
              .then((p) => p.key_help_url || BAILIAN_CONSOLE)
              .catch(() => BAILIAN_CONSOLE);
            setDialog({ kind: "key", helpUrl });
          } else setDialog({ kind: "unavailable", code });
          return;
        }
        if (
          fresh.mode === "lynxce" &&
          !canAffordCall(fresh.credits_left, fresh.credits_per_minute)
        ) {
          void ctx.close().catch(() => {});
          setView(null);
          setDialog({
            kind: "credits",
            rate: fresh.credits_per_minute ?? 0,
            left: fresh.credits_left ?? 0,
          });
          return;
        }
        await begin(ctx, ticket);
      })();
    },
    [view, settings, agentId, begin, t, voices],
  );

  const close = useCallback(() => {
    attempt.current++;
    const snapshot = engine?.getSnapshot();
    engine?.dispose();
    setView(null);
    if (!snapshot?.callId) return;
    // The transcript is in the thread now: refresh it, or open it.
    const thread = snapshot.threadId;
    if (!thread) return;
    invalidateHistory(thread);
    emitSessionEvent({ kind: "sessionsChanged", sessionId: thread, agentId });
    if (thread !== threadId)
      navigate(
        `${BOT_HOME}/bots/${encodeURIComponent(agentId)}/${encodeURIComponent(
          thread,
        )}`,
      );
  }, [engine, agentId, threadId, navigate]);

  const openSettings = useCallback(() => {
    close();
    setDialog(null);
    navigate(botSettingsPath("voice"));
  }, [close, navigate]);

  const retry = useCallback(() => {
    engine?.dispose();
    setView(null);
    // Still inside the click: dial() creates the AudioContext synchronously.
    dial(true);
  }, [engine, dial]);

  const initialVoice = voices.find(settings?.voice);

  const element = (
    <>
      {view && (
        <VoiceCallOverlay
          view={view}
          botName={botName}
          botAvatar={botAvatar}
          initialVoice={initialVoice}
          findVoice={voices.find}
          onClose={close}
          onRetry={retry}
          onOpenSettings={openSettings}
          onTopUp={() => void recharge()}
          topUpLoading={opening}
        />
      )}
      <Modal
        open={dialog?.kind === "key"}
        title={t("voiceCall.keyRequired.title")}
        onCancel={() => setDialog(null)}
        footer={[
          <Button
            autoInsertSpace={false}
            key="close"
            onClick={() => setDialog(null)}
          >
            {t("voiceCall.actions.close")}
          </Button>,
          <Button
            autoInsertSpace={false}
            key="settings"
            type="primary"
            onClick={openSettings}
          >
            {t("voiceCall.keyRequired.settings")}
          </Button>,
        ]}
      >
        <p>{t("voiceCall.keyRequired.body")}</p>
        {dialog?.kind === "key" && (
          <a href={dialog.helpUrl} target="_blank" rel="noopener noreferrer">
            {t("voiceCall.keyRequired.help")}
          </a>
        )}
      </Modal>
      <Modal
        open={dialog?.kind === "credits"}
        title={t("voiceCall.credits.title")}
        onCancel={() => setDialog(null)}
        footer={[
          <Button
            autoInsertSpace={false}
            key="close"
            onClick={() => setDialog(null)}
          >
            {t("voiceCall.actions.close")}
          </Button>,
          <Button
            autoInsertSpace={false}
            key="recharge"
            type="primary"
            loading={opening}
            onClick={() => void recharge()}
          >
            {t("voiceCall.credits.recharge")}
          </Button>,
        ]}
      >
        {dialog?.kind === "credits" && (
          <p>
            {t("voiceCall.credits.body", {
              rate: dialog.rate,
              left: formatCredits(dialog.left, i18n.language),
            })}
          </p>
        )}
      </Modal>
      <Modal
        open={dialog?.kind === "unavailable"}
        title={t("voiceCall.unavailableTitle")}
        onCancel={() => setDialog(null)}
        footer={[
          <Button
            autoInsertSpace={false}
            key="close"
            type="primary"
            onClick={() => setDialog(null)}
          >
            {t("voiceCall.actions.close")}
          </Button>,
        ]}
      >
        {dialog?.kind === "unavailable" && (
          <p>{t(callErrorKey(dialog.code))}</p>
        )}
      </Modal>
    </>
  );

  return {
    entry:
      enabled && settings
        ? {
            available: settings.available,
            active: !!view,
            onClick: () => dial(),
          }
        : undefined,
    element,
  };
}

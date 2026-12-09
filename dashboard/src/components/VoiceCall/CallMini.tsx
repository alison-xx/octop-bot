import { Mic, MicOff, PhoneOff } from "lucide-react";
import { useTranslation } from "react-i18next";
import type { VoiceCallVoice } from "../../api/modules/voiceCall";
import { VoiceAvatar } from "./VoicePicker";
import styles from "./voiceCall.module.less";

export interface CallMiniProps {
  voice?: VoiceCallVoice;
  botName: string;
  /** ``listening`` / ``thinking`` / ``bot_speaking`` / ``user_speaking`` or the call phase. */
  state: string;
  statusText: string;
  clock: string;
  muted: boolean;
  canMute: boolean;
  /** Hang-up sent: the button waits for the call to close. */
  ending?: boolean;
  /** The Bot is running a task during the call (shown as 执行中). */
  working?: boolean;
  onMute: () => void;
  onHangup: () => void;
  onRestore: () => void;
}

/** The small floating call window (Document Picture-in-Picture). */
export default function CallMini(props: CallMiniProps) {
  const { t } = useTranslation();
  const { voice, botName, state, muted } = props;
  return (
    <div
      className={styles.mini}
      role="region"
      aria-label={t("voiceCall.dialogLabel", { name: botName })}
    >
      {props.working && (
        <span className={styles.miniWorking}>{t("voiceCall.pip.working")}</span>
      )}
      <div className={`${styles.stage} ${styles.miniStage}`} data-state={state}>
        <span className={styles.ring} data-ring="3" aria-hidden="true" />
        <span className={styles.ring} data-ring="2" aria-hidden="true" />
        <span className={styles.ring} data-ring="1" aria-hidden="true" />
        <span className={styles.arc} aria-hidden="true" />
        <button
          type="button"
          className={styles.portrait}
          onClick={props.onRestore}
          aria-label={t("voiceCall.pip.restore")}
          title={t("voiceCall.pip.restore")}
        >
          <VoiceAvatar voice={voice} size={88} className={styles.bigAvatar} />
        </button>
      </div>
      <p className={styles.miniName}>{botName}</p>
      <p className={styles.miniMeta} aria-live="polite">
        <span className={styles.timer}>{props.clock}</span>
        <span>
          {muted && !props.ending ? t("voiceCall.muted") : props.statusText}
        </span>
      </p>
      <div className={styles.miniControls}>
        <button
          type="button"
          className={styles.miniButton}
          aria-pressed={muted}
          aria-label={muted ? t("voiceCall.unmute") : t("voiceCall.mute")}
          title={muted ? t("voiceCall.unmute") : t("voiceCall.mute")}
          data-active={muted || undefined}
          disabled={!props.canMute}
          onClick={props.onMute}
        >
          {muted ? <MicOff size={18} /> : <Mic size={18} />}
        </button>
        <button
          type="button"
          className={styles.miniHangup}
          aria-label={t("voiceCall.hangup")}
          title={t("voiceCall.hangup")}
          disabled={props.ending}
          onClick={props.onHangup}
        >
          <PhoneOff size={20} />
        </button>
      </div>
    </div>
  );
}

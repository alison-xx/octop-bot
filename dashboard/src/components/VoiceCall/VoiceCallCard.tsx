import { useLayoutEffect, useRef, useState } from "react";
import { Phone } from "lucide-react";
import { useTranslation } from "react-i18next";
import { formatCallDuration } from "../../utils/voiceCall/audio";
import type { VoiceCallCardData } from "../../utils/voiceCall/card";
import { useVoiceCallVoices } from "./useVoiceCallVoices";
import { VoiceAvatar } from "./VoicePicker";
import styles from "./voiceCall.module.less";

/** One finished call in the chat: duration, voice, transcript (two lines until expanded). */
export default function VoiceCallCard({
  data,
  botName,
  showVoice = true,
}: {
  data: VoiceCallCardData;
  botName?: string;
  /** Classic mode shows the expert's own avatar beside the card instead. */
  showVoice?: boolean;
}) {
  const { t } = useTranslation();
  const { find } = useVoiceCallVoices();
  const voice = find(data.voice);
  const [expanded, setExpanded] = useState(false);
  const [overflows, setOverflows] = useState(false);
  const body = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const element = body.current;
    if (!element || expanded) return;
    setOverflows(element.scrollHeight > element.clientHeight + 1);
  }, [data.lines, expanded]);
  const speaker = botName || voice?.name || "Bot";
  const bodyId = `voice-call-${data.callId}`;
  return (
    <section
      className={styles.card}
      aria-label={t("voiceCall.card.title")}
      data-voice-call={data.callId}
    >
      <header className={styles.cardHead}>
        <span className={styles.cardIcon} aria-hidden="true">
          <Phone size={16} />
        </span>
        <span className={styles.cardTitle}>
          <strong>{t("voiceCall.card.title")}</strong>
          <span className={styles.cardMeta}>
            <span>{formatCallDuration(data.seconds)}</span>
          </span>
        </span>
        {showVoice && voice && (
          <span className={styles.cardVoice} title={voice.name}>
            <VoiceAvatar voice={voice} size={34} />
          </span>
        )}
      </header>
      {data.lines.length === 0 ? (
        <p className={styles.cardEmpty}>{t("voiceCall.card.noTranscript")}</p>
      ) : (
        <>
          <div
            ref={body}
            id={bodyId}
            className={styles.cardBody}
            data-expanded={expanded}
          >
            {data.lines.map((line, index) => (
              <p key={index}>
                <b>
                  {t("voiceCall.card.speaker", {
                    name: line.role === "user" ? t("voiceCall.you") : speaker,
                  })}
                </b>
                {line.text}
              </p>
            ))}
          </div>
          {(overflows || expanded) && (
            <button
              type="button"
              className={styles.cardToggle}
              aria-expanded={expanded}
              aria-controls={bodyId}
              onClick={() => setExpanded((value) => !value)}
            >
              {expanded
                ? t("voiceCall.card.collapse")
                : t("voiceCall.card.expand")}
            </button>
          )}
        </>
      )}
    </section>
  );
}

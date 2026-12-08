import { useState } from "react";
import { Check, Loader2, Play, Square } from "lucide-react";
import { useTranslation } from "react-i18next";
import { message } from "@/utils/antdMessage";
import {
  voiceAvatarUrl,
  type VoiceCallVoice,
} from "../../api/modules/voiceCall";
import { usePreviewPlayer } from "./useVoiceCallVoices";
import styles from "./voiceCall.module.less";

/** A voice's portrait, or its initial while the image is missing. */
export function VoiceAvatar({
  voice,
  size,
  className,
}: {
  voice?: VoiceCallVoice | null;
  size: number;
  className?: string;
}) {
  const src = voiceAvatarUrl(voice?.avatar);
  const [failed, setFailed] = useState("");
  return (
    <span
      className={[styles.voiceAvatar, className].filter(Boolean).join(" ")}
      style={{ width: size, height: size, fontSize: size * 0.4 }}
      aria-hidden="true"
    >
      {src && failed !== src ? (
        <img
          src={src}
          alt=""
          draggable={false}
          onError={() => setFailed(src)}
        />
      ) : (
        (voice?.name ?? "?").slice(0, 1)
      )}
    </span>
  );
}

/**
 * Voices with portrait, name and style; each can be sampled. ``lead`` adds an
 * option before the voices (the per-Bot "account default").
 */
export default function VoicePicker({
  voices,
  value,
  onChange,
  disabled,
  lead,
  label,
}: {
  voices: VoiceCallVoice[];
  /** Selected voice id; ``null`` selects the lead option. */
  value: string | null;
  onChange: (voice: string | null) => void;
  disabled?: boolean;
  lead?: { label: string; hint?: string };
  label: string;
}) {
  const { t } = useTranslation();
  const preview = usePreviewPlayer(() =>
    message.error(t("voiceCall.playFailed")),
  );
  return (
    <div className={styles.picker} role="radiogroup" aria-label={label}>
      {lead && (
        <div className={styles.pickerItem} data-selected={value === null}>
          <button
            type="button"
            role="radio"
            aria-checked={value === null}
            className={styles.pickerMain}
            disabled={disabled}
            onClick={() => onChange(null)}
          >
            <span className={styles.pickerLeadIcon} aria-hidden="true">
              <Check size={18} />
            </span>
            <span className={styles.pickerText}>
              <strong>{lead.label}</strong>
              {lead.hint && <small>{lead.hint}</small>}
            </span>
          </button>
        </div>
      )}
      {voices.map((voice) => {
        const selected = value === voice.id;
        const playing = preview.playing === voice.id;
        const loading = preview.loading === voice.id;
        return (
          <div
            key={voice.id}
            className={styles.pickerItem}
            data-selected={selected}
          >
            <button
              type="button"
              role="radio"
              aria-checked={selected}
              className={styles.pickerMain}
              disabled={disabled}
              onClick={() => onChange(voice.id)}
            >
              <VoiceAvatar voice={voice} size={48} />
              <span className={styles.pickerText}>
                <strong>
                  {voice.name}
                  {selected && (
                    <Check
                      size={14}
                      className={styles.pickerCheck}
                      aria-label={t("voiceCall.settings.selected")}
                    />
                  )}
                </strong>
                <small>{voice.style}</small>
              </span>
            </button>
            <button
              type="button"
              className={styles.pickerPlay}
              aria-label={
                playing
                  ? t("voiceCall.settings.stop")
                  : t("voiceCall.settings.preview", { name: voice.name })
              }
              title={
                playing
                  ? t("voiceCall.settings.stop")
                  : t("voiceCall.settings.preview", { name: voice.name })
              }
              aria-pressed={playing}
              onClick={() =>
                playing ? preview.stop() : void preview.play(voice.id)
              }
            >
              {loading ? (
                <Loader2 size={15} className={styles.spin} />
              ) : playing ? (
                <Square size={13} />
              ) : (
                <Play size={14} />
              )}
            </button>
          </div>
        );
      })}
    </div>
  );
}

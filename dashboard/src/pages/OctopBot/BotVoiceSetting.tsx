import { useEffect, useState } from "react";
import { Modal } from "antd";
import { ChevronRight, Phone } from "lucide-react";
import { useTranslation } from "react-i18next";
import {
  voiceCallApi,
  type BotVoiceCallSettings,
} from "../../api/modules/voiceCall";
import { message } from "@/utils/antdMessage";
import { apiErrorMessage } from "../../utils/apiError";
import VoicePicker, {
  VoiceAvatar,
} from "../../components/VoiceCall/VoicePicker";
import { useVoiceCallVoices } from "../../components/VoiceCall/useVoiceCallVoices";
import styles from "./BotDetailsPanel.module.less";

/** Bot profile → 通话声音: this Bot's call voice, or the account default. */
export default function BotVoiceSetting({
  agentId,
  botName,
}: {
  agentId: string;
  botName: string;
}) {
  const { t } = useTranslation();
  const voices = useVoiceCallVoices();
  const [settings, setSettings] = useState<BotVoiceCallSettings | null>(null);
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    let live = true;
    voiceCallApi.botSettings(agentId).then(
      (value) => live && setSettings(value),
      () => live && setSettings(null),
    );
    return () => {
      live = false;
    };
  }, [agentId]);
  // Servers without calls answer with an error: no row then.
  if (!settings || !voices.data) return null;
  const voice = voices.find(settings.voice);
  const change = async (next: string | null) => {
    setSaving(true);
    try {
      setSettings(await voiceCallApi.setBotVoice(agentId, next));
      setOpen(false);
    } catch (e) {
      message.error(apiErrorMessage(e, t("voiceCall.settings.saveFailed"), t));
    } finally {
      setSaving(false);
    }
  };
  return (
    <section className={styles.block}>
      <h4>
        <Phone size={14} />
        {t("voiceCall.botVoice.title")}
      </h4>
      <button
        type="button"
        className={styles.row}
        onClick={() => setOpen(true)}
      >
        <VoiceAvatar voice={voice} size={26} />
        <span>
          {voice?.name ?? settings.voice}
          {settings.voice_is_default &&
            " · " + t("voiceCall.botVoice.followDefault")}
        </span>
        <ChevronRight size={14} style={{ marginInlineStart: "auto" }} />
      </button>
      <Modal
        open={open}
        title={t("voiceCall.botVoice.dialogTitle", { name: botName })}
        onCancel={() => setOpen(false)}
        footer={null}
        width={560}
      >
        <VoicePicker
          label={t("voiceCall.botVoice.title")}
          voices={voices.data.voices}
          value={settings.voice_is_default ? null : settings.voice}
          disabled={saving}
          lead={{ label: t("voiceCall.botVoice.useDefault") }}
          onChange={(next) => void change(next)}
        />
      </Modal>
    </section>
  );
}

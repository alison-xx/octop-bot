import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Input, Popconfirm, Spin, Switch } from "antd";
import { CheckCircle2, ExternalLink, KeyRound, XCircle } from "lucide-react";
import { useTranslation } from "react-i18next";
import {
  voiceCallApi,
  type OwnKeyTestResult,
  type VoiceCallPreferences,
} from "../../../api/modules/voiceCall";
import { message } from "@/utils/antdMessage";
import { apiErrorMessage } from "../../../utils/apiError";
import { callErrorKey } from "../../../utils/voiceCall/errors";
import {
  floatingWindowEnabled,
  setFloatingWindowEnabled,
} from "../../../utils/voiceCall/floatPref";
import VoicePicker from "../../../components/VoiceCall/VoicePicker";
import { useVoiceCallVoices } from "../../../components/VoiceCall/useVoiceCallVoices";
import settings from "../BotClientSettings.module.less";
import center from "./SettingsCenter.module.less";
import styles from "./voiceCallSettings.module.less";

/** Settings → 语音通话: default voice, greeting, and the own 千问 key (local servers). */
export default function SettingsVoiceCall() {
  const { t } = useTranslation();
  const voices = useVoiceCallVoices();
  const [prefs, setPrefs] = useState<VoiceCallPreferences | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState<"voice" | "greeting" | null>(null);
  const [floating, setFloating] = useState(floatingWindowEnabled);

  const load = useCallback(() => {
    setError("");
    voiceCallApi
      .preferences()
      .then(setPrefs, (e) =>
        setError(apiErrorMessage(e, t("voiceCall.settings.loadFailed"), t)),
      );
  }, [t]);
  useEffect(load, [load]);

  const update = async (
    field: "voice" | "greeting",
    patch: { voice?: string; greeting?: boolean },
  ) => {
    if (!prefs) return;
    const before = prefs;
    setPrefs({ ...prefs, ...patch });
    setSaving(field);
    try {
      setPrefs(await voiceCallApi.setPreferences(patch));
    } catch (e) {
      setPrefs(before);
      message.error(apiErrorMessage(e, t("voiceCall.settings.saveFailed"), t));
    } finally {
      setSaving(null);
    }
  };

  return (
    <div className={settings.page}>
      <h2>{t("botSettings.sections.voice")}</h2>
      <p className={settings.description}>
        {t("voiceCall.settings.description")}
      </p>
      {error ? (
        <Alert
          type="error"
          showIcon
          message={error}
          action={
            <Button autoInsertSpace={false} size="small" onClick={load}>
              {t("octopBot.retry")}
            </Button>
          }
        />
      ) : !prefs ? (
        <Spin />
      ) : (
        <>
          <div className={settings.group}>
            <div className={settings.row}>
              <span>
                {t("voiceCall.settings.mode")}
                <small>
                  {t(`voiceCall.settings.modes.${prefs.mode}`, {
                    defaultValue: prefs.mode,
                  })}
                </small>
              </span>
            </div>
            <div className={settings.row}>
              <label htmlFor="voice-call-greeting">
                {t("voiceCall.settings.greeting")}
                <small>{t("voiceCall.settings.greetingHint")}</small>
              </label>
              <Switch
                id="voice-call-greeting"
                checked={prefs.greeting}
                loading={saving === "greeting"}
                onChange={(greeting) => void update("greeting", { greeting })}
              />
            </div>
            <div className={settings.row}>
              <label htmlFor="voice-call-floating">
                {t("voiceCall.settings.floating")}
                <small>{t("voiceCall.settings.floatingHint")}</small>
              </label>
              <Switch
                id="voice-call-floating"
                checked={floating}
                onChange={(on) => {
                  setFloatingWindowEnabled(on);
                  setFloating(on);
                }}
              />
            </div>
          </div>

          <h3 className={center.subhead}>{t("voiceCall.settings.voice")}</h3>
          <p className={settings.description}>
            {t("voiceCall.settings.voiceHint")}
          </p>
          {voices.data ? (
            <VoicePicker
              label={t("voiceCall.settings.voice")}
              voices={voices.data.voices}
              value={prefs.voice}
              disabled={saving === "voice"}
              onChange={(voice) =>
                voice &&
                voice !== prefs.voice &&
                void update("voice", { voice })
              }
            />
          ) : voices.error ? (
            <Alert
              type="error"
              showIcon
              message={apiErrorMessage(
                voices.error,
                t("voiceCall.settings.loadFailed"),
                t,
              )}
            />
          ) : (
            <Spin />
          )}

          {prefs.own_key.allowed && (
            <OwnKeyBlock
              prefs={prefs}
              onChanged={setPrefs}
              helpUrl={prefs.key_help_url}
            />
          )}
        </>
      )}
    </div>
  );
}

function OwnKeyBlock({
  prefs,
  onChanged,
  helpUrl,
}: {
  prefs: VoiceCallPreferences;
  onChanged: (prefs: VoiceCallPreferences) => void;
  helpUrl: string;
}) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState<"save" | "test" | "remove" | null>(null);
  const [result, setResult] = useState<OwnKeyTestResult | null>(null);
  const configured = prefs.own_key.configured;

  const save = async () => {
    const key = draft.trim();
    if (!key) return;
    setBusy("save");
    setResult(null);
    try {
      onChanged(await voiceCallApi.saveOwnKey(key));
      // The key lives on the server only; drop it from the page.
      setDraft("");
      message.success(t("voiceCall.settings.saved"));
    } catch (e) {
      message.error(apiErrorMessage(e, t("voiceCall.settings.saveFailed"), t));
    } finally {
      setBusy(null);
    }
  };

  const test = async () => {
    setBusy("test");
    setResult(null);
    try {
      setResult(await voiceCallApi.testOwnKey(draft.trim() || undefined));
    } catch (e) {
      setResult({
        ok: false,
        code: "NETWORK_ERROR",
        message: apiErrorMessage(e, t(callErrorKey("NETWORK_ERROR")), t),
      });
    } finally {
      setBusy(null);
    }
  };

  const remove = async () => {
    setBusy("remove");
    setResult(null);
    try {
      onChanged(await voiceCallApi.removeOwnKey());
      message.success(t("voiceCall.settings.ownKey.removed"));
    } catch (e) {
      message.error(apiErrorMessage(e, t("voiceCall.settings.saveFailed"), t));
    } finally {
      setBusy(null);
    }
  };

  return (
    <section className={styles.ownKey} aria-labelledby="voice-call-own-key">
      <h3 className={center.subhead} id="voice-call-own-key">
        {t("voiceCall.settings.ownKey.title")}
      </h3>
      <p className={settings.description}>
        {t("voiceCall.settings.ownKey.note")}{" "}
        <a href={helpUrl} target="_blank" rel="noopener noreferrer">
          {t("voiceCall.settings.ownKey.help")}
          <ExternalLink size={12} aria-hidden="true" />
        </a>
      </p>
      <div className={styles.keyCard}>
        <div className={styles.keyStatus}>
          <KeyRound size={16} aria-hidden="true" />
          <span>
            {configured
              ? t("voiceCall.settings.ownKey.configured", {
                  hint: prefs.own_key.key_hint ?? "••••",
                })
              : t("voiceCall.settings.ownKey.empty")}
          </span>
        </div>
        <form
          className={styles.keyForm}
          onSubmit={(event) => {
            event.preventDefault();
            void save();
          }}
        >
          <Input.Password
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            placeholder={t("voiceCall.settings.ownKey.placeholder")}
            aria-label={t("voiceCall.settings.ownKey.label")}
            autoComplete="off"
            spellCheck={false}
          />
          <Button
            autoInsertSpace={false}
            type="primary"
            htmlType="submit"
            loading={busy === "save"}
            disabled={!draft.trim() || (busy !== null && busy !== "save")}
          >
            {t("voiceCall.settings.ownKey.save")}
          </Button>
        </form>
        <div className={styles.keyActions}>
          <Button
            autoInsertSpace={false}
            loading={busy === "test"}
            disabled={(!configured && !draft.trim()) || busy !== null}
            onClick={() => void test()}
          >
            {t("voiceCall.settings.ownKey.test")}
          </Button>
          {configured && (
            <Popconfirm
              title={t("voiceCall.settings.ownKey.removeConfirm")}
              onConfirm={() => void remove()}
            >
              <Button
                autoInsertSpace={false}
                danger
                type="text"
                loading={busy === "remove"}
              >
                {t("voiceCall.settings.ownKey.remove")}
              </Button>
            </Popconfirm>
          )}
        </div>
        {result && (
          <p
            className={styles.testResult}
            data-ok={result.ok}
            role={result.ok ? "status" : "alert"}
          >
            {result.ok ? (
              <CheckCircle2 size={15} aria-hidden="true" />
            ) : (
              <XCircle size={15} aria-hidden="true" />
            )}
            {result.ok
              ? t("voiceCall.settings.ownKey.testOk")
              : result.message || t(callErrorKey(result.code))}
          </p>
        )}
      </div>
    </section>
  );
}

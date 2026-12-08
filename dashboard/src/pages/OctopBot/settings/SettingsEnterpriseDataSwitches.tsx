import { Switch } from "antd";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  enterpriseSettingsApi,
  type EnterpriseSettings,
} from "../../../api/modules/botEnterpriseAudit";
import { useCurrentUser } from "../../../hooks/useCurrentUser";
import { message } from "@/utils/antdMessage";
import { apiErrorMessage } from "../../../utils/apiError";
import { userCan } from "../../../utils/permissions";
import settings from "../BotClientSettings.module.less";

const SWITCHES = ["action_recording", "watermark"] as const;

/** The company's data switches; only members with org.policies may change them. */
export default function SettingsEnterpriseDataSwitches() {
  const { t } = useTranslation();
  const user = useCurrentUser();
  const editable = !user || userCan(user, "org.policies");
  const [values, setValues] = useState<EnterpriseSettings | null>(null);
  const [saving, setSaving] = useState<string | null>(null);

  useEffect(() => {
    enterpriseSettingsApi.get().then(setValues, () => undefined);
  }, []);

  if (!values) return null;

  const change = async (key: keyof EnterpriseSettings, on: boolean) => {
    setSaving(key);
    try {
      setValues(await enterpriseSettingsApi.update({ [key]: on }));
    } catch (error) {
      message.error(
        apiErrorMessage(
          error,
          t("botSettings.enterprise.switches.saveFailed"),
          t,
        ),
      );
    } finally {
      setSaving(null);
    }
  };

  return (
    <div className={settings.group}>
      {SWITCHES.map((key) => (
        <div key={key} className={settings.row}>
          <span>
            {t(`botSettings.enterprise.switches.${key}.title`)}
            <small>{t(`botSettings.enterprise.switches.${key}.text`)}</small>
          </span>
          <Switch
            checked={values[key]}
            disabled={!editable}
            loading={saving === key}
            aria-label={t(`botSettings.enterprise.switches.${key}.title`)}
            onChange={(on) => change(key, on)}
          />
        </div>
      ))}
    </div>
  );
}

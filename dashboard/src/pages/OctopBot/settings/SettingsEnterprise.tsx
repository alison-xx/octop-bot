import { useTranslation } from "react-i18next";
import settings from "../BotClientSettings.module.less";

/** Enterprise management. An empty section until the E1 admin pages land. */
export default function SettingsEnterprise() {
  const { t } = useTranslation();
  return (
    <div className={settings.page}>
      <h2>{t("botSettings.sections.enterprise")}</h2>
      <p className={settings.description}>
        {t("botSettings.enterprise.description")}
      </p>
    </div>
  );
}

import { useTranslation } from "react-i18next";
import settings from "../BotClientSettings.module.less";
import SettingsEnterpriseLicense from "./SettingsEnterpriseLicense";
import SettingsEnterpriseOffer from "./SettingsEnterpriseOffer";

/**
 * The enterprise section: management on a company's own instance, else the plan offer.
 * Management is an empty page until the E1 admin pages land.
 */
export default function SettingsEnterprise({
  mode,
  license = false,
}: {
  mode: "manage" | "offer";
  /** A private deployment: show its seat license. */
  license?: boolean;
}) {
  const { t } = useTranslation();
  if (mode === "offer") return <SettingsEnterpriseOffer />;
  return (
    <div className={settings.page}>
      <h2>{t("botSettings.enterprise.manageTitle")}</h2>
      <p className={settings.description}>
        {t("botSettings.enterprise.manageDescription")}
      </p>
      {license && <SettingsEnterpriseLicense />}
    </div>
  );
}

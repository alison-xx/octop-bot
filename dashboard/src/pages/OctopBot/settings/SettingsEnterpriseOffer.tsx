import { Button, Spin } from "antd";
import {
  BadgeCheck,
  Building2,
  ExternalLink,
  Network,
  UserRoundCog,
  Wallet,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import { useEnterpriseDiscovery } from "../useEnterpriseDiscovery";
import settings from "../BotClientSettings.module.less";
import styles from "./SettingsEnterprise.module.less";

const FALLBACK_PRICING = "https://octop-bot.lynxce.cn/pricing.html#enterprise";

const BENEFITS = [
  ["configure", Building2],
  ["permissions", Network],
  ["billing", Wallet],
  ["handover", UserRoundCog],
] as const;

/** Bot cloud: the account's enterprise plan, or an invitation to open one. */
export default function SettingsEnterpriseOffer() {
  const { t } = useTranslation();
  const discovery = useEnterpriseDiscovery();
  if (discovery === undefined)
    return (
      <div className={settings.page}>
        <Spin />
      </div>
    );
  const pricing = discovery?.pricing_url || FALLBACK_PRICING;
  const openPricing = () => {
    const url = new URL(pricing);
    url.searchParams.set(
      "from",
      /Electron\//.test(navigator.userAgent) ? "desktop" : "web",
    );
    window.open(url.href, "_blank", "noopener,noreferrer");
  };
  const organization = discovery?.organization_name ?? "";

  if (discovery && !discovery.offer)
    return (
      <div className={settings.page}>
        <h2>{t("botSettings.sections.enterprise")}</h2>
        <div className={`${settings.group} ${styles.status}`}>
          <BadgeCheck size={20} aria-hidden="true" />
          <span>
            <strong>
              {t("botSettings.enterprise.active", {
                organization,
                plan: discovery.plan_name ?? "",
              })}
            </strong>
            <small>{t("botSettings.enterprise.activeHint")}</small>
          </span>
        </div>
      </div>
    );

  return (
    <div className={settings.page}>
      <h2>{t("botSettings.sections.enterprise")}</h2>
      <p className={settings.description}>
        {t("botSettings.enterprise.description")}
      </p>
      {discovery?.is_enterprise && (
        <div className={`${settings.group} ${styles.status}`} data-warn>
          <Building2 size={20} aria-hidden="true" />
          <span>
            <strong>
              {t("botSettings.enterprise.inactive", { organization })}
            </strong>
            <small>
              {t(
                discovery.can_manage
                  ? "botSettings.enterprise.inactiveManager"
                  : "botSettings.enterprise.inactiveMember",
              )}
            </small>
          </span>
        </div>
      )}
      <ul className={`${settings.group} ${styles.benefits}`}>
        {BENEFITS.map(([key, Icon]) => (
          <li key={key}>
            <Icon size={18} aria-hidden="true" />
            <span>
              <strong>
                {t(`botSettings.enterprise.benefits.${key}.title`)}
              </strong>
              <small>{t(`botSettings.enterprise.benefits.${key}.text`)}</small>
            </span>
          </li>
        ))}
      </ul>
      <div className={styles.actions}>
        <Button type="primary" onClick={openPricing}>
          {t("botSettings.enterprise.viewPlans")}
          <ExternalLink size={14} aria-hidden="true" />
        </Button>
        <small>{t("botSettings.enterprise.footnote")}</small>
      </div>
    </div>
  );
}

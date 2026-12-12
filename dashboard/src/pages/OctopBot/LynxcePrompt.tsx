import { useCallback, useState } from "react";
import { Button } from "antd";
import { ArrowRight, X } from "lucide-react";
import { useTranslation } from "react-i18next";
import { CLOUD_LOGIN } from "../../api/modules/botWebLogin";
import lynxceLogo from "../../assets/providers/lynxce.png";
import { modal } from "../../utils/antdModal";
import styles from "./LynxcePrompt.module.less";

/** What the theme build leaves to Lynxce: a stock Octop server has none of it. */
export type LynxceFeature = "groups" | "market";

const TIP_KEY = "octop-bot:theme-lynxce-tip";

/**
 * Octop theme build: opening a feature that needs an Octop Bot server asks
 * the person to sign in to Lynxce instead of failing.
 */
export function useLynxcePrompt() {
  const { t } = useTranslation();
  return useCallback(
    (feature: LynxceFeature) =>
      modal.confirm({
        icon: <img className={styles.promptIcon} src={lynxceLogo} alt="" />,
        title: t("botTheme.locked." + feature),
        content: t("botTheme.lockedBody"),
        okText: t("botTheme.menuLynxce"),
        cancelText: t("botTheme.later"),
        onOk: () => window.location.assign(CLOUD_LOGIN),
      }),
    [t],
  );
}

/** Sidebar card: what a Lynxce account adds. Closing it keeps it closed here. */
export function LynxceTip() {
  const { t } = useTranslation();
  const [closed, setClosed] = useState(
    () => localStorage.getItem(TIP_KEY) === "closed",
  );
  if (closed) return null;
  return (
    <aside className={styles.tip} aria-labelledby="bot-lynxce-tip">
      <button
        type="button"
        className={styles.close}
        aria-label={t("botTheme.tipClose")}
        onClick={() => {
          localStorage.setItem(TIP_KEY, "closed");
          setClosed(true);
        }}
      >
        <X size={14} aria-hidden="true" />
      </button>
      <strong id="bot-lynxce-tip">
        <img src={lynxceLogo} alt="" />
        <span>{t("botTheme.tipTitle")}</span>
      </strong>
      <p>{t("botTheme.tipBody")}</p>
      <Button
        type="primary"
        size="small"
        block
        onClick={() => window.location.assign(CLOUD_LOGIN)}
      >
        {t("botTheme.menuLynxce")}
        <ArrowRight size={14} aria-hidden="true" />
      </Button>
    </aside>
  );
}

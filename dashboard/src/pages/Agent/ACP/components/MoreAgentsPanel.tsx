import { Button } from "antd";
import { useTranslation } from "react-i18next";

import { runnerIcon, runnerIconIsDark, runnerLabelKey } from "../constants";
import styles from "../index.module.less";

/** Known agents that are not on this computer yet. */
export function MoreAgentsPanel({
  runners,
  disabled,
  onInstall,
}: {
  runners: string[];
  disabled: boolean;
  onInstall: (runner: string) => void;
}) {
  const { t } = useTranslation();
  return (
    <section className={styles.moreAgents}>
      <h3>{t("acp.more.title")}</h3>
      <p className={styles.scopeHint}>{t("acp.more.hint")}</p>
      <ul>
        {runners.map((runner) => {
          const name = t(runnerLabelKey(runner));
          return (
            <li key={runner}>
              <img
                src={runnerIcon(runner)}
                alt=""
                className={
                  runnerIconIsDark(runner) ? styles.invertOnDark : undefined
                }
              />
              <span>{name}</span>
              <Button
                size="small"
                disabled={disabled}
                title={disabled ? t("acp.outboundBlockedTooltip") : undefined}
                aria-label={`${t("acp.more.install")} ${name}`}
                onClick={() => onInstall(runner)}
              >
                {t("acp.more.install")}
              </Button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

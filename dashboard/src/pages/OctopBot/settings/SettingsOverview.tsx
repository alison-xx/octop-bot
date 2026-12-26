import { useEffect, useState, type CSSProperties, type ReactNode } from "react";
import { Button } from "antd";
import { Plus } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { octopBotApi, type BotWorkspace } from "../../../api/modules/octopBot";
import {
  connectorsApi,
  type ConnectorInstance,
} from "../../../api/modules/connectors";
import {
  getUsageSeries,
  type UsageSeries,
} from "../../../api/modules/botUsage";
import { useTheme } from "../../../context/ThemeContext";
import {
  BOT_HOME,
  type BotSettingsSection,
} from "../../../utils/botClientRoute";
import { BotCharacter } from "../BotCharacter";
import { useRecharge } from "../CreditsWidgets";
import {
  formatCredits,
  isLowCredits,
  useLynxceCredits,
} from "../useLynxceCredits";
import ModelName from "../ModelName";
import type { SettingsTab } from "./settingsModel";
import styles from "./SettingsCenter.module.less";

const TEAM_PREVIEW = 6;

interface QuickCard {
  section: BotSettingsSection;
  tab?: SettingsTab;
  title: string;
  hint: string;
  warn?: boolean;
}

function compactNumber(value: number, language: string): string {
  return new Intl.NumberFormat(language.startsWith("zh") ? "zh-CN" : "en", {
    notation: "compact",
    maximumFractionDigits: 1,
  }).format(value);
}

export default function SettingsOverview({
  sections,
  tabs,
  ready,
  currentModel,
  onOpen,
}: {
  sections: BotSettingsSection[];
  tabs: Partial<Record<BotSettingsSection, SettingsTab[]>>;
  /** A chat model is set up; otherwise the first item to fix. */
  ready: boolean;
  currentModel: string | null;
  onOpen: (section: BotSettingsSection, tab?: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const { preference } = useTheme();
  const credits = useLynxceCredits();
  const { recharge, opening } = useRecharge();
  const [workspace, setWorkspace] = useState<BotWorkspace | null>(null);
  const [connectors, setConnectors] = useState<ConnectorInstance[] | null>(
    null,
  );
  const [usage, setUsage] = useState<UsageSeries | null>(null);
  const canConnect = Boolean(tabs.connect?.includes("connectors"));

  useEffect(() => {
    let live = true;
    octopBotApi.workspace().then(
      (value) => live && setWorkspace(value),
      () => undefined,
    );
    getUsageSeries({ window: "last_7d", bucket: "day" }).then(
      (value) => live && setUsage(value),
      () => undefined,
    );
    if (canConnect)
      connectorsApi.listInstances().then(
        (value) => live && setConnectors(value),
        () => undefined,
      );
    return () => {
      live = false;
    };
  }, [canConnect]);

  const expired = (connectors ?? []).filter(
    (c) => c.auth_status === "expired" || c.auth_status === "required",
  );
  const low = isLowCredits(credits);
  const attention: { key: string; text: string; action: ReactNode }[] = [];
  if (!ready && sections.includes("models"))
    attention.push({
      key: "model",
      text: t("botSettings.overview.noModel"),
      action: (
        <Button type="primary" onClick={() => onOpen("models")}>
          {t("botSettings.overview.connectModel")}
        </Button>
      ),
    });
  for (const connector of expired)
    attention.push({
      key: "connector:" + connector.instance_id,
      text: t("botSettings.overview.connectorExpired", {
        name: connector.display_name,
      }),
      action: (
        <Button onClick={() => onOpen("connect", "connectors")}>
          {t("botSettings.overview.reauthorize")}
        </Button>
      ),
    });
  if (low && credits.wallet)
    attention.push({
      key: "credits",
      text: t("botSettings.overview.lowCredits", {
        credits: formatCredits(credits.wallet.credits, i18n.language),
      }),
      action: (
        <Button
          type="primary"
          loading={opening}
          onClick={() => void recharge()}
        >
          {t("botCredits.recharge")}
        </Button>
      ),
    });

  const bots = workspace?.bots ?? [];
  const days = usage?.points.slice(-7) ?? [];
  const peak = Math.max(1, ...days.map((d) => d.total_tokens));
  const themeName = t(`botSettings.overview.theme.${preference}`);
  const allCards: QuickCard[] = [
    {
      section: "models",
      title: t("botSettings.sections.models"),
      hint: currentModel ? "" : t("botSettings.overview.noModelShort"),
      warn: !ready,
    },
    {
      section: "connect",
      title: t("botSettings.sections.connect"),
      hint:
        connectors === null
          ? t("botSettings.overview.connectHint")
          : expired.length
          ? t("botSettings.overview.connectExpired", {
              count: connectors.length,
              expired: expired.length,
            })
          : t("botSettings.overview.connectCount", {
              count: connectors.length,
            }),
      warn: expired.length > 0,
    },
    {
      section: "tools",
      title: t("botSettings.sections.tools"),
      hint: t("botSettings.overview.toolsHint"),
    },
    {
      section: "appearance",
      title: t("botSettings.sections.appearance"),
      hint: themeName,
    },
    {
      section: "knowledge",
      title: t("botSettings.sections.knowledge"),
      hint: t("botSettings.overview.knowledgeHint"),
    },
    {
      section: "team",
      tab: "tasks",
      title: t("botSettings.tabs.tasks"),
      hint: t("botSettings.overview.tasksHint"),
    },
    {
      section: "connect",
      tab: "phone",
      title: t("botSettings.tabs.phone"),
      hint: t("botSettings.overview.phoneHint"),
    },
    {
      section: "usage",
      title: t("botSettings.sections.usage"),
      hint: credits.wallet
        ? t("botSettings.overview.balance", {
            credits: formatCredits(credits.wallet.credits, i18n.language),
          })
        : t("botSettings.overview.usageHint"),
      warn: low,
    },
  ];
  const cards = allCards.filter(
    (card) =>
      sections.includes(card.section) &&
      (!card.tab || Boolean(tabs[card.section]?.includes(card.tab))),
  );

  return (
    <div className={styles.page}>
      <header className={styles.pageHead}>
        <h1>{t("botSettings.sections.overview")}</h1>
      </header>
      {attention.length > 0 && (
        <section
          className={styles.attention}
          aria-label={t("botSettings.overview.attention", {
            count: attention.length,
          })}
        >
          <h2>
            {t("botSettings.overview.attention", { count: attention.length })}
          </h2>
          {attention.map((item) => (
            <div key={item.key} className={styles.attentionRow}>
              <span className={styles.attentionDot} aria-hidden="true" />
              <span>{item.text}</span>
              {item.action}
            </div>
          ))}
        </section>
      )}
      <div className={styles.overviewGrid}>
        {sections.includes("team") && (
          <section className={styles.card}>
            <div className={styles.cardHead}>
              <h2>{t("botSettings.sections.team")}</h2>
              <button type="button" onClick={() => onOpen("team")}>
                {t("botSettings.overview.manageTeam")}
              </button>
            </div>
            <ul className={styles.team}>
              {bots.slice(0, TEAM_PREVIEW).map((bot) => (
                <li key={bot.agent_id}>
                  <button
                    type="button"
                    onClick={() =>
                      navigate(
                        BOT_HOME + "/bots/" + encodeURIComponent(bot.agent_id),
                      )
                    }
                  >
                    <BotCharacter bot={bot} size={44} badges={false} />
                    <span>{bot.name}</span>
                  </button>
                </li>
              ))}
              <li>
                <button
                  type="button"
                  onClick={() =>
                    navigate(BOT_HOME, { state: { botShortcut: "newBot" } })
                  }
                >
                  <span className={styles.teamAdd} aria-hidden="true">
                    <Plus size={18} />
                  </span>
                  <span>{t("botSettings.overview.newBot")}</span>
                </button>
              </li>
            </ul>
            {workspace && (
              <p className={styles.muted}>
                {t("botSettings.overview.teamSummary", {
                  bots: bots.length,
                  groups: workspace.groups.length,
                })}
              </p>
            )}
          </section>
        )}
        {sections.includes("usage") && (
          <section className={styles.card}>
            <div className={styles.cardHead}>
              <h2>{t("botSettings.overview.usageTitle")}</h2>
              <button type="button" onClick={() => onOpen("usage")}>
                {t("botSettings.overview.viewUsage")}
              </button>
            </div>
            <div className={styles.stats}>
              <div>
                <strong>
                  {usage
                    ? compactNumber(usage.totals.total_tokens, i18n.language)
                    : "—"}
                </strong>
                <small>Token</small>
              </div>
              <div>
                <strong>
                  {usage
                    ? compactNumber(usage.totals.model_calls, i18n.language)
                    : "—"}
                </strong>
                <small>{t("botSettings.overview.calls")}</small>
              </div>
              {credits.wallet && (
                <div>
                  <strong>
                    {formatCredits(credits.wallet.credits, i18n.language)}
                  </strong>
                  <small>{t("botSettings.usage.balance")}</small>
                </div>
              )}
            </div>
            {days.some((day) => day.total_tokens > 0) && (
              <div
                className={styles.spark}
                role="img"
                aria-label={t("botSettings.overview.sparkLabel")}
              >
                {days.map((day, i) => (
                  <span
                    key={day.key}
                    title={
                      day.key +
                      " · " +
                      compactNumber(day.total_tokens, i18n.language) +
                      " Token"
                    }
                    data-last={i === days.length - 1 || undefined}
                    style={
                      {
                        height:
                          Math.max(6, (day.total_tokens / peak) * 100) + "%",
                        "--i": i,
                      } as CSSProperties
                    }
                  />
                ))}
              </div>
            )}
          </section>
        )}
      </div>
      <div className={styles.quickGrid}>
        {cards.map((card) => (
          <button
            key={card.section + (card.tab ?? "")}
            type="button"
            className={styles.quick}
            onClick={() => onOpen(card.section, card.tab)}
          >
            <strong>
              {card.title}
              {card.warn && (
                <span
                  className={styles.attentionDot}
                  role="img"
                  aria-label={t("botSettings.needsAttention")}
                />
              )}
            </strong>
            <span>
              {card.section === "models" && currentModel ? (
                <ModelName id={currentModel} />
              ) : (
                card.hint
              )}
            </span>
          </button>
        ))}
      </div>
    </div>
  );
}

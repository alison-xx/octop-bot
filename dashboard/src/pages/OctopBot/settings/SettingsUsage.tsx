import { useEffect, useMemo, useState, type CSSProperties } from "react";
import { Alert, Button, DatePicker, Segmented, Spin } from "antd";
import { ChevronRight, Download, RefreshCw, X } from "lucide-react";
import { useTranslation } from "react-i18next";
import type { Dayjs } from "dayjs";
import {
  getUsageSeries,
  type UsageBucket,
  type UsageSeries,
  type UsageSplit,
} from "../../../api/modules/botUsage";
import { requestBlob } from "../../../api/request";
import { message } from "@/utils/antdMessage";
import { saveBlobAsFile } from "../../../utils/saveBlobAsFile";
import { useRecharge } from "../CreditsWidgets";
import ModelName from "../ModelName";
import {
  formatCredits,
  isLowCredits,
  useLynxceCredits,
} from "../useLynxceCredits";
import UsageChart, { OTHER, type ChartSeries } from "./UsageChart";
import UsageHeatmap from "./UsageHeatmap";
import { compact, exact, useCountUp } from "./usageFormat";
import styles from "./SettingsCenter.module.less";

type Range = "24h" | "7d" | "30d" | "12w" | "12m" | "custom";

const PRESETS: Record<
  Exclude<Range, "custom">,
  { window: string; bucket: UsageBucket }
> = {
  "24h": { window: "last_24h", bucket: "hour" },
  "7d": { window: "last_7d", bucket: "day" },
  "30d": { window: "last_30d", bucket: "day" },
  "12w": { window: "last_12w", bucket: "week" },
  "12m": { window: "last_12m", bucket: "month" },
};

/** Distinct in hue and lightness; the last one is "everything else". */
const SERIES_COLORS = [
  "#2f6fde",
  "#e4572e",
  "#1f8a5b",
  "#c27803",
  "#7a4fd6",
  "#0f8b8d",
];
const OTHER_COLOR = "var(--settings-other, #c7c7cb)";
const RANK_PREVIEW = 6;

/** Purposes the ledger records; anything else shows as "other". */
const KNOWN_SOURCES = [
  "chat",
  "cron",
  "side_chat",
  "ask_agent",
  "portal",
  "voice_call",
];

function customBucket(days: number): UsageBucket {
  if (days <= 2) return "hour";
  if (days <= 62) return "day";
  if (days <= 365) return "week";
  return "month";
}

/** Change against the previous period, or null when there is nothing to compare. */
function change(current: number, previous: number): number | null {
  if (!previous) return null;
  return Math.round(((current - previous) / previous) * 100);
}

/**
 * Change against the previous period. Spending more reads amber and less
 * green; ``neutral`` is for figures where neither direction is better.
 */
function Delta({
  value,
  unit = "%",
  neutral = false,
}: {
  value: number | null;
  unit?: string;
  neutral?: boolean;
}) {
  const { t } = useTranslation();
  // Nothing to compare with (a new account, or the period before had no use).
  if (value === null) return null;
  if (value === 0) return <small>{t("botSettings.usage.flat")}</small>;
  return (
    <small data-direction={neutral ? undefined : value > 0 ? "up" : "down"}>
      {t("botSettings.usage.vsPrevious")} {value > 0 ? "↑ " : "↓ "}
      {Math.abs(value) + unit}
    </small>
  );
}

/** A headline figure that eases to its new value and shows a placeholder while loading. */
function StatValue({
  value,
  render,
}: {
  value: number | null;
  render: (value: number) => string;
}) {
  const shown = useCountUp(value);
  return shown === null ? (
    <span className={styles.skeleton} aria-hidden="true" />
  ) : (
    <strong>{render(shown)}</strong>
  );
}

export default function SettingsUsage() {
  const { t, i18n } = useTranslation();
  const language = i18n.language;
  const credits = useLynxceCredits();
  const { recharge, opening } = useRecharge();
  const [range, setRange] = useState<Range>("30d");
  const [custom, setCustom] = useState<[Dayjs, Dayjs] | null>(null);
  const [split, setSplit] = useState<UsageSplit>("agent");
  const [agent, setAgent] = useState<{ key: string; label: string } | null>(
    null,
  );
  const [data, setData] = useState<Partial<
    Record<UsageSplit, UsageSeries>
  > | null>(null);
  const [loading, setLoading] = useState(true);
  const [heat, setHeat] = useState<UsageSeries | null>(null);
  const [error, setError] = useState(false);
  const [revision, setRevision] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [expanded, setExpanded] = useState<
    Partial<Record<UsageSplit, boolean>>
  >({});

  const query = useMemo(() => {
    if (range !== "custom") return PRESETS[range];
    if (!custom) return null;
    const [from, to] = custom;
    return {
      window: `range:${from.format("YYYY-MM-DD")}:${to.format("YYYY-MM-DD")}`,
      bucket: customBucket(to.diff(from, "day") + 1),
    };
  }, [range, custom]);

  useEffect(() => {
    if (!query) return;
    let live = true;
    // Keep the last figures on screen while the next range loads.
    setLoading(true);
    setError(false);
    // With a Bot picked, rank its models and purposes instead of Bots.
    const splits: UsageSplit[] = agent
      ? ["model", "source"]
      : ["agent", "model", "source"];
    Promise.all(
      splits.map((s) =>
        getUsageSeries({ ...query, split: s, agentId: agent?.key }),
      ),
    ).then(
      (results) => {
        if (!live) return;
        setData(Object.fromEntries(splits.map((s, i) => [s, results[i]])));
        setLoading(false);
      },
      () => {
        if (!live) return;
        setError(true);
        setLoading(false);
      },
    );
    return () => {
      live = false;
    };
  }, [query, agent, revision]);

  useEffect(() => {
    let live = true;
    getUsageSeries({
      window: "last_53w",
      bucket: "day",
      agentId: agent?.key,
    }).then(
      (value) => live && setHeat(value),
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [agent, revision]);

  const chartSplit: UsageSplit = agent && split === "agent" ? "model" : split;
  const chart = data?.[chartSplit];
  const base = data?.model ?? data?.agent;
  const sourceLabel = (key: string) =>
    KNOWN_SOURCES.includes(key)
      ? t(`botSettings.usage.sources.${key}`)
      : t("botSettings.usage.sources.other");
  const nameFor = (s: UsageSplit, key: string, label: string) =>
    key === OTHER ? (
      t("botSettings.usage.other")
    ) : s === "model" ? (
      <ModelName id={key} />
    ) : s === "source" ? (
      sourceLabel(key)
    ) : (
      label
    );

  const top = (chart?.keys ?? []).slice(0, SERIES_COLORS.length);
  const hasOther = (chart?.keys.length ?? 0) > top.length;
  const series: ChartSeries[] = [
    ...top.map((k, i) => ({
      key: k.key,
      label: nameFor(chartSplit, k.key, k.label),
      color: SERIES_COLORS[i],
    })),
    ...(hasOther
      ? [
          {
            key: OTHER,
            label: t("botSettings.usage.other"),
            color: OTHER_COLOR,
          },
        ]
      : []),
  ];

  const exportExcel = async () => {
    if (!query) return;
    setExporting(true);
    try {
      const params = new URLSearchParams({ window: query.window });
      if (agent) params.set("agent_id", agent.key);
      const blob = await requestBlob(`/usage/export.xlsx?${params}`);
      await saveBlobAsFile(
        blob,
        `${t("tokenUsage.exportFilenamePrefix")}_${query.window.replace(
          /[^A-Za-z0-9._-]+/g,
          "_",
        )}.xlsx`,
      );
    } catch {
      message.error(t("tokenUsage.exportFailed"));
    } finally {
      setExporting(false);
    }
  };

  const totals = base?.totals;
  const previous = base?.previous;
  const rankings: { split: UsageSplit; title: string }[] = agent
    ? [
        { split: "model", title: t("botSettings.usage.byModel") },
        { split: "source", title: t("botSettings.usage.bySource") },
      ]
    : [
        { split: "agent", title: t("botSettings.usage.byBot") },
        { split: "model", title: t("botSettings.usage.byModel") },
      ];
  const stats: {
    key: string;
    label: string;
    value: number | null;
    render: (value: number) => string;
    title?: string;
    delta: number | null;
    unit?: string;
    neutral?: boolean;
  }[] = [
    {
      key: "tokens",
      label: "Token",
      value: totals?.total_tokens ?? null,
      render: (v) => compact(Math.round(v), language),
      title: totals
        ? exact(totals.total_tokens, language) + " Token"
        : undefined,
      delta:
        totals && previous
          ? change(totals.total_tokens, previous.total_tokens)
          : null,
    },
    {
      key: "output",
      label: t("botSettings.usage.output"),
      value: totals?.output_tokens ?? null,
      render: (v) => compact(Math.round(v), language),
      title: totals
        ? exact(totals.output_tokens, language) + " Token"
        : undefined,
      delta:
        totals && previous
          ? change(totals.output_tokens, previous.output_tokens)
          : null,
    },
    {
      key: "cache",
      label: t("botSettings.usage.cacheHit"),
      value: totals?.cache_hit_percent ?? null,
      render: (v) => Math.round(v) + "%",
      delta:
        totals && previous?.input_tokens
          ? totals.cache_hit_percent - previous.cache_hit_percent
          : null,
      unit: t("botSettings.usage.points"),
      neutral: true,
    },
    {
      key: "calls",
      label: t("botSettings.overview.calls"),
      value: totals?.model_calls ?? null,
      render: (v) => exact(Math.round(v), language),
      delta:
        totals && previous
          ? change(totals.model_calls, previous.model_calls)
          : null,
    },
  ];

  return (
    <div
      className={`${styles.page} ${styles.usage}`}
      data-loading={(loading && data !== null) || undefined}
    >
      <header className={styles.usageHead}>
        <h1>
          {t("botSettings.sections.usage")}
          {loading && data !== null && (
            <Spin size="small" className={styles.usageSpin} />
          )}
        </h1>
        <div className={styles.usageControls}>
          <Segmented<Range>
            value={range}
            onChange={setRange}
            options={(
              ["24h", "7d", "30d", "12w", "12m", "custom"] as const
            ).map((value) => ({
              value,
              label: t(`botSettings.usage.ranges.${value}`),
            }))}
          />
          {range === "custom" && (
            <DatePicker.RangePicker
              value={custom}
              allowClear={false}
              onChange={(value) =>
                value?.[0] && value[1] && setCustom([value[0], value[1]])
              }
              aria-label={t("botSettings.usage.ranges.custom")}
            />
          )}
          <Button
            icon={<Download size={15} />}
            loading={exporting}
            disabled={!query}
            onClick={() => void exportExcel()}
          >
            {t("botSettings.usage.export")}
          </Button>
        </div>
      </header>

      {agent && (
        <div className={styles.usageFocus}>
          <span>{t("botSettings.usage.focus", { name: agent.label })}</span>
          <Button
            size="small"
            type="text"
            icon={<X size={14} />}
            aria-label={t("botSettings.usage.clearFocus")}
            onClick={() => setAgent(null)}
          />
        </div>
      )}

      {error && (
        <Alert
          type="error"
          showIcon
          message={t("botSettings.usage.loadFailed")}
          action={
            <Button
              icon={<RefreshCw size={14} />}
              onClick={() => setRevision((v) => v + 1)}
            >
              {t("octopBot.retry")}
            </Button>
          }
        />
      )}

      <div className={styles.usageStats}>
        {credits.status !== "none" && credits.status !== "idle" && (
          <div className={styles.usageStat} data-balance>
            <span>{t("botSettings.usage.balance")}</span>
            <StatValue
              value={credits.wallet ? credits.wallet.credits : null}
              render={(v) => formatCredits(Math.round(v), language)}
            />
            <Button
              size="small"
              type={isLowCredits(credits) ? "primary" : "default"}
              loading={opening}
              disabled={!credits.wallet}
              onClick={() => void recharge()}
            >
              {t("botCredits.recharge")}
            </Button>
          </div>
        )}
        {stats.map((stat, index) => (
          <div
            key={stat.key}
            className={styles.usageStat}
            title={stat.title}
            style={{ ["--i" as string]: index + 1 }}
          >
            <span>{stat.label}</span>
            <StatValue value={stat.value} render={stat.render} />
            {totals && previous && (
              <Delta
                value={stat.delta}
                unit={stat.unit}
                neutral={stat.neutral}
              />
            )}
          </div>
        ))}
      </div>

      <div className={styles.usageMain}>
        <section className={`${styles.card} ${styles.usageChart}`}>
          <div className={styles.cardHead}>
            <h2>{t("botSettings.usage.trend")}</h2>
            <Segmented<UsageSplit>
              size="small"
              value={chartSplit}
              onChange={setSplit}
              options={(agent
                ? (["model", "source"] as const)
                : (["agent", "model", "source"] as const)
              ).map((value) => ({
                value,
                label: t(`botSettings.usage.split.${value}`),
              }))}
            />
          </div>
          {!chart ? (
            <div className={styles.chartSkeleton} aria-hidden="true">
              {Array.from({ length: 14 }, (_, i) => (
                <span key={i} style={{ height: 20 + ((i * 37) % 60) + "%" }} />
              ))}
            </div>
          ) : chart.totals.total_tokens === 0 ? (
            <p className={styles.usageEmpty}>{t("botSettings.usage.empty")}</p>
          ) : (
            <UsageChart
              key={chart.window + chartSplit + (agent?.key ?? "")}
              points={chart.points}
              series={series}
              bucket={chart.bucket}
            />
          )}
        </section>

        <div className={styles.rankings}>
          {rankings.map((ranking) => {
            const list = data?.[ranking.split]?.keys ?? [];
            const sum = list.reduce((acc, k) => acc + k.total_tokens, 0) || 1;
            const max = Math.max(1, ...list.map((k) => k.total_tokens));
            const open = expanded[ranking.split] ?? false;
            const visible = open ? list : list.slice(0, RANK_PREVIEW);
            return (
              <section key={ranking.split} className={styles.card}>
                <h2 className={styles.rankTitle}>{ranking.title}</h2>
                {!data ? (
                  <div className={styles.rankSkeleton} aria-hidden="true">
                    <span />
                    <span />
                    <span />
                  </div>
                ) : list.length === 0 ? (
                  <p className={styles.muted}>{t("botSettings.usage.empty")}</p>
                ) : (
                  <>
                    <ol className={styles.rank}>
                      {visible.map((item, index) => {
                        const share = Math.round(
                          (item.total_tokens / sum) * 100,
                        );
                        const row = (
                          <>
                            <span className={styles.rankLine}>
                              <span className={styles.rankName}>
                                {nameFor(ranking.split, item.key, item.label)}
                              </span>
                              <span className={styles.rankShare}>
                                {share < 1 ? "<1" : share}%
                              </span>
                              <b>{compact(item.total_tokens, language)}</b>
                              {ranking.split === "agent" && (
                                <ChevronRight
                                  size={14}
                                  className={styles.rankGo}
                                  aria-hidden="true"
                                />
                              )}
                            </span>
                            <span className={styles.rankBar} aria-hidden="true">
                              <span
                                style={
                                  {
                                    width:
                                      (item.total_tokens / max) * 100 + "%",
                                    "--i": index,
                                  } as CSSProperties
                                }
                              />
                            </span>
                          </>
                        );
                        const title =
                          exact(item.total_tokens, language) +
                          " Token · " +
                          t("botSettings.usage.tipCalls", {
                            count: item.model_calls,
                          });
                        return (
                          <li key={item.key}>
                            {ranking.split === "agent" ? (
                              <button
                                type="button"
                                title={
                                  t("botSettings.usage.focusHint") +
                                  "\n" +
                                  title
                                }
                                onClick={() =>
                                  setAgent({ key: item.key, label: item.label })
                                }
                              >
                                {row}
                              </button>
                            ) : (
                              <div title={title}>{row}</div>
                            )}
                          </li>
                        );
                      })}
                    </ol>
                    {list.length > RANK_PREVIEW && (
                      <button
                        type="button"
                        className={styles.rankMore}
                        onClick={() =>
                          setExpanded((e) => ({ ...e, [ranking.split]: !open }))
                        }
                      >
                        {open
                          ? t("botSettings.usage.showLess")
                          : t("botSettings.usage.showAll", {
                              count: list.length,
                            })}
                      </button>
                    )}
                  </>
                )}
              </section>
            );
          })}
        </div>
      </div>

      <section className={styles.card}>
        <div className={styles.cardHead}>
          <h2>{t("botSettings.usage.activity")}</h2>
        </div>
        {heat ? (
          <UsageHeatmap points={heat.points} />
        ) : (
          <div className={styles.heatSkeleton} aria-hidden="true" />
        )}
      </section>
      <p className={styles.muted}>{t("botSettings.usage.note")}</p>
    </div>
  );
}

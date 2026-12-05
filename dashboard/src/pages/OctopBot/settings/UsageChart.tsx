import { useState, type CSSProperties, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { UsageBucket, UsageSeries } from "../../../api/modules/botUsage";
import {
  bucketTick,
  bucketTitle,
  compact,
  exact,
  niceCeil,
} from "./usageFormat";
import styles from "./SettingsCenter.module.less";

export interface ChartSeries {
  key: string;
  label: ReactNode;
  color: string;
}

export const OTHER = "__other__";
/** At most this many date labels under the bars. */
const TICKS = 6;
/** Fewest buckets left after dropping leading empty ones. */
const MIN_BUCKETS = 7;

/**
 * Drop the empty buckets before the first use (a new account's first weeks)
 * so the bars fill the plot, but keep at least ``MIN_BUCKETS`` so one busy
 * day does not become a single wide block.
 */
export function trimLeadingEmpty<T extends { total_tokens: number }>(
  points: T[],
): T[] {
  const first = points.findIndex((p) => p.total_tokens > 0);
  if (first <= 0) return points;
  return points.slice(
    Math.min(first, Math.max(0, points.length - MIN_BUCKETS)),
  );
}

/** Evenly spaced label positions counted back from the latest bucket. */
export function tickIndexes(count: number): number[] {
  if (count <= MIN_BUCKETS + 1)
    return Array.from({ length: count }, (_, i) => i);
  const step = Math.ceil((count - 1) / (TICKS - 1));
  const out: number[] = [];
  for (let i = count - 1; i >= 0; i -= step) out.unshift(i);
  return out;
}

/**
 * Stacked bars with a y axis, a hover/keyboard tooltip that breaks a bucket
 * down by series, and a rise-in animation whenever the data changes.
 */
export default function UsageChart({
  points: allPoints,
  series,
  bucket,
}: {
  points: UsageSeries["points"];
  series: ChartSeries[];
  bucket: UsageBucket;
}) {
  const { t, i18n } = useTranslation();
  const language = i18n.language;
  const [active, setActive] = useState<number | null>(null);
  const [focusKey, setFocusKey] = useState<string | null>(null);
  const points = trimLeadingEmpty(allPoints);

  const named = new Set(
    series.filter((s) => s.key !== OTHER).map((s) => s.key),
  );
  const valueOf = (point: UsageSeries["points"][number], key: string) =>
    key === OTHER
      ? point.total_tokens -
        Object.entries(point.values)
          .filter(([k]) => named.has(k))
          .reduce((sum, [, v]) => sum + v, 0)
      : point.values[key] ?? 0;

  const top = niceCeil(Math.max(0, ...points.map((p) => p.total_tokens)));
  const at = (index: number) => ((index + 0.5) / points.length) * 100;

  const shown = active === null ? null : points[active];
  const breakdown = shown
    ? series
        .map((s) => ({ ...s, value: valueOf(shown, s.key) }))
        .filter((s) => s.value > 0)
        .sort((a, b) => b.value - a.value)
    : [];
  const weekOf = (date: string) => t("botSettings.usage.weekOf", { date });

  return (
    <div className={styles.chart}>
      <ul className={styles.legend}>
        {series.map((item) => (
          <li
            key={item.key}
            data-dim={(focusKey !== null && focusKey !== item.key) || undefined}
            onMouseEnter={() => setFocusKey(item.key)}
            onMouseLeave={() => setFocusKey(null)}
          >
            <i style={{ background: item.color }} aria-hidden="true" />
            {item.label}
          </li>
        ))}
      </ul>
      <div className={styles.chartBody}>
        <div className={styles.chartAxis} aria-hidden="true">
          <span>{compact(top, language)}</span>
          <span>{compact(top / 2, language)}</span>
          <span>0</span>
        </div>
        <div className={styles.chartPlot} onMouseLeave={() => setActive(null)}>
          <div className={styles.chartGrid} aria-hidden="true">
            <i />
            <i />
            <i />
          </div>
          <div
            className={styles.bars}
            role="img"
            tabIndex={0}
            aria-label={t("botSettings.usage.chartLabel")}
            onBlur={() => setActive(null)}
            onKeyDown={(event) => {
              if (event.key !== "ArrowLeft" && event.key !== "ArrowRight")
                return;
              event.preventDefault();
              const step = event.key === "ArrowLeft" ? -1 : 1;
              setActive((current) =>
                Math.min(
                  points.length - 1,
                  Math.max(
                    0,
                    (current ?? (step > 0 ? -1 : points.length)) + step,
                  ),
                ),
              );
            }}
          >
            {points.map((point, index) => (
              <div
                key={point.key}
                className={styles.bar}
                data-active={active === index || undefined}
                data-dim={(active !== null && active !== index) || undefined}
                onMouseEnter={() => setActive(index)}
              >
                <div
                  className={styles.barStack}
                  style={
                    {
                      height: (point.total_tokens / top) * 100 + "%",
                      "--i": Math.min(index, 40),
                    } as CSSProperties
                  }
                >
                  {series.map((item) => {
                    const value = valueOf(point, item.key);
                    return value > 0 ? (
                      <span
                        key={item.key}
                        data-dim={
                          (focusKey !== null && focusKey !== item.key) ||
                          undefined
                        }
                        style={{ flexGrow: value, background: item.color }}
                      />
                    ) : null;
                  })}
                </div>
              </div>
            ))}
          </div>
          {shown && active !== null && (
            <div
              className={styles.chartTip}
              role="status"
              data-side={at(active) > 60 ? "left" : "right"}
              style={{ left: at(active) + "%" }}
            >
              <strong>
                {bucketTitle(shown.key, bucket, language, weekOf)}
              </strong>
              <div className={styles.chartTipTotal}>
                <b>{exact(shown.total_tokens, language)}</b> Token
                <span>
                  {t("botSettings.usage.tipCalls", {
                    count: shown.model_calls,
                  })}
                </span>
              </div>
              {breakdown.length > 0 && (
                <ul>
                  {breakdown.map((item) => (
                    <li key={item.key}>
                      <i
                        style={{ background: item.color }}
                        aria-hidden="true"
                      />
                      <span>{item.label}</span>
                      <b>{compact(item.value, language)}</b>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      </div>
      <div className={styles.chartTicks} aria-hidden="true">
        {tickIndexes(points.length).map((index) => (
          <span
            key={index}
            data-active={active === index || undefined}
            style={{ left: at(index) + "%" }}
          >
            {bucketTick(points[index].key, bucket, language)}
          </span>
        ))}
      </div>
    </div>
  );
}

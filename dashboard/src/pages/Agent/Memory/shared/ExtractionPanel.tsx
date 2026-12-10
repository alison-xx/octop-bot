/**
 * ExtractionPanel — what is waiting to be distilled, and a way to do it now.
 *
 * Shown wherever an expert has captured conversation memory but few or no
 * long-term memories: the overview pipeline and the empty memory views.
 * Renders nothing when nothing is pending, or when the server predates the
 * extraction route.
 */

import { Button, Progress } from "antd";
import { AlertTriangle, CheckCircle2, Loader2, Sparkles } from "lucide-react";
import { useTranslation } from "react-i18next";
import cx from "classnames";

import { useMemoryExtraction } from "./useMemoryExtraction";
import styles from "./ExtractionPanel.module.less";

interface Props {
  agentId: string;
  /** Idle window from the expert's memory settings, used in the hint. */
  idleSeconds?: number | null;
  /** Fixed extraction interval, when the expert extracts on a schedule instead. */
  intervalSeconds?: number | null;
  readOnly?: boolean;
  /** Called after an on-demand run ends, to reload what the page shows. */
  onExtracted?: () => void;
  /** Centered layout for empty states. */
  centered?: boolean;
  /** Bump to re-read the pending count (the page's refresh button). */
  revision?: number;
}

export default function ExtractionPanel({
  agentId,
  idleSeconds,
  intervalSeconds,
  readOnly = false,
  onExtracted,
  centered = false,
  revision = 0,
}: Props) {
  const { t } = useTranslation();
  const { status, loading, unavailable, starting, start } = useMemoryExtraction(
    agentId,
    onExtracted,
    revision,
  );

  if (loading || unavailable || !status) return null;
  const job = status.job;
  const pending = status.pending_events;
  const className = cx(styles.panel, centered && styles.centered);

  if (job?.phase === "running") {
    const percent = job.total_sessions
      ? Math.round((job.done_sessions / job.total_sessions) * 100)
      : 0;
    return (
      <div className={cx(className, styles.running)} role="status">
        <div className={styles.head}>
          <Loader2 size={15} className={styles.spin} aria-hidden />
          <strong>
            {t(
              "memory.extraction.running",
              "正在提炼对话记忆（{{done}}/{{total}} 段对话）",
              { done: job.done_sessions, total: job.total_sessions },
            )}
          </strong>
        </div>
        <Progress
          percent={percent}
          size="small"
          showInfo={false}
          className={styles.progress}
        />
        <p className={styles.note}>
          {t(
            "memory.extraction.runningHint",
            "提炼完成后页面会自动刷新，可以先离开这里。",
          )}
        </p>
      </div>
    );
  }

  const action =
    !readOnly && pending > 0 ? (
      <Button
        type="primary"
        size="small"
        icon={<Sparkles size={13} aria-hidden />}
        loading={starting}
        onClick={() => void start()}
      >
        {job?.phase === "failed"
          ? t("memory.extraction.retry", "重新提炼")
          : job?.phase === "done" && job.remaining_sessions > 0
          ? t("memory.extraction.continue", "继续提炼")
          : t("memory.extraction.start", "立即提炼")}
      </Button>
    ) : null;

  if (job?.phase === "failed" && pending > 0) {
    return (
      <div className={cx(className, styles.failed)} role="alert">
        <div className={styles.head}>
          <AlertTriangle size={15} aria-hidden />
          <strong>{t("memory.extraction.failed", "上次提炼没有完成")}</strong>
          {action}
        </div>
        <p className={styles.note}>
          {t(
            "memory.extraction.failedHint",
            "已有记忆不受影响。可以重新提炼；如果一直失败，请在设置里检查记忆提取模型。",
          )}
        </p>
        {job.error ? (
          <details className={styles.details}>
            <summary>
              {t("memory.pipeline.extractFailureDetails", "失败详情")}
            </summary>
            <pre>{job.error}</pre>
          </details>
        ) : null}
      </div>
    );
  }

  if (pending > 0) {
    const minutes =
      idleSeconds && idleSeconds > 0
        ? Math.max(1, Math.round(idleSeconds / 60))
        : null;
    return (
      <div className={className}>
        <div className={styles.head}>
          <Sparkles size={15} aria-hidden className={styles.brand} />
          <strong>
            {job?.phase === "done" && job.remaining_sessions > 0
              ? t(
                  "memory.extraction.partlyDone",
                  "已提炼 {{done}} 段对话，还有 {{n}} 条对话记忆待提炼",
                  { done: job.done_sessions, n: pending },
                )
              : t(
                  "memory.extraction.pending",
                  "{{n}} 条对话记忆还没提炼成长期记忆",
                  { n: pending },
                )}
          </strong>
          {action}
        </div>
        <p className={styles.note}>
          {intervalSeconds && intervalSeconds > 0
            ? t(
                "memory.extraction.pendingHintInterval",
                "每 {{every}}自动提炼一次；想马上看到结果，可以现在提炼。提炼会调用记忆提取模型。",
                { every: intervalLabel(intervalSeconds, t) },
              )
            : minutes
            ? t(
                "memory.extraction.pendingHint",
                "对话安静 {{m}} 分钟后会自动提炼；想马上看到结果，可以现在提炼。提炼会调用记忆提取模型。",
                { m: minutes },
              )
            : t(
                "memory.extraction.pendingHintNoIdle",
                "对话安静一段时间后会自动提炼；想马上看到结果，可以现在提炼。提炼会调用记忆提取模型。",
              )}
        </p>
      </div>
    );
  }

  if (job?.phase === "done") {
    return (
      <div className={cx(className, styles.done)} role="status">
        <div className={styles.head}>
          <CheckCircle2 size={15} aria-hidden />
          <strong>
            {t("memory.extraction.done", "对话记忆都已提炼完（{{n}} 段对话）", {
              n: job.done_sessions,
            })}
          </strong>
        </div>
      </div>
    );
  }

  return null;
}

function intervalLabel(
  seconds: number,
  t: ReturnType<typeof useTranslation>["t"],
): string {
  if (seconds >= 3600) {
    const hours = Math.round(seconds / 360) / 10;
    return t("memory.extraction.everyHours", "{{n}} 小时", { n: hours });
  }
  const minutes = Math.max(1, Math.round(seconds / 60));
  return t("memory.extraction.everyMinutes", "{{n}} 分钟", { n: minutes });
}

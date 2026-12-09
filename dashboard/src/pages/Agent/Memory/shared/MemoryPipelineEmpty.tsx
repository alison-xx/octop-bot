/**
 * MemoryPipelineEmpty — guided empty state for the memory tree / atom list.
 *
 * A bare <Empty> reads as "memory is broken" to users whose atoms haven't
 * been distilled yet, even though raw materials are being captured from the
 * very first conversation turn. This component checks stats_counts and, when
 * raw events exist, explains that distillation runs automatically after the
 * session goes idle — turning "it doesn't work" into "it's on its way".
 *
 * Degrades to the plain <Empty> whenever stats are unavailable (endpoint
 * missing in test mocks, request failure, older bridge), matching the
 * defensive pattern in LineageStrip.
 */

import { useCallback, useEffect, useState } from "react";
import { Empty, Skeleton } from "antd";
import { useTranslation } from "react-i18next";

import {
  memoryDashboardApi,
  type StatsCounts,
} from "../../../../api/modules/memoryDashboard";
import ExtractionPanel from "./ExtractionPanel";

interface Props {
  agentId: string;
  /** Reload the surrounding view after an on-demand distillation ends. */
  onExtracted?: () => void;
}

export default function MemoryPipelineEmpty({ agentId, onExtracted }: Props) {
  const { t } = useTranslation();
  const [counts, setCounts] = useState<StatsCounts | null>(null);
  const [loading, setLoading] = useState(true);
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setCounts(null);

    (async () => {
      try {
        if (typeof memoryDashboardApi.statsCounts !== "function") return;
        const c = await memoryDashboardApi
          .statsCounts(agentId)
          .catch(() => null);
        if (!cancelled) setCounts(c);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [agentId, revision]);

  const handleExtracted = useCallback(() => {
    setRevision((value) => value + 1);
    onExtracted?.();
  }, [onExtracted]);

  if (loading) {
    return <Skeleton active paragraph={{ rows: 2 }} title={false} />;
  }

  const rawCount = counts?.raw_events ?? 0;
  const pendingCount = counts?.candidates_pending ?? 0;

  if (rawCount <= 0) {
    return (
      <Empty
        image={Empty.PRESENTED_IMAGE_SIMPLE}
        description={t(
          "memory.pipeline.emptyNoRaw",
          "还没有记忆。开始对话后，系统会自动捕获素材并提炼记忆。",
        )}
      />
    );
  }

  return (
    <Empty
      image={Empty.PRESENTED_IMAGE_SIMPLE}
      description={t("memory.pipeline.emptyTitle", "还没有长期记忆")}
    >
      <div
        style={{
          fontSize: 12,
          color: "var(--fn-text-tertiary, #8c8c8c)",
          maxWidth: 420,
          margin: "0 auto",
          lineHeight: 1.6,
        }}
      >
        {t(
          "memory.pipeline.emptyWithRaw",
          "已记下 {{n}} 条对话记忆，提炼成长期记忆后会显示在这里。",
          { n: rawCount },
        )}
        {pendingCount > 0 ? (
          <>
            {" "}
            {t(
              "memory.pipeline.emptyPendingSuffix",
              "另有 {{n}} 条记忆草稿等你确认。",
              { n: pendingCount },
            )}
          </>
        ) : null}
      </div>
      <ExtractionPanel
        agentId={agentId}
        centered
        onExtracted={handleExtracted}
      />
    </Empty>
  );
}

import { useCallback, useEffect, useRef, useState } from "react";
import { App } from "antd";
import { useTranslation } from "react-i18next";

import {
  memoryDashboardApi,
  type MemoryExtractionStatus,
} from "../../../../api/modules/memoryDashboard";
import { apiErrorMessage } from "../../../../utils/apiError";

const POLL_MS = 2000;

/**
 * Pending distillation for one expert, plus an on-demand run.
 *
 * Polls while a run is in progress and calls ``onSettled`` once it ends, so
 * the page can reload the memories the run produced.
 */
export function useMemoryExtraction(
  agentId: string,
  onSettled?: () => void,
  revision = 0,
) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [status, setStatus] = useState<MemoryExtractionStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [unavailable, setUnavailable] = useState(false);
  const [starting, setStarting] = useState(false);
  const current = useRef(agentId);
  const settled = useRef(onSettled);
  settled.current = onSettled;
  const phase = status?.job?.phase;
  const previousPhase = useRef(phase);

  const load = useCallback(async () => {
    const aid = agentId;
    if (typeof memoryDashboardApi.extractionStatus !== "function") {
      setUnavailable(true);
      setLoading(false);
      return;
    }
    try {
      const next = await memoryDashboardApi.extractionStatus(aid);
      if (current.current !== aid) return;
      setStatus(next);
      setUnavailable(false);
    } catch {
      // Older servers have no such route; the page falls back to the plain hint.
      if (current.current === aid) setUnavailable(true);
    } finally {
      if (current.current === aid) setLoading(false);
    }
  }, [agentId]);

  useEffect(() => {
    current.current = agentId;
    previousPhase.current = undefined;
    setStatus(null);
    setLoading(true);
    void load();
  }, [agentId, load]);

  useEffect(() => {
    if (revision) void load();
  }, [revision, load]);

  useEffect(() => {
    if (phase !== "running") return undefined;
    const timer = window.setTimeout(() => void load(), POLL_MS);
    return () => window.clearTimeout(timer);
  }, [phase, status, load]);

  useEffect(() => {
    if (previousPhase.current === "running" && phase && phase !== "running") {
      settled.current?.();
    }
    previousPhase.current = phase;
  }, [phase]);

  const start = useCallback(async () => {
    const aid = agentId;
    setStarting(true);
    try {
      const next = await memoryDashboardApi.startExtraction(aid);
      if (current.current === aid) setStatus(next);
    } catch (error) {
      message.error(
        apiErrorMessage(
          error,
          t("memory.extraction.startFailed", "没能开始提炼，请稍后再试。"),
          t,
        ),
      );
    } finally {
      setStarting(false);
    }
  }, [agentId, message, t]);

  return { status, loading, unavailable, starting, start, reload: load };
}

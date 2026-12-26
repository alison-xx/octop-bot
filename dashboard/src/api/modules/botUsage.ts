import { request } from "../request";

export type UsageWindow = "today" | "last_7d" | "last_30d" | "all";

export interface BotUsageSummary {
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  model_calls: number;
  turns: number;
  buckets: { key: string; label: string; total_tokens: number }[];
}

export function getBotUsage(agentId: string, window: UsageWindow) {
  const query = new URLSearchParams({
    agent_id: agentId,
    window,
    granularity: "by_model",
  });
  return request<BotUsageSummary>(`/usage/summary?${query}`);
}

/** The signed-in account's usage across all its Bots (default: the last 30 days). */
export function getAccountUsage(
  granularity: "by_agent" | "by_model",
  window: UsageWindow = "last_30d",
) {
  const query = new URLSearchParams({ window, granularity });
  return request<BotUsageSummary>(`/usage/summary?${query}`);
}

export type UsageBucket = "hour" | "day" | "week" | "month";
export type UsageSplit = "agent" | "model" | "source";

export interface UsageTotals {
  input_tokens: number;
  cache_read_tokens: number;
  output_tokens: number;
  total_tokens: number;
  model_calls: number;
  turns: number;
  cache_hit_percent: number;
}

export interface UsageSeries {
  window: string;
  range_start: number;
  range_end: number;
  bucket: UsageBucket;
  split: UsageSplit | null;
  timezone: string;
  totals: UsageTotals;
  /** The same length of time just before this range. */
  previous: UsageTotals;
  /** Split values ranked by tokens. */
  keys: {
    key: string;
    label: string;
    total_tokens: number;
    model_calls: number;
  }[];
  /** Every bucket, empty ones included, oldest first. */
  points: {
    key: string;
    start: number;
    total_tokens: number;
    model_calls: number;
    values: Record<string, number>;
  }[];
}

/** The signed-in account's tokens over time, in the server timezone. */
export function getUsageSeries(options: {
  window: string;
  bucket: UsageBucket;
  split?: UsageSplit;
  agentId?: string | null;
}) {
  const query = new URLSearchParams({
    window: options.window,
    bucket: options.bucket,
  });
  if (options.split) query.set("split", options.split);
  if (options.agentId) query.set("agent_id", options.agentId);
  return request<UsageSeries>(`/usage/series?${query}`);
}

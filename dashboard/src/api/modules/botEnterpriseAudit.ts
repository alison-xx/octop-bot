import { request, requestBlob } from "../request";

export const AUDIT_CATEGORIES = [
  "auth",
  "members",
  "permissions",
  "resource",
  "models",
  "bots",
  "knowledge",
  "connectors",
  "security",
  "bot_action",
  "system",
  "other",
] as const;
export type AuditCategory = (typeof AUDIT_CATEGORIES)[number];

/** One audit row (enterprise instance). */
export interface AuditItem {
  id: number;
  /** Unix seconds. */
  ts: number;
  category: AuditCategory | null;
  /** Username, or _system / _admin. */
  actor: string | null;
  actor_name: string | null;
  /** The actor's main department when the row was written. */
  department_id: string | null;
  department_name: string | null;
  action: string;
  target: string | null;
  /** Action details as written, usually JSON. */
  payload: string | null;
}

export interface AuditPage {
  items: AuditItem[];
  /** Pass as before_id for the next (older) page; null on the last page. */
  next_before_id: number | null;
}

export interface AuditFilters {
  categories?: AuditCategory[];
  actor?: string;
  departmentId?: string;
  since?: number;
  until?: number;
}

/** Query string for the audit list and export; repeated ``category`` keys. */
export function auditQuery(
  filters: AuditFilters,
  extra: Record<string, string | number | undefined> = {},
): string {
  const params = new URLSearchParams();
  for (const category of filters.categories ?? [])
    params.append("category", category);
  if (filters.actor) params.set("actor", filters.actor);
  if (filters.departmentId) params.set("department_id", filters.departmentId);
  if (filters.since !== undefined) params.set("since", String(filters.since));
  if (filters.until !== undefined) params.set("until", String(filters.until));
  for (const [key, value] of Object.entries(extra))
    if (value !== undefined) params.set(key, String(value));
  const text = params.toString();
  return text ? `?${text}` : "";
}

/** Enterprise instance: the audit log (``/api/enterprise/audit``). */
export const enterpriseAuditApi = {
  list: (filters: AuditFilters, beforeId?: number, limit = 50) =>
    request<AuditPage>(
      `/enterprise/audit${auditQuery(filters, { before_id: beforeId, limit })}`,
    ),
  export: (filters: AuditFilters, format: "csv" | "json") =>
    requestBlob(`/enterprise/audit/export${auditQuery(filters, { format })}`),
};

/** Company-wide data switches (enterprise instance). */
export interface EnterpriseSettings {
  /** Record which tools members' Bots call, kept 90 days. */
  action_recording: boolean;
  /** Draw each member's name and account with the time over the chat area. */
  watermark: boolean;
}

export const enterpriseSettingsApi = {
  get: () => request<EnterpriseSettings>("/enterprise/settings"),
  update: (patch: Partial<EnterpriseSettings>) =>
    request<EnterpriseSettings>("/enterprise/settings", {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),
};

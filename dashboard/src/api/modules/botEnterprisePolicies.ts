import { request } from "../request";
import type { AssignmentSubject } from "./botEnterprise";

export type PolicyScope = AssignmentSubject;
export type PolicyValue = boolean | number | string | string[] | null;

/** One policy key the server enforces (enterprise instance). */
export interface PolicyKeyInfo {
  key: string;
  type: "bool" | "int" | "enum" | "list";
  /** The value for members when no scope sets the key. */
  default: PolicyValue;
  /** Narrower scopes may only make the value stricter. */
  ceiling: boolean;
  /** Only the whole company sets this key. */
  org_only: boolean;
  /** Enum keys: every value, strictest first. */
  options: string[];
  minimum: number | null;
  maximum: number | null;
}

export interface PolicyEntry {
  key: string;
  value: PolicyValue;
  locked: boolean;
}

export interface ScopePolicies {
  scope_type: PolicyScope;
  scope_id: string;
  policies: PolicyEntry[];
}

export interface PolicyScopeSummary {
  scope_type: PolicyScope;
  scope_id: string;
  count: number;
}

export interface EffectivePolicy {
  key: string;
  value: PolicyValue;
  /** The scope that decided the value; null for the default. */
  source_type: PolicyScope | null;
  source_id: string | null;
  /** `scope_type:scope_id` of the locked row narrower scopes cannot change. */
  locked_by: string | null;
}

export interface EffectivePolicies {
  user_id: number;
  /** False for the operator's admin accounts, which policies do not bind. */
  applies: boolean;
  policies: EffectivePolicy[];
}

const scopeQuery = (scope: PolicyScope, id: string) =>
  new URLSearchParams({ scope_type: scope, scope_id: id }).toString();

export const enterprisePoliciesApi = {
  catalog: () => request<PolicyKeyInfo[]>("/enterprise/policies/catalog"),
  scopes: () => request<PolicyScopeSummary[]>("/enterprise/policies/scopes"),
  get: (scope: PolicyScope, id: string) =>
    request<ScopePolicies>(`/enterprise/policies?${scopeQuery(scope, id)}`),
  save: (scope: PolicyScope, id: string, policies: PolicyEntry[]) =>
    request<ScopePolicies>(`/enterprise/policies?${scopeQuery(scope, id)}`, {
      method: "PUT",
      body: JSON.stringify({ policies }),
    }),
  effective: (userId: string) =>
    request<EffectivePolicies>(
      `/enterprise/policies/effective/${encodeURIComponent(userId)}`,
    ),
};

export interface MemberComputer {
  agent_id: string;
  bot_name: string;
  user_id: number;
  username: string;
  state: "running" | "paused" | "none";
  spec: string;
  /** Unix seconds; null unless running. */
  running_since: number | null;
}

export interface ComputerBatchResult {
  done: string[];
  failed: string[];
}

export const enterpriseComputersApi = {
  list: () => request<MemberComputer[]>("/enterprise/computers"),
  run: (action: "pause" | "delete", agentIds: string[]) =>
    request<ComputerBatchResult>(`/enterprise/computers/${action}`, {
      method: "POST",
      body: JSON.stringify({ agent_ids: agentIds }),
    }),
};

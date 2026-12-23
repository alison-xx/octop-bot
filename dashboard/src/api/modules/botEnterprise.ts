import { request } from "../request";

/** The signed-in Lynxce account's enterprise standing (Octop Bot cloud). */
export interface EnterpriseDiscovery {
  /** Invite the account to open an enterprise plan. */
  offer: boolean;
  is_enterprise: boolean;
  active: boolean;
  can_manage: boolean;
  organization_name: string | null;
  plan_name: string | null;
  pricing_url: string;
  /** The company's dedicated instance (https origin), when it has one. */
  instance_url?: string | null;
  instance_status?: "active" | "sleeping" | "suspended" | "preparing" | null;
  /** An owner or admin may manage members and quotas here, on the shared cloud. */
  cloud_manage?: boolean;
}

export const botEnterpriseApi = {
  discover: () =>
    request<EnterpriseDiscovery>("/octop-bot/enterprise/discover"),
};

/** A department in the company's Lynxce directory (shared cloud). */
export interface CloudDepartment {
  department_id: string;
  name: string;
  parent_id: string | null;
  member_count: number;
}

/** A member in the company's Lynxce directory (shared cloud). No contact details. */
export interface CloudMember {
  account_id: string;
  name: string | null;
  role: string;
  status: "active" | "suspended";
  department_id: string | null;
}

export interface CloudDirectory {
  organization_name: string | null;
  my_role: string;
  departments: CloudDepartment[];
  members: CloudMember[];
}

export interface CloudSpender {
  account_id: string;
  name: string | null;
  credits: number;
}

/** The company at a glance (shared cloud). */
export interface CloudOverview {
  organization_name: string | null;
  plan_name: string | null;
  /** When the plan's current period ends (ISO). */
  period_end: string | null;
  members_active: number;
  members_suspended: number;
  departments: number;
  /** When this billing period began (ISO). */
  period_start: string | null;
  period_credits: number;
  limited_members: number;
  blocked_members: number;
  /** Members who used at least 80% of their quota; credits is what remains. */
  near_limit: CloudSpender[];
  top_spenders: CloudSpender[];
}

/** Shared cloud: an owner or admin manages the company through Lynxce. */
export const botEnterpriseCloudApi = {
  overview: () =>
    request<CloudOverview>("/octop-bot/enterprise/cloud/overview"),
  directory: () =>
    request<CloudDirectory>("/octop-bot/enterprise/cloud/directory"),
  quota: () =>
    request<EnterpriseQuotaReport>("/octop-bot/enterprise/cloud/quota"),
  setQuota: (accountIds: string[], monthlyCredits: number | null) =>
    request<{ updated: string[]; refused: string[] }>(
      "/octop-bot/enterprise/cloud/quota",
      {
        method: "PUT",
        body: JSON.stringify({
          account_ids: accountIds,
          monthly_credits: monthlyCredits,
        }),
      },
    ),
};

/** A department of the company, as its directory (Lynxce) last reported it. */
export interface EnterpriseDepartment {
  department_id: string;
  name: string;
  parent_id: string | null;
  /** Active members whose main department this is. */
  member_count: number;
  /** The directory no longer lists it (kept so rules naming it stay). */
  disabled?: boolean;
}

/** The signed-in member's place in the company (enterprise instance only). */
export interface MyEnterprise {
  organization_name: string | null;
  department: EnterpriseDepartment | null;
  role: string;
  role_name: string | null;
  employment_status: "active" | "suspended" | "left";
  manages: boolean;
  /** Draw the company watermark over the chat area. */
  watermark?: boolean;
  /** The watermark's name and account; the client adds the time. */
  watermark_label?: string | null;
  /** Company policies as they apply to me, by key; the server enforces them. */
  effective_policies?: Record<
    string,
    boolean | number | string | string[] | null
  >;
  /** Where departments and members come from: Lynxce, or LDAP on a private deployment. */
  directory?: "lynxce" | "ldap";
}

export interface EnterpriseMember {
  id: number;
  username: string;
  display_name: string | null;
  role: string;
  role_name: string | null;
  department_id: string | null;
  employment_status: "active" | "suspended" | "left";
  disabled: boolean;
}

export interface EnterpriseSyncResult {
  organization_name: string | null;
  departments: number;
  members: number;
  /** Members the directory no longer lists or has disabled (LDAP). */
  left?: number;
  disabled_departments?: number;
}

/** Enterprise instance: the company directory (``/api/enterprise``). */
export const enterpriseApi = {
  me: () => request<MyEnterprise>("/enterprise/me"),
  departments: () => request<EnterpriseDepartment[]>("/enterprise/departments"),
  members: () => request<EnterpriseMember[]>("/enterprise/members"),
  /** ``force`` confirms a sync that would mark many members as left (LDAP). */
  sync: (options: { force?: boolean } = {}) =>
    request<EnterpriseSyncResult>(
      options.force
        ? "/enterprise/directory/sync?force=true"
        : "/enterprise/directory/sync",
      { method: "POST" },
    ),
};

export type AssignmentSubject =
  | "org"
  | "department"
  | "group"
  | "role"
  | "user";
export type AssignmentMode = "available" | "default" | "required" | "denied";

/** One distribution rule: who gets a resource, and how. */
export interface AssignmentRule {
  subject_type: AssignmentSubject;
  /** Department or group id, role id or user id; empty for the whole company. */
  subject_id: string;
  mode: AssignmentMode;
  /** Departments: also their sub-departments. */
  include_children: boolean;
}

/** How many active members would get a resource, by mode. */
export interface AssignmentPreview {
  total: number;
  open: number;
  hidden: number;
  available: number;
  default: number;
  required: number;
}

export interface EnterpriseModel {
  /** provider/model, the key its rules use. */
  key: string;
  provider_name: string;
  model: string;
  name: string;
  rules: AssignmentRule[];
}

/** Enterprise instance: distribution rules (``/api/enterprise/assignments``). */
export type LockablePart = "persona" | "skills";

export interface EnterpriseExpert {
  /** published_expert_id, the key its rules use. */
  id: string;
  name: string;
  description: string;
  version: number;
  locked_fields: LockablePart[];
  rules: AssignmentRule[];
  /** Members' Bots made from it that still exist. */
  installed: number;
  /** Of those, how many carry the current version. */
  current: number;
}

export type KnowledgePermission = "edit" | "manage";
export type MemberFileAccess = "download" | "cite_only";

export interface KnowledgeGrant {
  subject_type: AssignmentSubject;
  subject_id: string;
  permission: KnowledgePermission;
}

export interface EnterpriseKnowledgeBase {
  id: string;
  name: string;
  description: string;
  owner_user_id: number;
  doc_count: number;
  member_file_access: MemberFileAccess;
  /** Who reads it: its distribution rules. */
  rules: AssignmentRule[];
  /** Who may also edit or manage it. */
  grants: KnowledgeGrant[];
}

/** A company connector. Its credentials never leave the instance. */
export interface EnterpriseConnector {
  instance_id: string;
  kind: string;
  display_name: string;
  status: "active" | "disabled" | string;
  has_credentials: boolean;
  /** Re-authorizes it on their own connector page. */
  maintainer_user_id: number;
  maintainer_name: string | null;
  /** Who gets it; nobody without an available, default or required rule. */
  rules: AssignmentRule[];
}

export interface AdoptableConnector {
  instance_id: string;
  kind: string;
  display_name: string;
  status: string;
  has_credentials: boolean;
}

export const enterpriseConnectorsApi = {
  list: () =>
    request<{ connectors: EnterpriseConnector[]; mine: AdoptableConnector[] }>(
      "/enterprise/connectors",
    ),
  adopt: (instanceId: string) =>
    request<EnterpriseConnector>("/enterprise/connectors", {
      method: "POST",
      body: JSON.stringify({ instance_id: instanceId }),
    }),
  setRules: (instanceId: string, rules: AssignmentRule[]) =>
    request<EnterpriseConnector>(
      `/enterprise/connectors/${encodeURIComponent(instanceId)}/rules`,
      { method: "PUT", body: JSON.stringify({ rules }) },
    ),
  setEnabled: (instanceId: string, enabled: boolean) =>
    request<EnterpriseConnector>(
      `/enterprise/connectors/${encodeURIComponent(instanceId)}`,
      { method: "PATCH", body: JSON.stringify({ enabled }) },
    ),
  release: (instanceId: string) =>
    request<EnterpriseConnector>(
      `/enterprise/connectors/${encodeURIComponent(instanceId)}`,
      { method: "DELETE" },
    ),
};

export const enterpriseDistributionApi = {
  models: () => request<EnterpriseModel[]>("/enterprise/models"),
  knowledge: () => request<EnterpriseKnowledgeBase[]>("/enterprise/knowledge"),
  setKnowledgeGrants: (kbId: string, grants: KnowledgeGrant[]) =>
    request<EnterpriseKnowledgeBase>(
      `/enterprise/knowledge/${encodeURIComponent(kbId)}/grants`,
      { method: "PUT", body: JSON.stringify({ grants }) },
    ),
  setKnowledgeFileAccess: (kbId: string, access: MemberFileAccess) =>
    request<EnterpriseKnowledgeBase>(
      `/enterprise/knowledge/${encodeURIComponent(kbId)}/file-access`,
      { method: "PUT", body: JSON.stringify({ member_file_access: access }) },
    ),
  experts: () => request<EnterpriseExpert[]>("/enterprise/experts"),
  setLocks: (expertId: string, locked: LockablePart[]) =>
    request<EnterpriseExpert>(
      `/enterprise/experts/${encodeURIComponent(expertId)}/locks`,
      { method: "PUT", body: JSON.stringify({ locked_fields: locked }) },
    ),
  push: (expertId: string) =>
    request<{ updated: number; installed: number }>(
      `/enterprise/experts/${encodeURIComponent(expertId)}/push`,
      { method: "POST" },
    ),
  save: (resourceType: string, resourceKey: string, rules: AssignmentRule[]) =>
    request<AssignmentRule[]>("/enterprise/assignments", {
      method: "PUT",
      body: JSON.stringify({
        resource_type: resourceType,
        resource_key: resourceKey,
        rules,
      }),
    }),
  preview: (resourceType: string, rules: AssignmentRule[]) =>
    request<AssignmentPreview>("/enterprise/assignments/preview", {
      method: "POST",
      body: JSON.stringify({ resource_type: resourceType, rules }),
    }),
};

export type UsageGroupBy = "member" | "department" | "bot" | "model";

export interface EnterpriseUsageGroup {
  /** Member id, department id, Bot id or model; null for usage without one. */
  key: string | null;
  name: string | null;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  model_calls: number;
  chat_turns: number;
  members: number;
}

export interface EnterpriseUsageReport {
  group_by: UsageGroupBy;
  start: number;
  end: number;
  groups: EnterpriseUsageGroup[];
}

export interface EnterpriseMemberQuota {
  /** The member's Lynxce account; quotas are set by it. */
  account_id: string;
  user_id: number | null;
  name: string | null;
  department_id: string | null;
  /** Lynxce role: owner, admin or member. Owners have no quota. */
  role: string;
  /** null shares the company credits; 0 blocks the member. */
  monthly_credits: number | null;
  used_credits: number;
  period_credits: number;
  calls: number;
}

export interface EnterpriseQuotaReport {
  period_start: string | null;
  members: EnterpriseMemberQuota[];
}

export interface MyEnterpriseQuota {
  limited: boolean;
  monthly_credits: number | null;
  used_credits: number | null;
  remaining_credits: number | null;
}

export type PreviewSource = "rules" | "open" | "not_named" | "unassigned";

export interface MemberPreviewItem {
  key: string;
  name: string;
  visible: boolean;
  mode: AssignmentMode | null;
  source: PreviewSource;
  rules: AssignmentRule[];
  knowledge_permission: KnowledgePermission | null;
}

export interface MemberPreview {
  member: {
    user_id: number;
    username: string;
    display_name: string | null;
    role: string | null;
    department_id: string | null;
    group_ids: string[];
  };
  default_model: string | null;
  models: MemberPreviewItem[];
  bots: MemberPreviewItem[];
  knowledge: MemberPreviewItem[];
  /** Company connectors (names and rules only). */
  connectors: MemberPreviewItem[];
}

export const enterpriseUsageApi = {
  usage: (groupBy: UsageGroupBy, window: string) =>
    request<EnterpriseUsageReport>(
      `/enterprise/usage?group_by=${groupBy}&window=${encodeURIComponent(
        window,
      )}`,
    ),
  quota: () => request<EnterpriseQuotaReport>("/enterprise/quota"),
  setQuota: (accountIds: string[], monthlyCredits: number | null) =>
    request<{ updated: string[]; refused: string[] }>("/enterprise/quota", {
      method: "PUT",
      body: JSON.stringify({
        account_ids: accountIds,
        monthly_credits: monthlyCredits,
      }),
    }),
  myQuota: () => request<MyEnterpriseQuota>("/enterprise/me/quota"),
  preview: (userId: number) =>
    request<MemberPreview>(`/enterprise/preview/${userId}`),
};

/** A team secret: its name only. The value is write-only. */
export interface TeamSecret {
  name: string;
  /** Unix seconds. */
  updated_at: number;
}

export const enterpriseSecretsApi = {
  list: () => request<TeamSecret[]>("/enterprise/secrets"),
  set: (name: string, value: string) =>
    request<TeamSecret>(`/enterprise/secrets/${encodeURIComponent(name)}`, {
      method: "PUT",
      body: JSON.stringify({ value }),
    }),
  remove: (name: string) =>
    request<void>(`/enterprise/secrets/${encodeURIComponent(name)}`, {
      method: "DELETE",
    }),
};

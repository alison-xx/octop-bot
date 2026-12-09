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
}

export const botEnterpriseApi = {
  discover: () =>
    request<EnterpriseDiscovery>("/octop-bot/enterprise/discover"),
};

/** A department of the company, as its directory (Lynxce) last reported it. */
export interface EnterpriseDepartment {
  department_id: string;
  name: string;
  parent_id: string | null;
  /** Active members whose main department this is. */
  member_count: number;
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
}

/** Enterprise instance: the company directory (``/api/enterprise``). */
export const enterpriseApi = {
  me: () => request<MyEnterprise>("/enterprise/me"),
  departments: () => request<EnterpriseDepartment[]>("/enterprise/departments"),
  members: () => request<EnterpriseMember[]>("/enterprise/members"),
  sync: () =>
    request<EnterpriseSyncResult>("/enterprise/directory/sync", {
      method: "POST",
    }),
};

export type AssignmentSubject =
  "org" | "department" | "group" | "role" | "user";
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

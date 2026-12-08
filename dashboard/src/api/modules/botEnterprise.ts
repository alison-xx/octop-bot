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

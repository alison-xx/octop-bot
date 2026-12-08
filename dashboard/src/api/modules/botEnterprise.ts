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

import { request } from "../request";

/** An invite link of a company whose directory is this instance (not Lynxce). */
export interface JoinLink {
  id: number;
  code: string;
  /** The page a new member opens: <origin>/join?code=… */
  url: string;
  note: string | null;
  created_at: number;
  expires_at: number;
  status: "active" | "expired" | "disabled";
  use_count: number;
  max_uses: number | null;
  require_approval: boolean;
  department_id: string | null;
  role: string | null;
  role_name: string | null;
}

export interface JoinLinkCreate {
  require_approval?: boolean;
  department_id?: string | null;
  role?: string | null;
  expires_in_days?: number;
  max_uses?: number;
  note?: string | null;
}

/** An account created from a link that needs approval, still waiting. */
export interface JoinRequest {
  user_id: number;
  username: string;
  display_name: string | null;
  email: string | null;
  department_id: string | null;
  role: string;
  role_name: string | null;
  created_at: number;
}

export const enterpriseJoinApi = {
  links: () => request<JoinLink[]>("/enterprise/invites"),
  create: (body: JoinLinkCreate) =>
    request<JoinLink>("/enterprise/invites", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  disable: (id: number) =>
    request<JoinLink>(`/enterprise/invites/${id}/disable`, { method: "POST" }),
  requests: () => request<JoinRequest[]>("/enterprise/join-requests"),
  approve: (userId: number) =>
    request<JoinRequest>(`/enterprise/join-requests/${userId}/approve`, {
      method: "POST",
    }),
  reject: (userId: number) =>
    request<void>(`/enterprise/join-requests/${userId}/reject`, {
      method: "POST",
    }),
};

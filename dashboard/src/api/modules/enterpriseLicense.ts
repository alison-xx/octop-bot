import { request } from "../request";

/** `GET /api/enterprise/license`: a private enterprise deployment's license. */
export interface EnterpriseLicense {
  state: "unlicensed" | "invalid" | "valid" | "grace" | "expired";
  seat_limit: number;
  seats_used: number;
  grace_days: number;
  customer: string | null;
  license_id: string | null;
  kind: "subscription" | "perpetual" | "trial" | null;
  issued_at: number | null;
  expires_at: number | null;
  grace_ends_at: number | null;
}

export const enterpriseLicenseApi = {
  get: () => request<EnterpriseLicense>("/enterprise/license"),
  install: (license: string) =>
    request<EnterpriseLicense>("/enterprise/license", {
      method: "PUT",
      body: JSON.stringify({ license }),
    }),
};

import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import SettingsEnterpriseCloud from "./SettingsEnterpriseCloud";

vi.mock("../../../api/modules/botEnterprise", () => ({
  botEnterpriseCloudApi: {
    directory: () =>
      Promise.resolve({
        organization_name: "Acme",
        my_role: "admin",
        departments: [
          {
            department_id: "d-1",
            name: "总部",
            parent_id: null,
            member_count: 1,
          },
        ],
        members: [
          {
            account_id: "u-ann",
            name: "Ann",
            role: "owner",
            status: "active",
            department_id: "d-1",
          },
        ],
      }),
    quota: () => Promise.resolve({ period_start: null, members: [] }),
    setQuota: vi.fn(),
  },
  enterpriseUsageApi: {},
}));
vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t, i18n: { language: "en" } }) };
});

describe("SettingsEnterpriseCloud", () => {
  it("lists the company's departments and members", async () => {
    render(<SettingsEnterpriseCloud />);
    expect(await screen.findByText("Ann")).toBeTruthy();
    expect(screen.getAllByText("总部").length).toBeGreaterThan(0);
  });
});

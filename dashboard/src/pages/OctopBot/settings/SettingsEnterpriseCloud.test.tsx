import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import SettingsEnterpriseCloud from "./SettingsEnterpriseCloud";

vi.mock("../../../api/modules/botEnterprise", () => ({
  botEnterpriseCloudApi: {
    overview: () =>
      Promise.resolve({
        organization_name: "Acme",
        plan_name: "Yearly",
        period_end: null,
        members_active: 3,
        members_suspended: 0,
        departments: 1,
        period_start: null,
        period_credits: 42,
        limited_members: 1,
        blocked_members: 0,
        near_limit: [{ account_id: "u-bo", name: "Bo", credits: 5 }],
        top_spenders: [{ account_id: "u-ann", name: "Ann", credits: 37 }],
      }),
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
  it("opens on the company overview", async () => {
    render(<SettingsEnterpriseCloud />);
    expect(await screen.findByText("Bo")).toBeTruthy();
    expect(screen.getByText("Ann")).toBeTruthy();
    expect(screen.getByText("3")).toBeTruthy();
  });

  it("lists the company's departments and members", async () => {
    render(<SettingsEnterpriseCloud />);
    fireEvent.click(
      await screen.findByText("botSettings.enterprise.cloud.stats.members"),
    );
    expect(await screen.findByText("Ann")).toBeTruthy();
    expect(screen.getAllByText("总部").length).toBeGreaterThan(0);
  });
});

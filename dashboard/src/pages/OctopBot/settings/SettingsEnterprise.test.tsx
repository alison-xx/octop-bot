import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  enterpriseApi,
  type EnterpriseDiscovery,
} from "../../../api/modules/botEnterprise";
import SettingsEnterprise from "./SettingsEnterprise";

const state = vi.hoisted(() => ({
  value: undefined as EnterpriseDiscovery | null | undefined,
}));
vi.mock("../useEnterpriseDiscovery", () => ({
  useEnterpriseDiscovery: () => state.value,
}));
vi.mock("./SettingsEnterpriseLicense", () => ({
  default: () => <p>license-card</p>,
}));
vi.mock("react-i18next", () => {
  const t = (key: string, data?: Record<string, string>) =>
    key + (data ? ":" + Object.values(data).join("|") : "");
  return { useTranslation: () => ({ t, i18n: { language: "en" } }) };
});

const PRICING = "https://octop-bot.lynxce.cn/pricing.html#enterprise";

function discovery(over: Partial<EnterpriseDiscovery>): EnterpriseDiscovery {
  return {
    offer: true,
    is_enterprise: false,
    active: false,
    can_manage: false,
    organization_name: null,
    plan_name: null,
    pricing_url: PRICING,
    ...over,
  };
}

describe("SettingsEnterprise", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("invites a personal account to the enterprise plans", () => {
    state.value = discovery({});
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    render(<SettingsEnterprise mode="offer" />);
    expect(
      screen.getByText("botSettings.enterprise.benefits.configure.title"),
    ).toBeTruthy();
    expect(screen.queryByText(/botSettings.enterprise.inactive/)).toBeNull();
    fireEvent.click(screen.getByText("botSettings.enterprise.viewPlans"));
    expect(open).toHaveBeenCalledWith(
      "https://octop-bot.lynxce.cn/pricing.html?from=web#enterprise",
      "_blank",
      "noopener,noreferrer",
    );
  });

  it("tells a lapsed enterprise's admin to renew", () => {
    state.value = discovery({
      is_enterprise: true,
      can_manage: true,
      organization_name: "Acme",
    });
    render(<SettingsEnterprise mode="offer" />);
    expect(
      screen.getByText("botSettings.enterprise.inactive:Acme"),
    ).toBeTruthy();
    expect(
      screen.getByText("botSettings.enterprise.inactiveManager"),
    ).toBeTruthy();
  });

  it("shows an active plan without the offer", () => {
    state.value = discovery({
      offer: false,
      is_enterprise: true,
      active: true,
      organization_name: "Acme",
      plan_name: "Business",
    });
    render(<SettingsEnterprise mode="offer" />);
    expect(
      screen.getByText("botSettings.enterprise.active:Acme|Business"),
    ).toBeTruthy();
    expect(screen.queryByText("botSettings.enterprise.viewPlans")).toBeNull();
  });

  it("shows the company directory on a company's own instance", async () => {
    state.value = discovery({});
    vi.spyOn(enterpriseApi, "me").mockResolvedValue({
      organization_name: "Acme",
      department: null,
      role: "org_admin",
      role_name: null,
      employment_status: "active",
      manages: true,
    });
    vi.spyOn(enterpriseApi, "departments").mockResolvedValue([]);
    vi.spyOn(enterpriseApi, "members").mockResolvedValue([]);
    render(<SettingsEnterprise mode="manage" />);
    expect(await screen.findByText("Acme")).toBeTruthy();
    expect(screen.queryByText("botSettings.enterprise.viewPlans")).toBeNull();
  });

  it("adds the license tab only on a private deployment", async () => {
    state.value = discovery({});
    vi.spyOn(enterpriseApi, "me").mockResolvedValue({
      organization_name: "Acme",
      department: null,
      role: "org_admin",
      role_name: null,
      employment_status: "active",
      manages: true,
    });
    vi.spyOn(enterpriseApi, "departments").mockResolvedValue([]);
    vi.spyOn(enterpriseApi, "members").mockResolvedValue([]);
    const { unmount } = render(<SettingsEnterprise mode="manage" />);
    expect(
      screen.queryByText("botSettings.enterprise.tabs.license"),
    ).toBeNull();
    unmount();
    render(<SettingsEnterprise mode="manage" license />);
    fireEvent.click(screen.getByText("botSettings.enterprise.tabs.license"));
    expect(await screen.findByText("license-card")).toBeTruthy();
  });
});

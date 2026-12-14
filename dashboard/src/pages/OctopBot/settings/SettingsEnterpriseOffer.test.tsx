import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { EnterpriseDiscovery } from "../../../api/modules/botEnterprise";
import SettingsEnterpriseOffer from "./SettingsEnterpriseOffer";

const state = vi.hoisted(() => ({ discovery: null as unknown }));
vi.mock("../useEnterpriseDiscovery", () => ({
  useEnterpriseDiscovery: () => state.discovery,
}));
vi.mock("./SettingsEnterpriseCloud", () => ({
  default: () => <div>cloud-manage</div>,
}));
vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t, i18n: { language: "en" } }) };
});

const base: EnterpriseDiscovery = {
  offer: false,
  is_enterprise: true,
  active: true,
  can_manage: false,
  organization_name: "Acme",
  plan_name: "Standard",
  pricing_url: "https://octop-bot.lynxce.cn/pricing.html#enterprise",
};

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("SettingsEnterpriseOffer", () => {
  it("opens the company's instance when it is ready", () => {
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    state.discovery = {
      ...base,
      instance_url: "https://acme.bot.lynxce.cn",
      instance_status: "sleeping",
    };
    render(<SettingsEnterpriseOffer />);
    expect(
      screen.getByText("botSettings.enterprise.instance.sleeping"),
    ).toBeTruthy();
    expect(screen.queryByText("botSettings.enterprise.activeHint")).toBeNull();
    fireEvent.click(screen.getByText("botSettings.enterprise.instance.open"));
    expect(open).toHaveBeenCalledWith(
      "https://acme.bot.lynxce.cn",
      "_blank",
      "noopener,noreferrer",
    );
  });

  it("explains a paused space without a way in", () => {
    state.discovery = {
      ...base,
      instance_url: "https://acme.bot.lynxce.cn",
      instance_status: "suspended",
    };
    render(<SettingsEnterpriseOffer />);
    expect(
      screen.getByText("botSettings.enterprise.instance.suspended"),
    ).toBeTruthy();
    expect(
      screen.queryByText("botSettings.enterprise.instance.open"),
    ).toBeNull();
  });

  it("keeps the preparing hint while there is no instance", () => {
    state.discovery = { ...base };
    render(<SettingsEnterpriseOffer />);
    expect(screen.getByText("botSettings.enterprise.activeHint")).toBeTruthy();
    expect(
      screen.queryByText("botSettings.enterprise.instance.open"),
    ).toBeNull();
  });

  it("lets a manager manage the company here when there is no instance", () => {
    state.discovery = { ...base, can_manage: true, cloud_manage: true };
    render(<SettingsEnterpriseOffer />);
    expect(screen.getByText("cloud-manage")).toBeTruthy();
    expect(screen.queryByText("botSettings.enterprise.activeHint")).toBeNull();
  });
});

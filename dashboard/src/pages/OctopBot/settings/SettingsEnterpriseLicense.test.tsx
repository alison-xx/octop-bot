import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  enterpriseLicenseApi,
  type EnterpriseLicense,
} from "../../../api/modules/enterpriseLicense";
import SettingsEnterpriseLicense from "./SettingsEnterpriseLicense";

vi.mock("react-i18next", () => {
  const t = (key: string, data?: Record<string, unknown>) =>
    key + (data ? ":" + Object.values(data).join("|") : "");
  return { useTranslation: () => ({ t, i18n: { language: "en" } }) };
});
vi.mock("../../../hooks/useServerTimezone", () => ({
  useServerTimezone: () => "Asia/Shanghai",
}));

const unlicensed: EnterpriseLicense = {
  state: "unlicensed",
  seat_limit: 3,
  seats_used: 3,
  grace_days: 30,
  customer: null,
  license_id: null,
  kind: null,
  issued_at: null,
  expires_at: null,
  grace_ends_at: null,
};

describe("SettingsEnterpriseLicense", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("shows seat use and installs a pasted license", async () => {
    vi.spyOn(enterpriseLicenseApi, "get").mockResolvedValue(unlicensed);
    const install = vi
      .spyOn(enterpriseLicenseApi, "install")
      .mockResolvedValue({
        ...unlicensed,
        state: "valid",
        seat_limit: 200,
        customer: "Acme",
        kind: "perpetual",
      });
    render(<SettingsEnterpriseLicense />);
    expect(
      await screen.findByText(
        "botSettings.enterprise.license.state.unlicensed:",
      ),
    ).toBeTruthy();
    expect(screen.getByText(/license\.seatsFull/)).toBeTruthy();
    fireEvent.change(screen.getByRole("textbox"), {
      target: { value: " OCTOPLIC1.a.b " },
    });
    fireEvent.click(
      screen.getByRole("button", {
        name: "botSettings.enterprise.license.install",
      }),
    );
    expect(
      await screen.findByText(
        "botSettings.enterprise.license.state.valid:Acme",
      ),
    ).toBeTruthy();
    expect(install).toHaveBeenCalledWith(" OCTOPLIC1.a.b ");
    expect(
      screen.getByText("botSettings.enterprise.license.perpetual"),
    ).toBeTruthy();
  });
});

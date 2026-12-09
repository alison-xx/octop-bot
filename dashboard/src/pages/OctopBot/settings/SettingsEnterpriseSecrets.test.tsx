import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { enterpriseSecretsApi } from "../../../api/modules/botEnterprise";
import SettingsEnterpriseSecrets from "./SettingsEnterpriseSecrets";

vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t, i18n: { language: "en" } }) };
});

vi.mock("../../../hooks/useServerTimezone", () => ({
  useServerTimezone: () => "UTC",
}));

const K = "botSettings.enterprise.secrets";

describe("SettingsEnterpriseSecrets", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("lists names only and saves a new value", async () => {
    const list = vi
      .spyOn(enterpriseSecretsApi, "list")
      .mockResolvedValueOnce([
        { name: "CRM_API_KEY", updated_at: 1_700_000_000 },
      ])
      .mockResolvedValue([
        { name: "CRM_API_KEY", updated_at: 1_700_000_000 },
        { name: "ERP_TOKEN", updated_at: 1_700_000_100 },
      ]);
    const set = vi
      .spyOn(enterpriseSecretsApi, "set")
      .mockResolvedValue({ name: "ERP_TOKEN", updated_at: 1_700_000_100 });

    render(<SettingsEnterpriseSecrets />);
    expect(await screen.findByText("CRM_API_KEY")).toBeTruthy();

    fireEvent.change(screen.getByLabelText(`${K}.name`), {
      target: { value: "erp_token" },
    });
    fireEvent.change(screen.getByLabelText(`${K}.value`), {
      target: { value: "s3cret-value" },
    });
    fireEvent.click(screen.getByRole("button", { name: `${K}.save` }));

    await waitFor(() =>
      expect(set).toHaveBeenCalledWith("ERP_TOKEN", "s3cret-value"),
    );
    expect(await screen.findByText("ERP_TOKEN")).toBeTruthy();
    expect(list).toHaveBeenCalledTimes(2);
    expect(screen.queryByText("s3cret-value")).toBeNull();
  });

  it("shows the empty state", async () => {
    vi.spyOn(enterpriseSecretsApi, "list").mockResolvedValue([]);
    render(<SettingsEnterpriseSecrets />);
    expect(await screen.findByText(`${K}.none`)).toBeTruthy();
  });
});

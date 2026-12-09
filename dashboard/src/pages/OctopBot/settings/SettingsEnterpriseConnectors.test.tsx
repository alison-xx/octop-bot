import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  enterpriseConnectorsApi,
  type EnterpriseConnector,
} from "../../../api/modules/botEnterprise";
import SettingsEnterpriseConnectors from "./SettingsEnterpriseConnectors";

vi.mock("react-i18next", () => {
  const t = (key: string, data?: Record<string, unknown>) =>
    key + (data ? ":" + Object.values(data).join("|") : "");
  return { useTranslation: () => ({ t, i18n: { language: "en" } }) };
});

const CRM: EnterpriseConnector = {
  instance_id: "C1",
  kind: "tencent-docs",
  display_name: "Company docs",
  status: "active",
  has_credentials: true,
  maintainer_user_id: 2,
  maintainer_name: "Ops",
  rules: [],
};

describe("SettingsEnterpriseConnectors", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("says a connector with no rule reaches nobody, and pauses it", async () => {
    vi.spyOn(enterpriseConnectorsApi, "list").mockResolvedValue({
      connectors: [CRM],
      mine: [],
    });
    const setEnabled = vi
      .spyOn(enterpriseConnectorsApi, "setEnabled")
      .mockResolvedValue({ ...CRM, status: "disabled" });

    render(<SettingsEnterpriseConnectors />);
    expect(await screen.findByText("Company docs")).toBeTruthy();
    expect(
      screen.getByText(/botSettings.enterprise.connectors.nobody/),
    ).toBeTruthy();
    expect(
      screen.getByText("botSettings.enterprise.connectors.noneOfMine"),
    ).toBeTruthy();

    fireEvent.click(
      screen.getByLabelText("botSettings.enterprise.connectors.enabled"),
    );
    await waitFor(() => expect(setEnabled).toHaveBeenCalledWith("C1", false));
  });
});

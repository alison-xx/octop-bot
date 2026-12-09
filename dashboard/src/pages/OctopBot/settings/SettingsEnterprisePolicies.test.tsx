import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { enterpriseApi } from "../../../api/modules/botEnterprise";
import {
  enterprisePoliciesApi,
  type PolicyKeyInfo,
} from "../../../api/modules/botEnterprisePolicies";
import { userGroupsApi } from "../../../api/modules/userGroups";
import SettingsEnterprisePolicies from "./SettingsEnterprisePolicies";

vi.mock("react-i18next", () => {
  const t = (key: string, data?: Record<string, unknown>) =>
    key + (data ? ":" + Object.values(data).join("|") : "");
  return { useTranslation: () => ({ t, i18n: { language: "en" } }) };
});

const CATALOG: PolicyKeyInfo[] = [
  {
    key: "bots.self_create",
    type: "bool",
    default: true,
    ceiling: true,
    org_only: false,
    options: [],
    minimum: null,
    maximum: null,
  },
  {
    key: "data.watermark",
    type: "bool",
    default: false,
    ceiling: false,
    org_only: true,
    options: [],
    minimum: null,
    maximum: null,
  },
];

describe("SettingsEnterprisePolicies", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(enterpriseApi, "departments").mockResolvedValue([]);
    vi.spyOn(enterpriseApi, "members").mockResolvedValue([]);
    vi.spyOn(userGroupsApi, "list").mockResolvedValue([]);
    vi.spyOn(enterprisePoliciesApi, "catalog").mockResolvedValue(CATALOG);
  });

  it("sets a company-wide policy and saves only the keys set here", async () => {
    vi.spyOn(enterprisePoliciesApi, "get").mockResolvedValue({
      scope_type: "org",
      scope_id: "",
      policies: [{ key: "data.watermark", value: true, locked: false }],
    });
    const save = vi
      .spyOn(enterprisePoliciesApi, "save")
      .mockResolvedValue({ scope_type: "org", scope_id: "", policies: [] });

    render(<SettingsEnterprisePolicies />);
    expect(
      await screen.findByText(
        "botSettings.enterprise.policies.keys.bots_self_create.title",
      ),
    ).toBeTruthy();
    await waitFor(() =>
      expect(
        screen.getAllByLabelText(
          "botSettings.enterprise.policies.keys.data_watermark.title",
        ).length,
      ).toBe(1),
    );

    const setHere = screen.getAllByText(
      "botSettings.enterprise.policies.setHere",
    );
    fireEvent.click(setHere[0]);
    fireEvent.click(
      screen.getByLabelText(
        "botSettings.enterprise.policies.keys.bots_self_create.title",
      ),
    );
    fireEvent.click(screen.getByText("botSettings.enterprise.policies.save"));
    await waitFor(() =>
      expect(save).toHaveBeenCalledWith("org", "", [
        { key: "bots.self_create", value: false, locked: false },
        { key: "data.watermark", value: true, locked: false },
      ]),
    );
  });
});

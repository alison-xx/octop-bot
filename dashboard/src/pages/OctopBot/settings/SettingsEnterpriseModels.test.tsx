import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  enterpriseApi,
  enterpriseDistributionApi,
  type AssignmentRule,
} from "../../../api/modules/botEnterprise";
import { userGroupsApi } from "../../../api/modules/userGroups";
import { rulesComplete } from "./EnterpriseRulesEditor";
import SettingsEnterpriseModels, {
  ruleSummary,
} from "./SettingsEnterpriseModels";

vi.mock("react-i18next", () => {
  const t = (key: string, data?: Record<string, unknown>) =>
    key + (data ? ":" + Object.values(data).join("|") : "");
  return { useTranslation: () => ({ t, i18n: { language: "en" } }) };
});

const t = (key: string, data?: Record<string, unknown>) =>
  key + (data ? ":" + Object.values(data).join("|") : "");

const SALES: AssignmentRule = {
  subject_type: "department",
  subject_id: "d1",
  mode: "default",
  include_children: true,
};

describe("SettingsEnterpriseModels", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(enterpriseApi, "departments").mockResolvedValue([
      { department_id: "d1", name: "Sales", parent_id: null, member_count: 2 },
    ]);
    vi.spyOn(enterpriseApi, "members").mockResolvedValue([]);
    vi.spyOn(userGroupsApi, "list").mockResolvedValue([]);
  });

  it("summarizes each model's rules", () => {
    expect(ruleSummary([], t)).toBe("botSettings.enterprise.models.open");
    expect(ruleSummary([SALES], t)).toBe(
      "botSettings.enterprise.models.rules:1 · botSettings.enterprise.models.pushed.default",
    );
    expect(rulesComplete([{ ...SALES, subject_id: "" }])).toBe(false);
    expect(
      rulesComplete([{ ...SALES, subject_type: "org", subject_id: "" }]),
    ).toBe(true);
  });

  it("edits who may use a model and previews whom it reaches", async () => {
    vi.spyOn(enterpriseDistributionApi, "models").mockResolvedValue([
      {
        key: "acme/fast",
        provider_name: "acme",
        model: "fast",
        name: "Fast",
        rules: [SALES],
      },
    ]);
    const preview = vi
      .spyOn(enterpriseDistributionApi, "preview")
      .mockResolvedValue({
        total: 5,
        open: 0,
        hidden: 3,
        available: 0,
        default: 2,
        required: 0,
      });
    const save = vi
      .spyOn(enterpriseDistributionApi, "save")
      .mockResolvedValue([SALES]);

    render(<SettingsEnterpriseModels />);
    expect(await screen.findByText("Fast")).toBeTruthy();
    fireEvent.click(screen.getByText("botSettings.enterprise.models.edit"));

    expect(
      await screen.findByText("botSettings.enterprise.rules.preview:2|5"),
    ).toBeTruthy();
    expect(preview).toHaveBeenCalledWith("model", [SALES]);

    fireEvent.click(screen.getByText("botSettings.enterprise.rules.save"));
    await waitFor(() =>
      expect(save).toHaveBeenCalledWith("model", "acme/fast", [SALES]),
    );
  });
});

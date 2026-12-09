import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  enterpriseDistributionApi,
  type EnterpriseKnowledgeBase,
} from "../../../api/modules/botEnterprise";
import SettingsEnterpriseKnowledge from "./SettingsEnterpriseKnowledge";

vi.mock("react-i18next", () => {
  const t = (key: string, data?: Record<string, unknown>) =>
    key + (data ? ":" + Object.values(data).join("|") : "");
  return { useTranslation: () => ({ t, i18n: { language: "en" } }) };
});

const HANDBOOK: EnterpriseKnowledgeBase = {
  id: "K1",
  name: "Handbook",
  description: "",
  owner_user_id: 2,
  doc_count: 4,
  member_file_access: "download",
  rules: [],
  grants: [{ subject_type: "user", subject_id: "3", permission: "edit" }],
};

describe("SettingsEnterpriseKnowledge", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("lists company bases and switches one to cite only", async () => {
    vi.spyOn(enterpriseDistributionApi, "knowledge").mockResolvedValue([
      HANDBOOK,
    ]);
    const setAccess = vi
      .spyOn(enterpriseDistributionApi, "setKnowledgeFileAccess")
      .mockResolvedValue({ ...HANDBOOK, member_file_access: "cite_only" });

    render(<SettingsEnterpriseKnowledge />);
    expect(await screen.findByText("Handbook")).toBeTruthy();
    expect(
      screen.getByText(/botSettings.enterprise.knowledge.editors:1/),
    ).toBeTruthy();

    fireEvent.click(
      screen.getByLabelText("botSettings.enterprise.knowledge.citeOnly"),
    );
    await waitFor(() =>
      expect(setAccess).toHaveBeenCalledWith("K1", "cite_only"),
    );
  });
});

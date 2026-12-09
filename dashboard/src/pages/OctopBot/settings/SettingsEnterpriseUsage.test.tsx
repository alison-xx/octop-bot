import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  enterpriseUsageApi,
  type EnterpriseMemberQuota,
  type MemberPreviewItem,
} from "../../../api/modules/botEnterprise";
import { previewReason } from "./EnterpriseMemberPreview";
import SettingsEnterpriseUsage, { quotaLine } from "./SettingsEnterpriseUsage";

vi.mock("react-i18next", () => {
  const t = (key: string, data?: Record<string, unknown>) =>
    key + (data ? ":" + Object.values(data).join("|") : "");
  return { useTranslation: () => ({ t, i18n: { language: "en" } }) };
});

vi.mock("../../../hooks/useCurrentUser", () => ({
  useCurrentUser: () => null,
}));

const t = (key: string, data?: Record<string, unknown>) =>
  key + (data ? ":" + Object.values(data).join("|") : "");

const MEMBER: EnterpriseMemberQuota = {
  account_id: "lx-sales-account",
  user_id: 7,
  name: "Sally",
  department_id: null,
  role: "member",
  monthly_credits: 1000,
  used_credits: 320.5,
  period_credits: 320.5,
  calls: 3,
};

describe("SettingsEnterpriseUsage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(enterpriseUsageApi, "usage").mockResolvedValue({
      group_by: "member",
      start: 0,
      end: 1,
      groups: [
        {
          key: "7",
          name: "Sally",
          input_tokens: 10,
          output_tokens: 5,
          total_tokens: 1500,
          model_calls: 2,
          chat_turns: 1,
          members: 1,
        },
      ],
    });
  });

  it("describes each member's quota", () => {
    expect(quotaLine(MEMBER, t, "en")).toBe(
      "botSettings.enterprise.quota.used:320.5|1,000",
    );
    expect(quotaLine({ ...MEMBER, monthly_credits: 0 }, t, "en")).toBe(
      "botSettings.enterprise.quota.blocked",
    );
    expect(quotaLine({ ...MEMBER, role: "owner" }, t, "en")).toBe(
      "botSettings.enterprise.quota.owner",
    );
    expect(quotaLine({ ...MEMBER, monthly_credits: null }, t, "en")).toBe(
      "botSettings.enterprise.quota.shared · botSettings.enterprise.quota.spent:320.5",
    );
  });

  it("shows usage and sets the picked members' quota", async () => {
    vi.spyOn(enterpriseUsageApi, "quota").mockResolvedValue({
      period_start: null,
      members: [
        MEMBER,
        { ...MEMBER, account_id: "lx-owner", role: "owner", name: "Olive" },
      ],
    });
    const set = vi
      .spyOn(enterpriseUsageApi, "setQuota")
      .mockResolvedValue({ updated: ["lx-sales-account"], refused: [] });

    render(<SettingsEnterpriseUsage quotas />);
    expect(
      await screen.findByText("botSettings.enterprise.usage.tokens:1,500"),
    ).toBeTruthy();
    const boxes = await screen.findAllByRole("checkbox");
    // The owner has no quota to set.
    expect((boxes[1] as HTMLInputElement).disabled).toBe(true);
    fireEvent.click(boxes[0]);
    fireEvent.click(screen.getByText("botSettings.enterprise.quota.share"));
    await waitFor(() =>
      expect(set).toHaveBeenCalledWith(["lx-sales-account"], null),
    );
  });

  it("leaves quotas out on a private deployment", async () => {
    const quota = vi.spyOn(enterpriseUsageApi, "quota");
    render(<SettingsEnterpriseUsage quotas={false} />);
    expect(
      await screen.findByText("botSettings.enterprise.usage.tokens:1,500"),
    ).toBeTruthy();
    expect(quota).not.toHaveBeenCalled();
  });

  it("explains a preview item by its rules", () => {
    const item: MemberPreviewItem = {
      key: "acme/fast",
      name: "Fast",
      visible: true,
      mode: "default",
      source: "rules",
      rules: [
        {
          subject_type: "department",
          subject_id: "d1",
          mode: "default",
          include_children: true,
        },
      ],
      knowledge_permission: null,
    };
    expect(
      previewReason(item, t, { department: new Map([["d1", "Sales"]]) }),
    ).toBe(
      "botSettings.enterprise.preview.rule:botSettings.enterprise.rules.subjects.department Sales|botSettings.enterprise.rules.modes.default",
    );
    expect(previewReason({ ...item, source: "open", rules: [] }, t, {})).toBe(
      "botSettings.enterprise.preview.source.open",
    );
  });
});

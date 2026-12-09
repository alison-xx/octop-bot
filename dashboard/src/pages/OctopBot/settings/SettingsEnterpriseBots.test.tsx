import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  enterpriseDistributionApi,
  type EnterpriseExpert,
} from "../../../api/modules/botEnterprise";
import SettingsEnterpriseBots from "./SettingsEnterpriseBots";

vi.mock("react-i18next", () => {
  const t = (key: string, data?: Record<string, unknown>) =>
    key + (data ? ":" + Object.values(data).join("|") : "");
  return { useTranslation: () => ({ t, i18n: { language: "en" } }) };
});

const DESK: EnterpriseExpert = {
  id: "T1",
  name: "Front desk",
  description: "",
  version: 2,
  locked_fields: ["persona"],
  rules: [],
  installed: 3,
  current: 1,
};

describe("SettingsEnterpriseBots", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("locks parts and pushes the latest version", async () => {
    vi.spyOn(enterpriseDistributionApi, "experts").mockResolvedValue([DESK]);
    const setLocks = vi
      .spyOn(enterpriseDistributionApi, "setLocks")
      .mockResolvedValue({ ...DESK, locked_fields: ["persona", "skills"] });
    const push = vi
      .spyOn(enterpriseDistributionApi, "push")
      .mockResolvedValue({ updated: 2, installed: 0 });

    render(<SettingsEnterpriseBots />);
    expect(await screen.findByText("Front desk")).toBeTruthy();
    expect(
      screen.getByText(/botSettings.enterprise.bots.installs:3\|1/),
    ).toBeTruthy();

    fireEvent.click(
      screen.getByLabelText("botSettings.enterprise.bots.lock.skills"),
    );
    await waitFor(() =>
      expect(setLocks).toHaveBeenCalledWith("T1", ["persona", "skills"]),
    );
    // The push button ignores clicks while the lock change is still saving.
    await waitFor(() =>
      expect(
        (
          screen.getByLabelText(
            "botSettings.enterprise.bots.lock.skills",
          ) as HTMLInputElement
        ).disabled,
      ).toBe(false),
    );

    fireEvent.click(screen.getByText("botSettings.enterprise.bots.push"));
    await waitFor(() => expect(push).toHaveBeenCalledWith("T1"));
  });
});

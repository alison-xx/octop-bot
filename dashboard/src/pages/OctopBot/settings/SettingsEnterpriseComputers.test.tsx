import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  enterpriseComputersApi,
  type MemberComputer,
} from "../../../api/modules/botEnterprisePolicies";
import SettingsEnterpriseComputers from "./SettingsEnterpriseComputers";

vi.mock("react-i18next", () => {
  const t = (key: string, data?: Record<string, unknown>) =>
    key + (data ? ":" + Object.values(data).join("|") : "");
  return { useTranslation: () => ({ t, i18n: { language: "en" } }) };
});
vi.mock("../../../hooks/useServerTimezone", () => ({
  useServerTimezone: () => "Asia/Shanghai",
}));

const ROWS: MemberComputer[] = [
  {
    agent_id: "a1",
    bot_name: "Writer",
    user_id: 2,
    username: "sam",
    state: "running",
    spec: "standard",
    running_since: 1_700_000_000,
  },
  {
    agent_id: "a2",
    bot_name: "Analyst",
    user_id: 3,
    username: "lee",
    state: "paused",
    spec: "standard",
    running_since: null,
  },
];

describe("SettingsEnterpriseComputers", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("pauses the picked computers and reloads", async () => {
    const list = vi
      .spyOn(enterpriseComputersApi, "list")
      .mockResolvedValue(ROWS);
    const run = vi
      .spyOn(enterpriseComputersApi, "run")
      .mockResolvedValue({ done: ["a1"], failed: [] });
    render(<SettingsEnterpriseComputers />);
    expect(await screen.findByText(/sam · Writer/)).toBeTruthy();
    expect(screen.getByText(/computers\.state\.paused/)).toBeTruthy();

    const pause = screen.getByRole("button", {
      name: "botSettings.enterprise.computers.pause",
    });
    expect((pause as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByText(/sam · Writer/));
    fireEvent.click(pause);
    await waitFor(() => expect(run).toHaveBeenCalledWith("pause", ["a1"]));
    await waitFor(() => expect(list).toHaveBeenCalledTimes(2));
  });

  it("selects every computer at once", async () => {
    vi.spyOn(enterpriseComputersApi, "list").mockResolvedValue(ROWS);
    const run = vi
      .spyOn(enterpriseComputersApi, "run")
      .mockResolvedValue({ done: ["a1", "a2"], failed: [] });
    render(<SettingsEnterpriseComputers />);
    fireEvent.click(
      await screen.findByText("botSettings.enterprise.computers.all"),
    );
    fireEvent.click(
      screen.getByRole("button", {
        name: "botSettings.enterprise.computers.pause",
      }),
    );
    await waitFor(() =>
      expect(run).toHaveBeenCalledWith("pause", ["a1", "a2"]),
    );
  });
});

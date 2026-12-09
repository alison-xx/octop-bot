import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  enterpriseApi,
  type EnterpriseMember,
} from "../../../api/modules/botEnterprise";
import {
  enterpriseHandoverApi,
  type HandoverList,
  type HandoverRecord,
} from "../../../api/modules/botEnterpriseHandover";
import SettingsEnterpriseHandover from "./SettingsEnterpriseHandover";

vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t, i18n: { language: "en" } }) };
});

vi.mock("../../../hooks/useServerTimezone", () => ({
  useServerTimezone: () => "UTC",
}));

const member = (
  id: number,
  username: string,
  status: EnterpriseMember["employment_status"],
): EnterpriseMember => ({
  id,
  username,
  display_name: username.toUpperCase(),
  role: "user",
  role_name: null,
  department_id: null,
  employment_status: status,
  disabled: status !== "active",
});

const RECORD: HandoverRecord = {
  handover_id: "h1",
  from_user_id: 3,
  from_username: "alice",
  to_user_id: null,
  created_by: "ops",
  created_at: 1_700_000_000,
  purge_after: 1_707_776_000,
  purged_at: null,
  cancelled_at: null,
  bots: [],
  knowledge_bases: [],
  cron_jobs: 0,
  channels: 0,
  connectors_deleted: 0,
  connectors_moved: 0,
};

const WAITING: HandoverList = {
  pending: [
    {
      user_id: 3,
      username: "alice",
      display_name: "Alice",
      department_id: null,
      bots: 2,
      knowledge_bases: 1,
      cron_jobs: 1,
    },
  ],
  done: [],
  archive_days: 90,
};

describe("SettingsEnterpriseHandover", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(enterpriseApi, "departments").mockResolvedValue([]);
    vi.spyOn(enterpriseApi, "members").mockResolvedValue([
      member(3, "alice", "left"),
      member(4, "bob", "active"),
    ]);
  });

  it("offers only current members as recipients and hands over to the one picked", async () => {
    const list = vi
      .spyOn(enterpriseHandoverApi, "list")
      .mockResolvedValueOnce(WAITING)
      .mockResolvedValue({
        pending: [],
        done: [{ ...RECORD, to_user_id: 4 }],
        archive_days: 90,
      });
    const handOver = vi
      .spyOn(enterpriseHandoverApi, "handOver")
      .mockResolvedValue({ ...RECORD, to_user_id: 4 });

    render(<SettingsEnterpriseHandover />);
    expect(await screen.findByText("Alice")).toBeTruthy();
    const button = screen
      .getByText("botSettings.enterprise.handover.handOver")
      .closest("button") as HTMLButtonElement;
    expect(button.disabled).toBe(true);

    fireEvent.mouseDown(
      screen.getByRole("combobox", {
        name: "botSettings.enterprise.handover.recipient",
      }),
    );
    expect(await screen.findByTitle("BOB")).toBeTruthy();
    expect(screen.queryByTitle("ALICE")).toBeNull();
    fireEvent.click(screen.getByTitle("BOB"));

    await waitFor(() => expect(button.disabled).toBe(false));
    fireEvent.click(button);
    await waitFor(() => expect(handOver).toHaveBeenCalledWith(3, 4));
    await waitFor(() => expect(list).toHaveBeenCalledTimes(2));
    expect(
      await screen.findByText("botSettings.enterprise.handover.toRow"),
    ).toBeTruthy();
  });

  it("archives without a recipient after confirming", async () => {
    vi.spyOn(enterpriseHandoverApi, "list").mockResolvedValue(WAITING);
    const handOver = vi
      .spyOn(enterpriseHandoverApi, "handOver")
      .mockResolvedValue(RECORD);

    render(<SettingsEnterpriseHandover />);
    fireEvent.click(
      await screen.findByText("botSettings.enterprise.handover.archive"),
    );
    fireEvent.click(await screen.findByText("OK"));
    await waitFor(() => expect(handOver).toHaveBeenCalledWith(3, null));
  });
});

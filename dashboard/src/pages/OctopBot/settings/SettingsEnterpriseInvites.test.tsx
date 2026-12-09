import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { enterpriseApi } from "../../../api/modules/botEnterprise";
import {
  enterpriseJoinApi,
  type JoinLink,
  type JoinRequest,
} from "../../../api/modules/botEnterpriseJoin";
import { ApiResponseError } from "../../../api/responseError";
import SettingsEnterpriseInvites from "./SettingsEnterpriseInvites";

vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t, i18n: { language: "en" } }) };
});

vi.mock("../../../hooks/useServerTimezone", () => ({
  useServerTimezone: () => "UTC",
}));

const LINK: JoinLink = {
  id: 1,
  code: "abc",
  url: "https://acme.example/join?code=abc",
  note: null,
  created_at: 1_700_000_000,
  expires_at: 1_700_600_000,
  status: "active",
  use_count: 1,
  max_uses: 50,
  require_approval: true,
  department_id: null,
  role: "user",
  role_name: null,
};

const WAITING: JoinRequest = {
  user_id: 7,
  username: "newbie",
  display_name: "New Person",
  email: null,
  department_id: null,
  role: "user",
  role_name: null,
  created_at: 1_700_000_100,
};

describe("SettingsEnterpriseInvites", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(enterpriseApi, "departments").mockResolvedValue([]);
  });

  it("creates a link that needs approval and approves a waiting account", async () => {
    vi.spyOn(enterpriseJoinApi, "links").mockResolvedValue([LINK]);
    const requests = vi
      .spyOn(enterpriseJoinApi, "requests")
      .mockResolvedValueOnce([WAITING])
      .mockResolvedValue([]);
    const create = vi
      .spyOn(enterpriseJoinApi, "create")
      .mockResolvedValue(LINK);
    const approve = vi
      .spyOn(enterpriseJoinApi, "approve")
      .mockResolvedValue(WAITING);
    Object.assign(navigator, {
      clipboard: { writeText: vi.fn().mockResolvedValue(undefined) },
    });

    render(<SettingsEnterpriseInvites />);
    expect(await screen.findByText("New Person")).toBeTruthy();
    expect(screen.getByText(LINK.url)).toBeTruthy();

    fireEvent.click(screen.getByText("botSettings.enterprise.invites.approve"));
    await waitFor(() => expect(approve).toHaveBeenCalledWith(7));
    await waitFor(() => expect(requests).toHaveBeenCalledTimes(2));

    fireEvent.click(screen.getByText("botSettings.enterprise.invites.create"));
    await waitFor(() =>
      expect(create).toHaveBeenCalledWith({
        require_approval: true,
        department_id: null,
        expires_in_days: 7,
      }),
    );
    expect(navigator.clipboard.writeText).toHaveBeenCalledWith(LINK.url);
  });

  it("points a Lynxce-hosted company to Lynxce", async () => {
    vi.spyOn(enterpriseJoinApi, "links").mockRejectedValue(
      new ApiResponseError(404, { code: "NOT_FOUND" }, null),
    );
    vi.spyOn(enterpriseJoinApi, "requests").mockResolvedValue([]);
    render(<SettingsEnterpriseInvites />);
    expect(
      await screen.findByText("botSettings.enterprise.invites.external"),
    ).toBeTruthy();
  });
});

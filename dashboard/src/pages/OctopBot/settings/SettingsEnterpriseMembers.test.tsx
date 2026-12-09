import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  enterpriseApi,
  type EnterpriseDepartment,
} from "../../../api/modules/botEnterprise";
import { modal } from "@/utils/antdModal";
import { ApiResponseError } from "../../../api/responseError";
import SettingsEnterpriseMembers, {
  departmentDepths,
} from "./SettingsEnterpriseMembers";

vi.mock("@/utils/antdModal", () => ({ modal: { confirm: vi.fn() } }));

vi.mock("react-i18next", () => {
  const t = (key: string, data?: Record<string, unknown>) =>
    key + (data ? ":" + Object.values(data).join("|") : "");
  return { useTranslation: () => ({ t, i18n: { language: "en" } }) };
});

const DEPARTMENTS: EnterpriseDepartment[] = [
  { department_id: "d1", name: "HQ", parent_id: null, member_count: 1 },
  { department_id: "d2", name: "Sales", parent_id: "d1", member_count: 0 },
  { department_id: "d3", name: "East", parent_id: "d2", member_count: 2 },
];

describe("SettingsEnterpriseMembers", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(enterpriseApi, "me").mockResolvedValue({
      organization_name: "Acme",
      department: null,
      role: "org_owner",
      role_name: "企业所有者",
      employment_status: "active",
      manages: true,
    });
    vi.spyOn(enterpriseApi, "departments").mockResolvedValue(DEPARTMENTS);
    vi.spyOn(enterpriseApi, "members").mockResolvedValue([
      {
        id: 7,
        username: "ann",
        display_name: "Ann",
        role: "user",
        role_name: null,
        department_id: "d3",
        employment_status: "left",
        disabled: true,
      },
    ]);
  });

  it("nests departments and shows each member's department and status", async () => {
    render(<SettingsEnterpriseMembers />);
    expect(await screen.findByText("Acme")).toBeTruthy();
    expect(screen.getByText("East")).toBeTruthy();
    expect(screen.getByText("East · user")).toBeTruthy();
    expect(
      screen.getByText("botSettings.enterprise.members.status.left"),
    ).toBeTruthy();
  });

  it("syncs from Lynxce and reloads", async () => {
    const sync = vi.spyOn(enterpriseApi, "sync").mockResolvedValue({
      organization_name: "Acme",
      departments: 3,
      members: 1,
    });
    render(<SettingsEnterpriseMembers />);
    fireEvent.click(
      await screen.findByText("botSettings.enterprise.members.sync"),
    );
    await waitFor(() => expect(sync).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(enterpriseApi.members).toHaveBeenCalledTimes(2));
  });

  it("on LDAP, tags disabled departments and confirms a mass leave", async () => {
    vi.spyOn(enterpriseApi, "me").mockResolvedValue({
      organization_name: "Acme",
      department: null,
      role: "admin",
      role_name: null,
      employment_status: "active",
      manages: true,
      directory: "ldap",
    });
    vi.spyOn(enterpriseApi, "departments").mockResolvedValue([
      ...DEPARTMENTS,
      {
        department_id: "d4",
        name: "Old",
        parent_id: null,
        member_count: 0,
        disabled: true,
      },
    ]);
    const confirm = vi.mocked(modal.confirm);
    confirm.mockReset();
    const sync = vi
      .spyOn(enterpriseApi, "sync")
      .mockRejectedValueOnce(
        new ApiResponseError(
          409,
          {
            code: "ENTERPRISE_DIRECTORY_MASS_LEAVE",
            message: "3 of 4 would leave",
            details: { leaving: 3, active: 4 },
          },
          null,
        ),
      )
      .mockResolvedValue({
        organization_name: null,
        departments: 4,
        members: 1,
      });
    render(<SettingsEnterpriseMembers />);
    expect(
      await screen.findByText("botSettings.enterprise.members.descriptionLdap"),
    ).toBeTruthy();
    expect(
      screen.getByText("botSettings.enterprise.members.departmentDisabled"),
    ).toBeTruthy();

    fireEvent.click(
      screen.getByText("botSettings.enterprise.members.syncLdap"),
    );
    await waitFor(() => expect(confirm).toHaveBeenCalledTimes(1));
    expect(sync).toHaveBeenLastCalledWith({ force: false });
    const { onOk } = confirm.mock.calls[0]![0];
    await (onOk as () => Promise<void>)();
    expect(sync).toHaveBeenLastCalledWith({ force: true });
  });

  it("puts a department under its parents, and an orphan at the root", () => {
    const depths = departmentDepths([
      ...DEPARTMENTS,
      { department_id: "d9", name: "Lost", parent_id: "gone", member_count: 0 },
    ]);
    expect([...depths.entries()]).toEqual([
      ["d1", 0],
      ["d2", 1],
      ["d3", 2],
      ["d9", 0],
    ]);
  });
});

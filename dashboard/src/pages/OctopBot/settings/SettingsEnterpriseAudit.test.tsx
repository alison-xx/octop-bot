import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { enterpriseApi } from "../../../api/modules/botEnterprise";
import {
  auditQuery,
  enterpriseAuditApi,
  enterpriseSettingsApi,
  type AuditItem,
} from "../../../api/modules/botEnterpriseAudit";
import SettingsEnterpriseAudit, {
  auditDetail,
} from "./SettingsEnterpriseAudit";

vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t, i18n: { language: "en" } }) };
});

vi.mock("../../../hooks/useServerTimezone", () => ({
  useServerTimezone: () => "UTC",
}));

const currentUser = vi.hoisted(() => ({
  value: null as null | { role: string; permissions: string[] },
}));
vi.mock("../../../hooks/useCurrentUser", () => ({
  useCurrentUser: () => currentUser.value,
}));

const TOOL: AuditItem = {
  id: 2,
  ts: 1_700_000_000,
  category: "bot_action",
  actor: "amy",
  actor_name: "Amy",
  department_id: "d1",
  department_name: "Sales",
  action: "bot.tool",
  target: "read_file",
  payload: JSON.stringify({
    bot_name: "Helper",
    tool: "read_file",
    target: "notes.md",
    status: "ok",
  }),
};

describe("SettingsEnterpriseAudit", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    currentUser.value = null;
    vi.spyOn(enterpriseApi, "departments").mockResolvedValue([]);
    vi.spyOn(enterpriseApi, "members").mockResolvedValue([]);
    vi.spyOn(enterpriseSettingsApi, "get").mockResolvedValue({
      action_recording: false,
    });
  });

  it("builds the query and describes Bot actions", () => {
    expect(
      auditQuery(
        { categories: ["auth", "bot_action"], actor: "amy" },
        {
          limit: 5,
          before_id: undefined,
        },
      ),
    ).toBe("?category=auth&category=bot_action&actor=amy&limit=5");
    expect(auditQuery({})).toBe("");
    expect(auditDetail(TOOL)).toBe("Helper · read_file · notes.md · ok");
    expect(auditDetail({ ...TOOL, category: "auth", target: "x" })).toBe("x");
  });

  it("lists rows, pages and exports", async () => {
    const list = vi
      .spyOn(enterpriseAuditApi, "list")
      .mockResolvedValueOnce({ items: [TOOL], next_before_id: 2 })
      .mockResolvedValueOnce({
        items: [{ ...TOOL, id: 1, actor_name: "Bob", payload: null }],
        next_before_id: null,
      });
    const exported = vi
      .spyOn(enterpriseAuditApi, "export")
      .mockResolvedValue(new Blob(["id"]));
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();

    render(<SettingsEnterpriseAudit />);
    expect(await screen.findByText("Amy")).toBeTruthy();
    fireEvent.click(screen.getByText("botSettings.enterprise.audit.more"));
    expect(await screen.findByText("Bob")).toBeTruthy();
    expect(list.mock.calls[1][1]).toBe(2);

    fireEvent.click(screen.getByText("botSettings.enterprise.audit.exportCsv"));
    await waitFor(() => expect(exported).toHaveBeenCalled());
    expect(exported.mock.calls[0][1]).toBe("csv");
  });

  it("ignores a slow answer for filters that changed", async () => {
    let finishOld: (page: {
      items: AuditItem[];
      next_before_id: null;
    }) => void = () => undefined;
    const list = vi
      .spyOn(enterpriseAuditApi, "list")
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            finishOld = resolve;
          }),
      )
      .mockResolvedValue({
        items: [{ ...TOOL, id: 9, actor_name: "New" }],
        next_before_id: null,
      });

    render(<SettingsEnterpriseAudit />);
    fireEvent.mouseDown(
      screen.getByRole("combobox", {
        name: "botSettings.enterprise.audit.range",
      }),
    );
    fireEvent.click(
      await screen.findByText("botSettings.enterprise.audit.ranges.7"),
    );
    expect(await screen.findByText("New")).toBeTruthy();
    expect(list).toHaveBeenCalledTimes(2);

    finishOld({
      items: [{ ...TOOL, actor_name: "Old" }],
      next_before_id: null,
    });
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(screen.queryByText("Old")).toBeNull();
    expect(screen.getByText("New")).toBeTruthy();
  });

  it("turns action recording on", async () => {
    vi.spyOn(enterpriseAuditApi, "list").mockResolvedValue({
      items: [],
      next_before_id: null,
    });
    const update = vi
      .spyOn(enterpriseSettingsApi, "update")
      .mockResolvedValue({ action_recording: true });
    render(<SettingsEnterpriseAudit />);
    const toggle = await screen.findByRole("switch", {
      name: "botSettings.enterprise.switches.action_recording.title",
    });
    fireEvent.click(toggle);
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith({ action_recording: true }),
    );
  });

  it("shows a policies-only member the switches but not the log", async () => {
    currentUser.value = { role: "org_admin", permissions: ["org.policies"] };
    const list = vi.spyOn(enterpriseAuditApi, "list");
    vi.spyOn(enterpriseSettingsApi, "get").mockResolvedValue({
      action_recording: false,
    });
    render(<SettingsEnterpriseAudit />);
    expect(
      await screen.findByRole("switch", {
        name: "botSettings.enterprise.switches.action_recording.title",
      }),
    ).toBeTruthy();
    expect(
      screen.queryByText("botSettings.enterprise.audit.exportCsv"),
    ).toBeNull();
    expect(list).not.toHaveBeenCalled();
  });
});

import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import SettingsConnectors from "./SettingsConnectors";

const api = vi.hoisted(() => ({
  catalog: vi.fn(),
  listInstances: vi.fn(),
  patchInstance: vi.fn(),
  deleteInstance: vi.fn(),
}));
vi.mock("../../../api/modules/connectors", () => ({ connectorsApi: api }));
vi.mock("../../../api/modules/octopBot", () => ({
  octopBotApi: {
    workspace: vi.fn(async () => ({
      chief_id: "chief",
      groups: [],
      bots: [
        { agent_id: "chief", name: "Chief" },
        { agent_id: "writer", name: "Writer" },
      ],
    })),
  },
}));
vi.mock("react-i18next", () => {
  const t = (key: string, data?: Record<string, unknown> | string) =>
    data && typeof data === "object" && "count" in data
      ? `${key}:${data.count}`
      : key;
  return { useTranslation: () => ({ t, i18n: { language: "en" } }) };
});
vi.mock("../../Agent/Connectors", () => ({
  ConnectorConfigDrawer: ({
    open,
    entry,
  }: {
    open: boolean;
    entry: { name: string } | null;
  }) => (open ? <p>configure {entry?.name}</p> : null),
}));
vi.mock("../../Agent/Connectors/CustomMcpDrawer", () => ({
  CustomMcpDrawer: ({
    open,
    serverName,
  }: {
    open: boolean;
    serverName: string | null;
  }) => (open ? <p>edit custom {serverName ?? "new"}</p> : null),
}));
vi.mock("../BotCharacter", () => ({ BotCharacter: () => null }));

const entry = (
  kind: string,
  name: string,
  category: string,
  mode = "remote",
) => ({
  kind,
  name,
  description: name + " tools",
  auth_kind: "oauth2",
  icon: kind,
  color: "#123456",
  phase: "available",
  mcp_mode: mode,
  category,
});

beforeEach(() => {
  vi.clearAllMocks();
  api.catalog.mockResolvedValue([
    entry("tencent-docs", "Tencent Docs", "office"),
    entry("linear", "Linear", "developer"),
    entry("sentry", "Sentry", "developer"),
    entry("qcc", "QCC", "professional", "gateway"),
  ]);
  api.listInstances.mockResolvedValue([
    {
      instance_id: "i1",
      kind: "tencent-docs",
      display_name: "My docs",
      status: "active",
      off_for_agents: [],
      read_only: false,
      can_manage: true,
    },
  ]);
  api.patchInstance.mockResolvedValue({});
});

describe("settings connectors", () => {
  it("features common connectors and filters by category", async () => {
    render(<SettingsConnectors />);
    expect(
      await screen.findByText("botSettings.connectors.featured"),
    ).toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("button", { name: "connectors.category.developer" }),
    );
    expect(screen.getByText("Sentry")).toBeInTheDocument();
    expect(screen.queryByText("Tencent Docs")).toBeNull();
    fireEvent.click(
      screen.getByRole("button", {
        name: "botSettings.connectors.connectedFilter:1",
      }),
    );
    expect(screen.getByText("Tencent Docs")).toBeInTheDocument();
    expect(screen.queryByText("Linear")).toBeNull();
  });

  it("connects a new service through the existing config drawer", async () => {
    render(<SettingsConnectors />);
    fireEvent.change(
      await screen.findByRole("textbox", {
        name: "botSettings.connectors.search",
      }),
      { target: { value: "linear" } },
    );
    fireEvent.click(
      screen.getByRole("button", { name: "botSettings.connectors.connect" }),
    );
    expect(screen.getByText("configure Linear")).toBeInTheDocument();
  });

  it("turns a connector off for one Bot and on read-only", async () => {
    render(<SettingsConnectors />);
    fireEvent.click(
      (
        await screen.findAllByRole("button", {
          name: "botSettings.connectors.manage",
        })
      )[0],
    );
    const drawer = within(await screen.findByRole("dialog"));
    // The first Bot switch belongs to Chief.
    fireEvent.click(
      (
        await drawer.findAllByRole("switch", {
          name: "botSettings.connectors.botUses",
        })
      )[0],
    );
    expect(api.patchInstance).toHaveBeenCalledWith("i1", {
      off_for_agents: ["chief"],
    });
    fireEvent.click(
      drawer.getByRole("switch", { name: "botSettings.connectors.readOnly" }),
    );
    expect(api.patchInstance).toHaveBeenLastCalledWith("i1", {
      read_only: true,
    });
  });

  it("adds and edits custom MCP servers in upstream's drawer", async () => {
    api.listInstances.mockResolvedValue([
      {
        instance_id: "c1",
        kind: "custom-mcp",
        mcp_server_name: "my-tools",
        display_name: "My tools",
        status: "active",
        off_for_agents: [],
        read_only: false,
        can_manage: true,
      },
    ]);
    render(<SettingsConnectors />);
    fireEvent.click(
      await screen.findByRole("button", {
        name: /botSettings.connectors.custom/,
      }),
    );
    fireEvent.click(
      screen.getByRole("button", { name: /connectors.addCustom/ }),
    );
    expect(await screen.findByText("edit custom new")).toBeInTheDocument();
    expect(await screen.findByText("My tools")).toBeInTheDocument();
  });
});

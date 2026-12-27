import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";
import { octopBotApi } from "../../api/modules/octopBot";
import BotClientRoutes from "./BotClientRoutes";

const mocks = vi.hoisted(() => ({
  user: { role: "admin", permissions: [] as string[] } as {
    role: string;
    permissions: string[];
  } | null,
  active: "writer" as string | null,
  setActiveAgent: vi.fn(),
  agents: [] as { agent_id: string; kind?: string; name?: string }[],
  web: false,
  serverInfo: null as {
    capabilities: { enterprise_license?: boolean };
  } | null,
}));

/** Upstream page stub that can follow the links real pages use. */
const upstream = vi.hoisted(() => (name: string) => async () => {
  const { createElement: h } = await import("react");
  const { useNavigate } = await import("react-router-dom");
  function Page() {
    const navigate = useNavigate();
    const go = (label: string, to: string, state?: unknown) =>
      h(
        "button",
        { key: label, onClick: () => navigate(to, { state }) },
        label,
      );
    return h("div", null, [
      h("h2", { key: "title" }, name + " page"),
      go("chat", "/chat", { prefillInput: "Summarise the base" }),
      go("packages", "/skill-packages"),
      go("models", "/admin/models"),
      go("experts", "/experts"),
      go("tab", "?tab=custom"),
    ]);
  }
  return { default: Page };
});

vi.mock("react-i18next", () => {
  // Stable like the real one: effects that depend on ``t`` run once.
  const t = (key: string) => key;
  return { useTranslation: () => ({ t, i18n: { language: "zh" } }) };
});
vi.mock("../../hooks/useCurrentUser", () => ({
  useCurrentUser: () => mocks.user,
}));
vi.mock("../../hooks/useIsMobile", () => ({ useIsMobile: () => false }));
vi.mock("../../context/AgentContext", () => ({
  useAgent: () => ({
    agents: mocks.agents,
    activeAgentId: mocks.active,
    activeAgent: mocks.agents.find((a) => a.agent_id === mocks.active) ?? null,
    setActiveAgent: mocks.setActiveAgent,
  }),
}));
vi.mock("../../api/modules/octopBot", () => ({
  octopBotApi: { workspace: vi.fn() },
}));
vi.mock("../../layouts/PageShell", async () => {
  const { createElement: h } = await import("react");
  return {
    default: ({ title, children }: { title: string; children: unknown }) =>
      h("section", null, h("h2", null, title), children),
    pageShellStyles: {},
  };
});
vi.mock("../Agent/Skills/components/SkillsTabs", () => ({
  default: ({ agentId }: { agentId: string }) => "skills of " + agentId,
}));
vi.mock("../Agent/Memory/MemoryPanel", () => ({
  default: ({ agentId }: { agentId: string }) => "memory of " + agentId,
}));
vi.mock("../Agent/Channels/ChannelsPanel", () => ({
  default: ({ agentId }: { agentId: string }) => "channels of " + agentId,
}));
vi.mock("../Agent/Connectors", async () => ({
  ...(await upstream("connectors")()),
  ConnectorConfigDrawer: () => null,
}));
vi.mock("../SkillPackages", upstream("skill-packages"));
vi.mock("../KnowledgeBases", upstream("knowledge"));
vi.mock("../Admin/Plugins", upstream("plugins"));
vi.mock("../Agent/ACP", upstream("acp"));
vi.mock("../Control/CronJobs", upstream("tasks"));
vi.mock("./index", async () => {
  const { createElement: h } = await import("react");
  const { useLocation } = await import("react-router-dom");
  return {
    default: function Workspace() {
      const { state } = useLocation();
      return h("p", null, "workspace " + (state?.prefillInput ?? ""));
    },
  };
});
// The real settings centre renders; its own data sources are stubbed.
vi.mock("./useBotServerInfo", () => ({
  useBotServerInfo: () => mocks.serverInfo,
}));
vi.mock("../../utils/desktopBridge", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../utils/desktopBridge")>()),
  isBotWebClient: () => mocks.web,
}));
vi.mock("./BotCharacter", () => ({
  BotCharacter: () => null,
  GroupCharacter: () => null,
  octopCharacter: {},
}));
vi.mock("../Settings/Models", () => ({ default: () => null }));
vi.mock("../../api/modules/provider", () => ({
  providerApi: { listResolvedModels: vi.fn(async () => []) },
}));
vi.mock("../../api/modules/lynxceBot", () => ({
  lynxceBotApi: {
    status: vi.fn(async () => ({ connected: false, selected_model: null })),
    models: vi.fn(async () => ({ models: [] })),
    clearModel: vi.fn(),
  },
}));
vi.mock("../../api/modules/ownModelKeys", () => ({
  ownModelKeysApi: {
    list: vi.fn(async () => ({ keys: [], in_use: null, selected_model: null })),
    vendors: vi.fn(async () => []),
    leave: vi.fn(),
  },
}));
vi.mock("../../api/modules/lynxceWallet", () => ({
  lynxceWalletApi: { balance: vi.fn(() => new Promise(() => {})) },
}));
vi.mock("../../api/modules/connectors", () => ({
  connectorsApi: {
    listInstances: vi.fn(async () => []),
    catalog: vi.fn(async () => []),
  },
}));
vi.mock("../../api/modules/botUsage", () => ({
  getAccountUsage: vi.fn(() => new Promise(() => {})),
  getUsageSeries: vi.fn(() => new Promise(() => {})),
}));
vi.mock("./CloudWorkspace", () => ({ default: () => null }));
vi.mock("./BotGettingStarted", () => ({ default: () => null }));
vi.mock("./BotClientSetup", () => ({ default: () => null }));

function Where() {
  const { pathname, search } = useLocation();
  return <output data-testid="where">{pathname + search}</output>;
}
function open(path: string, state?: unknown) {
  const [pathname, query] = path.split("?");
  return render(
    <MemoryRouter
      initialEntries={[{ pathname, search: query ? "?" + query : "", state }]}
    >
      <BotClientRoutes />
      <Where />
    </MemoryRouter>,
  );
}
const where = () => screen.getByTestId("where").textContent;
const nav = () =>
  within(screen.getByRole("navigation", { name: "botClient.menu.settings" }));
const tabs = () => within(screen.getByRole("tablist"));
/** The Connectors tab is the settings centre's own catalog page. */
const connectorsShown = () =>
  screen.findByRole("textbox", { name: "botSettings.connectors.search" });

// Load the lazy route chunks up front so the first test does not race them.
beforeAll(async () => {
  await import("./BotClientSettings");
  await import("./BotCapabilityPanels");
}, 30000);
beforeEach(() => {
  vi.clearAllMocks();
  mocks.user = { role: "admin", permissions: [] };
  mocks.active = "writer";
  mocks.agents = [{ agent_id: "writer", name: "Writer" }];
  mocks.web = false;
  mocks.serverInfo = null;
  vi.mocked(octopBotApi.workspace).mockResolvedValue({
    chief_id: "chief",
    bots: [],
    groups: [],
  } as unknown as Awaited<ReturnType<typeof octopBotApi.workspace>>);
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("Bot client capabilities in the settings centre", () => {
  it.each([
    ["skills", "tools", "skills", "pageShell.skills.title"],
    ["skill-packages", "tools", "skill-packages", "skill-packages page"],
    ["knowledge", "knowledge", "knowledge", "knowledge page"],
    ["memory", "knowledge", "memory", "pageShell.memory.title"],
    ["channels", "connect", "channels", "pageShell.channels.title"],
    ["plugins", "tools", "plugins", "plugins page"],
    ["acp", "tools", "acp", "acp page"],
    ["tasks", "team", "tasks", "tasks page"],
  ])(
    "moves the old %s page into its settings section",
    async (capability, section, tab, title) => {
      open("/octop-bot/capabilities/" + capability);
      expect(
        await screen.findByRole("heading", { name: title }, { timeout: 5000 }),
      ).toBeVisible();
      expect(where()).toBe(`/octop-bot/settings/${section}/${tab}`);
      expect(
        nav().getByRole("button", { name: "botSettings.sections." + section }),
      ).toHaveAttribute("aria-current", "page");
      expect(
        tabs().getByRole("tab", { name: "botSettings.tabs." + tab }),
      ).toHaveAttribute("aria-selected", "true");
    },
  );

  it("scopes agent panels to the active Bot and keeps team hosts out of skills", async () => {
    open("/octop-bot/settings/knowledge/memory");
    expect(await screen.findByText("memory of writer")).toBeVisible();
    mocks.agents = [{ agent_id: "writer", kind: "team", name: "Crew" }];
    fireEvent.click(
      nav().getByRole("button", { name: "botSettings.sections.tools" }),
    );
    fireEvent.click(
      await screen.findByRole("tab", { name: "botSettings.tabs.skills" }),
    );
    expect(
      await screen.findByText("agentSelector.teamNeedsExpert"),
    ).toBeVisible();
    expect(screen.queryByText("skills of writer")).toBeNull();
  });

  it("opens the first tab of a section", async () => {
    open("/octop-bot/capabilities");
    await connectorsShown();
    expect(where()).toBe("/octop-bot/settings/connect");
  });

  it.each([
    [
      "/connectors?tab=custom",
      "/octop-bot/settings/connect/connectors?tab=custom",
    ],
    ["/personalization/skills", "/octop-bot/settings/tools/skills"],
    ["/knowledge-bases", "/octop-bot/settings/knowledge/knowledge"],
    [
      "/admin/plugins?tab=market",
      "/octop-bot/settings/tools/plugins?tab=market",
    ],
    ["/tasks", "/octop-bot/settings/team/tasks"],
    ["/acp", "/octop-bot/settings/tools/acp"],
  ])("redirects %s to its settings tab", async (path, expected) => {
    open(path);
    await screen.findByRole("tablist");
    expect(where()).toBe(expected);
  });

  it("defaults the agent to the Bot named in the link, the Bot the user came from, else the Chief", async () => {
    const view = open("/octop-bot/settings/tools/skills?bot=editor");
    await screen.findByText("skills of writer");
    expect(mocks.setActiveAgent).toHaveBeenCalledWith("editor");
    view.unmount();

    mocks.setActiveAgent.mockClear();
    const next = open("/octop-bot/settings/team/tasks", {
      from: "/octop-bot/bots/reviewer/thread-1",
    });
    await screen.findByRole("heading", { name: "tasks page" });
    expect(mocks.setActiveAgent).toHaveBeenCalledWith("reviewer");
    next.unmount();

    mocks.setActiveAgent.mockClear();
    open("/octop-bot/settings/team/tasks", { from: "/octop-bot" });
    await screen.findByRole("heading", { name: "tasks page" });
    await vi.waitFor(() =>
      expect(mocks.setActiveAgent).toHaveBeenCalledWith("chief"),
    );
    // Moving between sections keeps the user's own pick.
    fireEvent.click(
      nav().getByRole("button", { name: "botSettings.sections.tools" }),
    );
    fireEvent.click(
      await screen.findByRole("tab", { name: "botSettings.tabs.acp" }),
    );
    await screen.findByRole("heading", { name: "acp page" });
    expect(mocks.setActiveAgent).toHaveBeenCalledTimes(1);
  });

  it("keeps embedded page links inside the Bot client", async () => {
    open("/octop-bot/settings/knowledge/knowledge");
    fireEvent.click(await screen.findByRole("button", { name: "tab" }));
    expect(where()).toBe("/octop-bot/settings/knowledge/knowledge?tab=custom");
    fireEvent.click(screen.getByRole("button", { name: "packages" }));
    await screen.findByRole("heading", { name: "skill-packages page" });
    expect(where()).toBe("/octop-bot/settings/tools/skill-packages");

    fireEvent.click(screen.getByRole("button", { name: "models" }));
    await vi.waitFor(() => expect(where()).toBe("/octop-bot/settings/models"));
  });

  it("sends chat links to the scoped Bot with their draft", async () => {
    open("/octop-bot/settings/team/tasks");
    fireEvent.click(await screen.findByRole("button", { name: "chat" }));
    expect(
      await screen.findByText("workspace Summarise the base"),
    ).toBeVisible();
    expect(where()).toBe("/octop-bot/bots/writer");
  });

  it("sends unknown dashboard links to the workspace instead of a dead end", async () => {
    open("/octop-bot/settings/tools/acp");
    fireEvent.click(await screen.findByRole("button", { name: "experts" }));
    await screen.findByText(/^workspace/);
    expect(where()).toBe("/octop-bot");
  });

  it("keeps a web admin page while the server info loads, then follows it", async () => {
    mocks.web = true;
    const view = open("/admin/users");
    await act(async () => {});
    expect(where()).toBe("/admin/users");

    mocks.serverInfo = { capabilities: { enterprise_license: false } };
    view.rerender(
      <MemoryRouter initialEntries={["/admin/users"]}>
        <BotClientRoutes />
        <Where />
      </MemoryRouter>,
    );
    await screen.findByText(/^workspace/);
    expect(where()).toBe("/octop-bot");
  });

  it("opens a group link as its Octop team's chat (theme build)", async () => {
    vi.stubEnv("VITE_OCTOP_THEME", "1");
    mocks.web = true;
    open("/octop-bot/groups/TEAM01");
    await screen.findByText(/^workspace/);
    expect(where()).toBe("/octop-bot/bots/TEAM01");
  });

  it.each([
    "/admin/advanced?tab=themes",
    "/octop-bot/market",
    "/octop-bot/friends",
  ])(
    "sends %s home at once on a stock Octop server (theme build)",
    async (path) => {
      // Switching themes reloads the Themes page; server-info never answers there.
      vi.stubEnv("VITE_OCTOP_THEME", "1");
      mocks.web = true;
      open(path);
      await screen.findByText(/^workspace/);
      expect(where()).toBe("/octop-bot");
    },
  );

  it("only shows the sections and tabs the account may open", async () => {
    mocks.user = {
      role: "user",
      permissions: ["connector_enabled", "memory", "tasks"],
    };
    open("/octop-bot/settings/connect");
    await connectorsShown();
    expect(
      tabs()
        .getAllByRole("tab")
        .map((b) => b.textContent),
    ).toEqual([
      "botSettings.tabs.connectors",
      "botSettings.tabs.phone",
      "botSettings.tabs.api",
    ]);
    expect(
      nav().queryByRole("button", { name: "botSettings.sections.tools" }),
    ).toBeNull();
    expect(
      nav().getByRole("button", { name: "botSettings.sections.knowledge" }),
    ).toBeInTheDocument();
  });

  it("falls back to the overview for a section the account cannot open", async () => {
    mocks.user = { role: "user", permissions: [] };
    open("/octop-bot/capabilities/acp");
    await screen.findByRole("heading", {
      name: "botSettings.sections.overview",
    });
    expect(
      nav().queryByRole("button", { name: "botSettings.sections.tools" }),
    ).toBeNull();
  });

  it("returns to where the user came from after switching sections", async () => {
    open("/octop-bot/settings/connect/connectors", {
      from: "/octop-bot/bots/writer/thread-2",
    });
    await connectorsShown();
    fireEvent.click(
      nav().getByRole("button", { name: "botSettings.sections.tools" }),
    );
    fireEvent.click(
      await screen.findByRole("tab", { name: "botSettings.tabs.plugins" }),
    );
    await screen.findByRole("heading", { name: "plugins page" });
    fireEvent.click(screen.getByRole("button", { name: "botSettings.close" }));
    expect(where()).toBe("/octop-bot/bots/writer/thread-2");
  });

  it("subscribes to desktop shortcuts once and reads the current route", async () => {
    let openSettings = () => {};
    const bridge = {
      onBotShortcut: vi.fn(() => vi.fn()),
      onOpenBotSettings: vi.fn((callback: () => void) => {
        openSettings = callback;
        return vi.fn();
      }),
    };
    vi.stubGlobal("octopDesktop", bridge);
    open("/octop-bot/settings/connect/connectors");
    await connectorsShown();
    for (const [tab, shown] of [
      ["channels", "channels of writer"],
      ["phone", "botSettings.phone.title"],
    ]) {
      fireEvent.click(
        tabs().getByRole("tab", { name: "botSettings.tabs." + tab }),
      );
      await screen.findByText(shown);
    }
    expect(bridge.onBotShortcut).toHaveBeenCalledTimes(1);
    expect(bridge.onOpenBotSettings).toHaveBeenCalledTimes(1);
    expect(bridge.onBotShortcut.mock.results[0].value).not.toHaveBeenCalled();
    // Already in settings: the native menu item does not stack another visit.
    act(() => openSettings());
    expect(where()).toBe("/octop-bot/settings/connect/phone");
  });

  it("shows the connector catalog on the Connectors tab", async () => {
    open("/octop-bot/capabilities/connectors");
    expect(await connectorsShown()).toBeVisible();
    expect(where()).toBe("/octop-bot/settings/connect/connectors");
    expect(
      tabs().getByRole("tab", { name: "botSettings.tabs.connectors" }),
    ).toHaveAttribute("aria-selected", "true");
  });
});

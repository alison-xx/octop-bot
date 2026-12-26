import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { expect, it, vi } from "vitest";
import { lynxceWalletApi } from "../../api/modules/lynxceWallet";
import { botOnboardingApi } from "../../api/modules/botOnboarding";
import { ONBOARDING_CHANGED } from "./onboarding/useOnboarding";
import AccountMenu from "./AccountMenu";
import * as serverInfo from "./useBotServerInfo";
import * as credits from "./useLynxceCredits";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key, i18n: { language: "en" } }),
}));
vi.mock("../../hooks/useCurrentUser", () => ({
  useCurrentUser: () => ({
    username: "member",
    display_name: "Member",
    role: "admin",
  }),
}));
vi.mock("./useLynxceCredits", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./useLynxceCredits")>()),
  useLynxceCredits: () => ({
    status: "ready",
    wallet: { credits: 120, source: "cloud", account_id: "member-id" },
  }),
}));

it.each([
  ["botCredits.recharge", "recharge", "pricing.html", "ticket", "button"],
  [
    "botClient.menu.accountCenter",
    "account",
    "account.html",
    "code",
    "menuitem",
  ],
])(
  "opens %s for the displayed account",
  async (name, scope, page, param, role) => {
    const code = "a".repeat(43);
    const replace = vi.fn();
    const tab = { opener: window, location: { replace } };
    const popup = vi
      .spyOn(window, "open")
      .mockReturnValue(tab as unknown as Window);
    const issue = vi
      .spyOn(lynxceWalletApi, "websiteCode")
      .mockResolvedValue({ code });
    try {
      render(
        <MemoryRouter>
          <AccountMenu />
        </MemoryRouter>,
      );
      fireEvent.click(
        screen.getByRole("button", { name: /botClient.menu.settings/ }),
      );
      fireEvent.click(
        await screen.findByRole(role, { name: new RegExp(name) }),
      );
      await vi.waitFor(() =>
        expect(replace).toHaveBeenCalledWith(
          "https://octop-bot.lynxce.cn/" +
            page +
            "?from=web#" +
            param +
            "=" +
            code,
        ),
      );
      expect(issue).toHaveBeenCalledWith(scope, "member-id");
      expect(tab.opener).toBeNull();
    } finally {
      popup.mockRestore();
      issue.mockRestore();
    }
  },
);

it("opens the account page in the desktop system browser after the ticket is issued", async () => {
  const agent = vi
    .spyOn(navigator, "userAgent", "get")
    .mockReturnValue("Electron/39");
  const popup = vi.spyOn(window, "open").mockReturnValue(null);
  const code = "b".repeat(43);
  const issue = vi
    .spyOn(lynxceWalletApi, "websiteCode")
    .mockResolvedValue({ code });
  try {
    render(
      <MemoryRouter>
        <AccountMenu />
      </MemoryRouter>,
    );
    fireEvent.click(
      screen.getByRole("button", { name: /botClient.menu.settings/ }),
    );
    fireEvent.click(
      await screen.findByRole("menuitem", {
        name: /botClient.menu.accountCenter/,
      }),
    );
    await vi.waitFor(() =>
      expect(popup).toHaveBeenCalledWith(
        "https://octop-bot.lynxce.cn/account.html?from=desktop#code=" + code,
        "_blank",
        "noopener,noreferrer",
      ),
    );
    expect(popup).toHaveBeenCalledTimes(1);
    expect(issue).toHaveBeenCalledWith("account", "member-id");
  } finally {
    popup.mockRestore();
    issue.mockRestore();
    agent.mockRestore();
  }
});

it("opens the website sign-in from a self-hosted workspace without a cloud wallet", async () => {
  const popup = vi.spyOn(window, "open").mockReturnValue(null);
  const edition = vi.spyOn(serverInfo, "useBotServerInfo").mockReturnValue({
    edition: "web",
    product: "octop-bot",
    version: "test",
    setup_required: false,
    sign_in: ["password"],
    capabilities: {
      wallet: false,
      cloud_computer: false,
      media_generation: false,
      file_store: "local",
    },
  });
  const balance = vi
    .spyOn(credits, "useLynxceCredits")
    .mockReturnValue({ status: "none", wallet: null });
  const issue = vi.spyOn(lynxceWalletApi, "websiteCode");
  try {
    render(
      <MemoryRouter>
        <AccountMenu />
      </MemoryRouter>,
    );
    fireEvent.click(
      screen.getByRole("button", { name: /botClient.menu.settings/ }),
    );
    fireEvent.click(
      await screen.findByRole("menuitem", {
        name: /botClient.menu.accountCenter/,
      }),
    );
    expect(popup).toHaveBeenCalledWith(
      "https://octop-bot.lynxce.cn/account.html",
      "_blank",
      "noopener,noreferrer",
    );
    expect(issue).not.toHaveBeenCalled();
  } finally {
    issue.mockRestore();
    balance.mockRestore();
    edition.mockRestore();
    popup.mockRestore();
  }
});

it("reopens the new-user guide in Chief's chat", async () => {
  const change = vi
    .spyOn(botOnboardingApi, "change")
    .mockResolvedValue(
      {} as Awaited<ReturnType<typeof botOnboardingApi.change>>,
    );
  const changed = vi.fn();
  window.addEventListener(ONBOARDING_CHANGED, changed);
  function Where() {
    return <output>{useLocation().pathname}</output>;
  }
  render(
    <MemoryRouter initialEntries={["/octop-bot/bots/writer"]}>
      <AccountMenu />
      <Where />
    </MemoryRouter>,
  );
  fireEvent.click(
    screen.getByRole("button", { name: /botClient.menu.settings/ }),
  );
  fireEvent.click(
    await screen.findByRole("menuitem", { name: "botGuide.title" }),
  );
  expect(await screen.findByText("/octop-bot")).toBeInTheDocument();
  expect(change).toHaveBeenCalledWith({ action: "restart" });
  expect(changed).toHaveBeenCalledOnce();
  window.removeEventListener(ONBOARDING_CHANGED, changed);
  change.mockRestore();
});

it("goes straight to the main settings places and classic Agent mode", async () => {
  const assign = vi.fn();
  vi.spyOn(window, "location", "get").mockReturnValue({
    ...window.location,
    assign,
  });
  function Where() {
    const { pathname } = useLocation();
    return <output>{pathname}</output>;
  }
  render(
    <MemoryRouter initialEntries={["/octop-bot/bots/writer"]}>
      <AccountMenu />
      <Where />
    </MemoryRouter>,
  );
  fireEvent.click(
    screen.getByRole("button", { name: /botClient.menu.settings/ }),
  );
  const items = (await screen.findAllByRole("menuitem")).map(
    (item) => item.textContent,
  );
  expect(items.slice(0, 5)).toEqual([
    "botSettings.sections.usage",
    "botSettings.sections.models",
    "botSettings.tabs.connectors",
    "botSettings.tabs.tasks",
    expect.stringContaining("botClient.menu.settings"),
  ]);
  fireEvent.click(
    screen.getByRole("menuitem", { name: "botSettings.tabs.connectors" }),
  );
  expect(
    await screen.findByText("/octop-bot/settings/connect/connectors"),
  ).toBeInTheDocument();
  fireEvent.click(
    screen.getByRole("button", { name: /botClient.menu.settings/ }),
  );
  fireEvent.click(
    await screen.findByRole("menuitem", { name: "surfaceMode.classic" }),
  );
  expect(localStorage.getItem("octop:surface-mode")).toBe("classic");
  expect(assign).toHaveBeenCalledWith("/chat");
  localStorage.clear();
});

it("shows a company account on a private enterprise deployment, with no Lynxce entries", async () => {
  const edition = vi.spyOn(serverInfo, "useBotServerInfo").mockReturnValue({
    edition: "web",
    product: "octop-bot",
    version: "test",
    setup_required: false,
    sign_in: ["password"],
    capabilities: {
      wallet: false,
      cloud_computer: false,
      media_generation: false,
      file_store: "local",
      enterprise_license: true,
    },
  });
  const balance = vi
    .spyOn(credits, "useLynxceCredits")
    .mockReturnValue({ status: "none", wallet: null });
  try {
    render(
      <MemoryRouter>
        <AccountMenu />
      </MemoryRouter>,
    );
    fireEvent.click(
      screen.getByRole("button", { name: /botClient.menu.settings/ }),
    );
    expect(
      (await screen.findAllByText("botClient.account.enterprise")).length,
    ).toBeGreaterThan(0);
    expect(screen.queryByText("botClient.account.lynxce")).toBeNull();
    expect(
      screen.queryByRole("menuitem", { name: /botClient.menu.accountCenter/ }),
    ).toBeNull();
    expect(screen.queryByText("botClient.menu.lynxceSignIn")).toBeNull();
    expect(
      screen.getByRole("menuitem", { name: /auth.logout/ }),
    ).toBeInTheDocument();
  } finally {
    balance.mockRestore();
    edition.mockRestore();
  }
});

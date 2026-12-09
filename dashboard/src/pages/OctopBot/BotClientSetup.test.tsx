import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { authApi, type AuthStatus } from "../../api/modules/auth";
import {
  botCloudComputerApi,
  type BotServerInfo,
} from "../../api/modules/botCloudComputer";

import { renewDesktopSession } from "../../api/desktopSession";
import { getAuthToken } from "../../api/request";
import { wizardApi, wizardSession } from "../Setup/wizardClient";
import BotClientSetup from "./BotClientSetup";

vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t, i18n: { language: "zh" } }) };
});
vi.mock("./BotCharacter", () => ({
  BotCharacter: () => null,
  octopCharacter: {},
}));
const desktopShell = vi.hoisted(() => ({
  on: true,
  hold: false,
  workspaceLogin: vi.fn(),
  useLynxceCloud: vi.fn(),
}));
vi.mock("../../utils/desktopBridge", () => ({
  isDesktopShell: () => desktopShell.on,
  getDesktopBridge: () => (desktopShell.on ? desktopShell : undefined),
}));
vi.mock("../../api/desktopSession", () => ({
  desktopLocalAutoLoginHeld: () => desktopShell.hold,
  // A token for the desktop "local" account: {"uname":"local"}.
  isLocalDesktopUser: (token: string) => token.startsWith("local"),
  releaseDesktopLocalAutoLogin: vi.fn(),
  renewDesktopSession: vi.fn(),
}));

const fresh: AuthStatus = {
  setup_required: true,
  local_account: false,
  setup_done: false,
  enabled: true,
  has_password: true,
  wizard_password_exists: false,
  wizard_password_required: false,
  database_bound: false,
  lynxce_login: false,
};
function Source() {
  return <h1>Settings {useLocation().state?.source}</h1>;
}
function openSetup(path = "/setup") {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/login" element={<h1>Sign-in page</h1>} />
        <Route path="/login/local" element={<h1>Verify local</h1>} />
        <Route path="/setup/local" element={<h1>Local setup wizard</h1>} />
        <Route path="/setup" element={<BotClientSetup />} />
        <Route path="/login/workspaces" element={<BotClientSetup />} />
        <Route path="/octop-bot/settings/models" element={<Source />} />
        <Route path="/octop-bot/guide" element={<h1>Team guide</h1>} />
        <Route path="/octop-bot" element={<h1>Chat</h1>} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  desktopShell.on = true;
  desktopShell.hold = false;
  desktopShell.workspaceLogin.mockReset();
  desktopShell.useLynxceCloud.mockResolvedValue(true);
  vi.unstubAllEnvs();
  vi.spyOn(authApi, "getAuthStatus").mockResolvedValue(fresh);
  vi.spyOn(botCloudComputerApi, "serverInfo").mockResolvedValue({
    sign_in: ["lynxce"],
  } as BotServerInfo);
  vi.spyOn(wizardApi, "applyDatabase").mockResolvedValue({
    ok: true,
    adopted: false,
    driver: "sqlite",
  });
  vi.spyOn(wizardApi, "begin").mockResolvedValue({
    wizard_token: "wizard-session",
    expires_in: 300,
  });
  vi.spyOn(wizardApi, "validateToken").mockResolvedValue({ valid: true });
  vi.spyOn(wizardApi, "createAdmin").mockResolvedValue({
    id: 1,
    username: "local",
    role: "admin",
    access_token: "issued-session",
    expires_in: 3600,
  });
  vi.spyOn(wizardApi, "finish").mockResolvedValue({ ok: true });
});
afterEach(() => {
  sessionStorage.clear();
  localStorage.clear();
});

describe("standalone onboarding", () => {
  it("starts hosted WeChat sign-in and offers phone binding without a local owner", async () => {
    desktopShell.workspaceLogin.mockResolvedValue({
      status: 200,
      data: { bind_token: "test-bind" },
    });
    openSetup();
    await userEvent.click(
      await screen.findByRole("button", { name: "botStart.wechatSignIn" }),
    );
    expect(
      await screen.findByRole("heading", { name: "botCloud.wechatBindTitle" }),
    ).toBeInTheDocument();
    expect(desktopShell.workspaceLogin).toHaveBeenCalledWith("wechat", {
      locale: "zh",
    });
    expect(wizardApi.createAdmin).not.toHaveBeenCalled();
  });

  it("opens local verification when the existing device is signed out", async () => {
    desktopShell.hold = true;
    vi.mocked(authApi.getAuthStatus).mockResolvedValue({
      ...fresh,
      setup_required: false,
      local_account: true,
    });
    vi.mocked(renewDesktopSession).mockResolvedValue(null);
    openSetup();
    await userEvent.click(
      await screen.findByRole("button", { name: "botOnboarding.useLocal" }),
    );
    expect(await screen.findByText("Verify local")).toBeInTheDocument();
    expect(desktopShell.workspaceLogin).not.toHaveBeenCalled();
  });

  it("stays on the workspace chooser after signing out from the cloud", async () => {
    vi.mocked(authApi.getAuthStatus).mockResolvedValue({
      ...fresh,
      setup_required: false,
      local_account: true,
    });
    openSetup("/login/workspaces");
    expect(
      await screen.findByRole("button", { name: "botOnboarding.useLocal" }),
    ).toBeInTheDocument();
    expect(renewDesktopSession).not.toHaveBeenCalled();
  });

  it("signs a returning desktop user straight back in to this computer", async () => {
    vi.mocked(authApi.getAuthStatus).mockResolvedValue({
      ...fresh,
      setup_required: false,
      setup_done: true,
      database_bound: true,
      local_account: true,
    });
    vi.mocked(renewDesktopSession).mockResolvedValue({
      access_token: "local-renewed",
    } as never);
    openSetup();
    expect(
      await screen.findByRole("heading", { name: "Chat" }),
    ).toBeInTheDocument();
    expect(getAuthToken()).toBe("local-renewed");
    expect(wizardApi.createAdmin).not.toHaveBeenCalled();
  });

  it("offers this computer again when the silent sign-in fails, with no Octop password", async () => {
    vi.mocked(authApi.getAuthStatus).mockResolvedValue({
      ...fresh,
      setup_required: false,
      setup_done: true,
      database_bound: true,
      local_account: true,
    });
    vi.mocked(renewDesktopSession).mockResolvedValue({
      access_token: "local-again",
    } as never);
    openSetup();
    fireEvent.click(
      await screen.findByRole("button", { name: "botOnboarding.useLocal" }),
    );
    expect(
      await screen.findByRole("heading", { name: "Chat" }),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText(/password/i)).toBeNull();
    expect(wizardApi.createAdmin).not.toHaveBeenCalled();
  });

  it("opens the local creation wizard on a fresh desktop before creating an account", async () => {
    openSetup("/login/workspaces");
    fireEvent.click(
      await screen.findByRole("button", { name: "botOnboarding.useLocal" }),
    );
    expect(await screen.findByText("Local setup wizard")).toBeInTheDocument();
    expect(wizardApi.createAdmin).not.toHaveBeenCalled();
  });

  it("can finish adding the requested local desktop account alongside an existing account", async () => {
    vi.mocked(authApi.getAuthStatus).mockResolvedValue({
      ...fresh,
      setup_required: false,
      setup_done: true,
      database_bound: true,
    });
    openSetup("/setup?localAccount=1");
    fireEvent.click(
      await screen.findByRole("button", { name: "botOnboarding.useLocal" }),
    );
    expect(
      // A fresh local owner chooses its models before meeting the team.
      await screen.findByRole("heading", { name: "Settings" }),
    ).toBeInTheDocument();
    expect(wizardApi.applyDatabase).not.toHaveBeenCalled();
    expect(wizardApi.finish).toHaveBeenCalledWith(
      { provider_draft: null },
      "wizard-session",
    );
  });

  it("enters the hosted workspace with a cloud token even if the local device is revoked", async () => {
    vi.mocked(authApi.getAuthStatus).mockResolvedValue({
      ...fresh,
      setup_required: false,
      local_account: true,
    });
    vi.mocked(renewDesktopSession).mockResolvedValue(null);
    let authenticated!: () => void;
    desktopShell.workspaceLogin.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          authenticated = () =>
            resolve({ status: 200, data: { access_token: "hosted-token" } });
        }),
    );
    openSetup();
    await userEvent.click(
      await screen.findByRole("button", { name: "lynxceSignIn.usePassword" }),
    );
    await userEvent.type(
      screen.getByLabelText("lynxceSignIn.account"),
      "13800000000",
    );
    await userEvent.type(
      screen.getByLabelText("lynxceSignIn.password"),
      "lynxce-pass{Enter}",
    );
    expect(desktopShell.workspaceLogin).toHaveBeenCalledWith("password", {
      account: "13800000000",
      password: "lynxce-pass",
      locale: "zh",
    });
    expect(screen.getByText("botOnboarding.signingIntoCloud")).toBeVisible();
    authenticated();
    expect(await screen.findByText("botOnboarding.openingCloud")).toBeVisible();
    expect(desktopShell.useLynxceCloud).toHaveBeenCalledWith("hosted-token");
    expect(wizardApi.createAdmin).not.toHaveBeenCalled();
    expect(getAuthToken()).toBe("");
  });

  it("returns to the sign-in form when switching to the cloud fails", async () => {
    desktopShell.workspaceLogin.mockResolvedValueOnce({
      status: 200,
      data: { access_token: "hosted-token" },
    });
    desktopShell.useLynxceCloud.mockResolvedValueOnce(false);
    openSetup();
    await userEvent.click(
      await screen.findByRole("button", { name: /wechat/i }),
    );
    expect(
      await screen.findByText("botOnboarding.loginUnavailable"),
    ).toBeVisible();
    expect(screen.queryByText("botOnboarding.openingCloud")).toBeNull();
    expect(screen.getByRole("button", { name: /wechat/i })).toBeEnabled();
  });

  it("signs the web owner in with a Lynxce account without any local account or setup password", async () => {
    desktopShell.on = false;
    vi.mocked(authApi.getAuthStatus).mockResolvedValue({
      ...fresh,
      lynxce_login: true,
    });
    const login = vi.spyOn(authApi, "lynxceLogin").mockResolvedValue({
      access_token: "lynxce-session",
      token_type: "Bearer",
      expires_in: 3600,
      user: { id: 1, username: "owner", role: "admin" },
      token: "lynxce-session",
    } as never);
    openSetup();
    await userEvent.click(
      await screen.findByRole("button", { name: "lynxceSignIn.usePassword" }),
    );
    await userEvent.type(
      screen.getByLabelText("lynxceSignIn.account"),
      " alice@example.invalid ",
    );
    await userEvent.type(
      screen.getByLabelText("lynxceSignIn.password"),
      "lynxce-pass{Enter}",
    );
    expect(
      await screen.findByRole("heading", { name: "Settings other" }),
    ).toBeInTheDocument();
    expect(login).toHaveBeenCalledWith(
      "alice@example.invalid",
      "lynxce-pass",
      "zh",
    );
    expect(wizardApi.applyDatabase).toHaveBeenCalledTimes(1);
    expect(wizardApi.createAdmin).not.toHaveBeenCalled();
    expect(getAuthToken()).toBe("lynxce-session");
  });

  it.each([
    ["web", false],
    ["desktop", true],
  ])(
    "sends the first member of a company instance to browser sign-in (%s)",
    async (_shell, desktop) => {
      desktopShell.on = desktop;
      vi.mocked(authApi.getAuthStatus).mockResolvedValue({
        ...fresh,
        lynxce_login: true,
      });
      vi.mocked(botCloudComputerApi.serverInfo).mockResolvedValue({
        sign_in: ["lynxce_browser"],
      } as BotServerInfo);
      openSetup();
      expect(
        await screen.findByRole("heading", { name: "Sign-in page" }),
      ).toBeInTheDocument();
      expect(screen.queryByText("botStart.lynxceAccount")).toBeNull();
      expect(screen.queryByText("botOnboarding.useLocal")).toBeNull();
    },
  );

  it("offers web owners only the Lynxce account, never a local password", async () => {
    desktopShell.on = false;
    vi.mocked(authApi.getAuthStatus).mockResolvedValue({
      ...fresh,
      lynxce_login: true,
    });
    openSetup();
    expect(
      await screen.findByRole("button", { name: "lynxceSignIn.usePassword" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("botOnboarding.useLocal")).toBeNull();
    expect(screen.queryByLabelText("wizard.admin.password")).toBeNull();
  });

  it("returns to password verification when the saved wizard token expires before form submission", async () => {
    desktopShell.on = false;
    vi.mocked(authApi.getAuthStatus).mockResolvedValue({
      ...fresh,
      wizard_password_required: true,
      wizard_password_exists: true,
    });
    wizardSession.saveToken("expired");
    vi.mocked(wizardApi.validateToken)
      .mockResolvedValueOnce({ valid: true })
      .mockResolvedValueOnce({ valid: false });
    openSetup();
    const field = await screen.findByLabelText("wizard.admin.password");
    await userEvent.type(field, "demoAccess123{Enter}");
    expect(
      await screen.findByText("wizard.sessionExpired"),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "wizard.password.verifyButton" }),
    ).toBeInTheDocument();
    expect(wizardSession.loadToken()).toBeNull();
    expect(wizardApi.createAdmin).not.toHaveBeenCalled();
  });
});

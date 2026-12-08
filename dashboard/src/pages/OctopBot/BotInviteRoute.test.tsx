import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  botCloudComputerApi,
  type BotServerInfo,
} from "../../api/modules/botCloudComputer";
import BotInviteRoute from "./BotInviteRoute";

vi.mock("../Invite", () => ({ default: () => <h1>Invite sign-up</h1> }));

function open(info: () => Promise<BotServerInfo>) {
  vi.spyOn(botCloudComputerApi, "serverInfo").mockImplementation(info);
  render(
    <MemoryRouter initialEntries={["/invite?code=abc"]}>
      <Routes>
        <Route path="/invite" element={<BotInviteRoute />} />
        <Route path="/login" element={<h1>Sign in</h1>} />
      </Routes>
    </MemoryRouter>,
  );
}

const withLicense = (enterprise_license: boolean) =>
  ({ capabilities: { enterprise_license } }) as unknown as BotServerInfo;

describe("BotInviteRoute", () => {
  afterEach(() => vi.restoreAllMocks());

  it("opens the invite sign-up on a private enterprise deployment", async () => {
    open(() => Promise.resolve(withLicense(true)));
    expect(await screen.findByText("Invite sign-up")).toBeTruthy();
  });

  it.each([
    ["another instance", () => Promise.resolve(withLicense(false))],
    ["an unreachable server", () => Promise.reject(new Error("offline"))],
  ])("sends the link to sign-in on %s", async (_name, info) => {
    open(info);
    expect(await screen.findByText("Sign in")).toBeTruthy();
  });
});

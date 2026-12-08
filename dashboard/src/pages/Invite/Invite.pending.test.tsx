import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

const setAuthToken = vi.hoisted(() => vi.fn());
const redeem = vi.hoisted(() => vi.fn());

vi.mock("../../context/ThemeContext", () => ({
  useTheme: () => ({ isDark: false }),
}));
vi.mock("../../utils/locale", () => ({
  applyGuestLocale: () => Promise.resolve(),
  applyUserLocale: () => Promise.resolve(),
  storeUiLocale: () => undefined,
}));
vi.mock("../../api", () => ({ setAuthToken }));
vi.mock("../../api/modules/invites", () => ({
  invitesApi: {
    validate: () =>
      Promise.resolve({ ok: true, expires_at: 0, require_approval: true }),
    redeem,
  },
}));

import InvitePage from "./index";

describe("Joining through a link that needs approval", () => {
  it("says the request waits for an administrator and signs nobody in", async () => {
    redeem.mockResolvedValue({ status: "pending" });
    render(
      <MemoryRouter initialEntries={["/join?code=abc"]}>
        <InvitePage />
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole("button", { name: /continue|继续/i }));
    const username = await screen.findByLabelText(/username|用户名/i);
    fireEvent.change(username, { target: { value: "newbie" } });
    for (const field of screen.getAllByLabelText(/password|密码/i)) {
      fireEvent.change(field, { target: { value: "Correct-horse-9" } });
    }
    fireEvent.submit(username.closest("form")!);
    await waitFor(() => expect(redeem).toHaveBeenCalled());
    expect(redeem.mock.calls[0][0]).toMatchObject({
      code: "abc",
      username: "newbie",
    });
    expect(
      await screen.findByText(/invite\.pendingTitle|Request sent|申请已提交/),
    ).toBeTruthy();
    expect(setAuthToken).not.toHaveBeenCalled();
  });
});

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LynxceTip } from "./LynxcePrompt";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe("LynxceTip", () => {
  it("signs in to Lynxce, and stays closed once dismissed", async () => {
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign });
    const { unmount } = render(<LynxceTip />);
    await userEvent.click(
      screen.getByRole("button", { name: /botTheme\.menuLynxce/ }),
    );
    expect(assign).toHaveBeenCalledWith("https://bot.lynxce.cn/login");

    await userEvent.click(
      screen.getByRole("button", { name: "botTheme.tipClose" }),
    );
    expect(screen.queryByText("botTheme.tipTitle")).not.toBeInTheDocument();
    unmount();
    render(<LynxceTip />);
    expect(screen.queryByText("botTheme.tipTitle")).not.toBeInTheDocument();
  });
});

import { afterEach, describe, expect, it, vi } from "vitest";
import { BotServerRequired, botServerOnly } from "./botServerOnly";

afterEach(() => vi.unstubAllEnvs());

describe("botServerOnly", () => {
  it("asks the Octop Bot server outside the theme build", async () => {
    const call = vi.fn().mockResolvedValue("ok");
    await expect(botServerOnly(call)).resolves.toBe("ok");
    expect(call).toHaveBeenCalledOnce();
  });

  it("fails without a request in the theme build", async () => {
    vi.stubEnv("VITE_OCTOP_THEME", "1");
    const call = vi.fn();
    await expect(botServerOnly(call)).rejects.toBeInstanceOf(BotServerRequired);
    expect(call).not.toHaveBeenCalled();
  });
});

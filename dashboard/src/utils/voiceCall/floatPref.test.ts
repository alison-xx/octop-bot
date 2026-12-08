import { beforeEach, describe, expect, it } from "vitest";
import { floatingWindowEnabled, setFloatingWindowEnabled } from "./floatPref";

describe("floating call window preference", () => {
  beforeEach(() => localStorage.clear());

  it("is on by default and remembers being turned off on this device", () => {
    expect(floatingWindowEnabled()).toBe(true);
    setFloatingWindowEnabled(false);
    expect(floatingWindowEnabled()).toBe(false);
    setFloatingWindowEnabled(true);
    expect(floatingWindowEnabled()).toBe(true);
    expect(localStorage.length).toBe(0);
  });
});

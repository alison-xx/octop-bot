import { describe, expect, it } from "vitest";
import { cloudLoginUrl } from "./botClientRoute";

describe("cloudLoginUrl", () => {
  it.each([
    ["bot.example.com", "https://bot.example.com/login"],
    ["  https://bot.example.com/  ", "https://bot.example.com/login"],
    ["http://10.0.0.5:8080", "http://10.0.0.5:8080/login"],
    ["https://example.com/octop/login", "https://example.com/octop/login"],
    ["https://example.com/octop/", "https://example.com/octop/login"],
  ])("%s → %s", (input, url) => {
    expect(cloudLoginUrl(input)).toBe(url);
  });

  it.each([
    "",
    "   ",
    "javascript:alert(1)",
    "ftp://bot.example.com",
    "https://user:pass@bot.example.com",
    "https://",
  ])("rejects %j", (input) => {
    expect(cloudLoginUrl(input)).toBeNull();
  });
});

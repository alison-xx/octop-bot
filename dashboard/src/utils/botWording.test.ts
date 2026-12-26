import { expect, it } from "vitest";
import en from "../locales/en.json";
import zh from "../locales/zh.json";
import { botWording } from "./botWording";

it("calls every agent a Bot, with a space beside Chinese text", () => {
  expect(botWording("这位专家的记忆", "zh")).toBe("这个 Bot 的记忆");
  expect(botWording("配好模型、专家 Bot 和知识库", "zh")).toBe(
    "配好模型、Bot 和知识库",
  );
  expect(botWording("Pick an expert or several experts", "en")).toBe(
    "Pick a Bot or several Bots",
  );
});

it("keeps placeholders, keys and other text", () => {
  expect(
    botWording({ expert: ["{{expert}} 专家", "模型"] }, "zh" as const),
  ).toEqual({ expert: ["{{expert}} Bot", "模型"] });
  expect(botWording("{{expert}} is an Expert", "en")).toBe(
    "{{expert}} is a Bot",
  );
});

it("leaves no expert wording in either bundle", () => {
  const words = (value: unknown) =>
    JSON.stringify(Object.values(value as object).map(flat));
  const flat = (value: unknown): unknown =>
    value && typeof value === "object"
      ? Object.values(value).map(flat)
      : String(value).replace(/\{\{.*?\}\}/g, "");
  expect(words(botWording(zh, "zh"))).not.toContain("专家");
  expect(words(botWording(en, "en"))).not.toMatch(/\bexperts?\b/i);
});

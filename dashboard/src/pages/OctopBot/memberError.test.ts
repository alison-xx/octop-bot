import { expect, it } from "vitest";
import type { TFunction } from "i18next";
import { memberErrorText } from "./memberError";

const t = ((key: string) => key) as unknown as TFunction;

it("rewords stored start failures and keeps every other error", () => {
  expect(
    memberErrorText("模型调用失败：agent 'YJYYYC' failed to start", t),
  ).toBe("botGroupChat.memberFailed");
  expect(memberErrorText("agent 'A1' not running", t)).toBe(
    "botGroupChat.memberNotRunning",
  );
  expect(memberErrorText("模型服务鉴权失败。", t)).toBe("模型服务鉴权失败。");
});

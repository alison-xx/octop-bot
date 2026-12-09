import assert from "node:assert/strict";
import { test } from "node:test";

import { enterpriseReturnPath, isEnterpriseLogin } from "./enterprise-return";

const origin = "https://acme.bot.lynxce.cn";

test("only the instance's own sign-in path is caught", () => {
  assert.equal(isEnterpriseLogin(origin + "/api/enterprise/login?redirect=%2Foctop-bot", origin), true);
  assert.equal(isEnterpriseLogin("https://evil.example/api/enterprise/login", origin), false);
  assert.equal(isEnterpriseLogin(origin + "/api/enterprise/login/x", origin), false);
  assert.equal(isEnterpriseLogin("not a url", origin), false);
});

test("a returned code opens the sign-in completion page", () => {
  const code = "a".repeat(43);
  assert.equal(
    enterpriseReturnPath(`octop-bot://enterprise-login#code=${code}`),
    `/login/oidc/complete#code=${code}&redirect=%2Foctop-bot`,
  );
});

test("an error or a malformed return goes back to the sign-in page", () => {
  assert.equal(enterpriseReturnPath("octop-bot://enterprise-login#error=not_member"), "/login?oidc_error=not_member");
  assert.equal(enterpriseReturnPath("octop-bot://enterprise-login#code=../x"), "/login?oidc_error=generic");
  assert.equal(enterpriseReturnPath("octop-bot://enterprise-login#error=%3Cscript%3E"), "/login?oidc_error=generic");
  assert.equal(enterpriseReturnPath("octop-bot://recharge/done"), null);
  assert.equal(enterpriseReturnPath("https://acme.bot.lynxce.cn/login"), null);
});

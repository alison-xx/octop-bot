import { BOT_HOME_PATH } from "../../shared/product";

/**
 * A company instance (Octop Bot enterprise edition) signs members in through the company's
 * Lynxce application in a browser. The remote window never leaves its origin, so its
 * "Sign in with your company's Lynxce account" button is caught here and run in a sign-in
 * window of its own: the instance redirects to Lynxce, the member signs in and confirms,
 * and the instance sends the window to `octop-bot://enterprise-login#code=…`. The remote
 * window then opens `/login/oidc/complete` with that one-time code, which signs it in.
 */
export const ENTERPRISE_LOGIN_PATH = "/api/enterprise/login";
const RETURN = "octop-bot://enterprise-login";

export function isEnterpriseLogin(url: string, origin: string): boolean {
  try {
    const u = new URL(url);
    return u.origin === origin && u.pathname === ENTERPRISE_LOGIN_PATH;
  } catch {
    return false;
  }
}

/** Where the remote window goes after the sign-in window returned `url`; null otherwise. */
export function enterpriseReturnPath(url: string): string | null {
  if (!url.startsWith(RETURN + "#")) return null;
  const params = new URLSearchParams(url.slice(RETURN.length + 1));
  const code = params.get("code");
  if (code && /^[\w-]{20,200}$/.test(code)) {
    return "/login/oidc/complete#" + new URLSearchParams({ code, redirect: BOT_HOME_PATH }).toString();
  }
  const error = params.get("error");
  return "/login?" + new URLSearchParams({ oidc_error: error && /^[a-z_]{1,40}$/.test(error) ? error : "generic" }).toString();
}


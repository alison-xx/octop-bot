/**
 * "通话小窗": pop the call into a small always-on-top window when the user
 * leaves the page or the app. A per-device choice, so it lives in this browser.
 */
const KEY = "octop:voice-call-float";

export function floatingWindowEnabled(): boolean {
  try {
    return localStorage.getItem(KEY) !== "off";
  } catch {
    return true;
  }
}

export function setFloatingWindowEnabled(enabled: boolean): void {
  try {
    if (enabled) localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, "off");
  } catch {
    /* Private mode: the default (on) applies. */
  }
}

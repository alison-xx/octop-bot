import { isOctopTheme } from "../../utils/desktopBridge";

/** An Octop Bot server route asked for from a stock Octop server (the theme build). */
export class BotServerRequired extends Error {
  constructor() {
    super("This needs an Octop Bot server");
    this.name = "BotServerRequired";
  }
}

/**
 * Octop Bot server routes: the theme build fails them without a request, the
 * same way their 404 would, so callers keep their fallback and nothing 404s.
 */
export function botServerOnly<T>(call: () => Promise<T>): Promise<T> {
  return isOctopTheme() ? Promise.reject(new BotServerRequired()) : call();
}

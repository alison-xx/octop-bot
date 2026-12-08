import { useCallback, useEffect, useRef, useState } from "react";

/** Document Picture-in-Picture (Chrome / Edge 116+); not in TypeScript's DOM lib yet. */
interface DocumentPictureInPicture {
  requestWindow(options?: { width?: number; height?: number }): Promise<Window>;
}

declare global {
  interface Window {
    documentPictureInPicture?: DocumentPictureInPicture;
  }
}

export function pipSupported(): boolean {
  return typeof window !== "undefined" && !!window.documentPictureInPicture;
}

const PIP_SIZE = { width: 240, height: 300 };

/** The floating window starts empty: give it the page's styles and theme. */
function adoptPageStyles(target: Document) {
  for (const sheet of Array.from(document.styleSheets)) {
    try {
      const style = target.createElement("style");
      style.textContent = Array.from(
        sheet.cssRules,
        (rule) => rule.cssText,
      ).join("\n");
      target.head.appendChild(style);
    } catch {
      // A cross-origin sheet hides its rules; link it instead.
      if (!sheet.href) continue;
      const link = target.createElement("link");
      link.rel = "stylesheet";
      link.href = sheet.href;
      target.head.appendChild(link);
    }
  }
  const root = document.documentElement;
  target.documentElement.lang = root.lang;
  if (root.dataset.theme)
    target.documentElement.dataset.theme = root.dataset.theme;
}

/**
 * A small always-on-top window for the call. ``open`` needs a user gesture
 * (or Chrome's automatic PiP for pages using the microphone); without one it
 * resolves false and the call carries on in the tab.
 */
export function usePictureInPicture(title: string) {
  const [win, setWin] = useState<Window | null>(null);
  const current = useRef<Window | null>(null);
  const titleRef = useRef(title);
  titleRef.current = title;

  const open = useCallback(async (): Promise<boolean> => {
    const api = window.documentPictureInPicture;
    if (!api) return false;
    if (current.current) return true;
    try {
      const pip = await api.requestWindow(PIP_SIZE);
      adoptPageStyles(pip.document);
      pip.document.title = titleRef.current;
      pip.addEventListener(
        "pagehide",
        () => {
          if (current.current === pip) current.current = null;
          setWin((value) => (value === pip ? null : value));
        },
        { once: true },
      );
      current.current = pip;
      setWin(pip);
      return true;
    } catch {
      return false;
    }
  }, []);

  const close = useCallback(() => {
    const pip = current.current;
    current.current = null;
    setWin(null);
    pip?.close();
  }, []);

  useEffect(() => () => current.current?.close(), []);

  useEffect(() => {
    if (win) win.document.title = title;
  }, [win, title]);

  return { win, open, close };
}

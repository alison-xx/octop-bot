import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import DOMPurify from "dompurify";
import styles from "./BotViewRenderer.module.less";

/** Tallest the frame grows to before its own scrollbar takes over. */
const MAX_HEIGHT = 2400;

export default function BotHtmlView({
  html,
  title,
  thumbnail = false,
}: {
  html: string;
  title: string;
  thumbnail?: boolean;
}) {
  const srcDoc = useMemo(() => {
    const template = document.createElement("template");
    template.innerHTML = html;
    const markup = DOMPurify.sanitize(template.content, {
      FORBID_TAGS: [
        "meta",
        "link",
        "base",
        "form",
        "iframe",
        "object",
        "embed",
        "script",
        "audio",
        "video",
        "source",
      ],
      FORBID_ATTR: [
        "href",
        "xlink:href",
        "src",
        "srcset",
        "target",
        "action",
        "formaction",
        "ping",
        "background",
        "autofocus",
      ],
    });
    const csp =
      "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'";
    return (
      '<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="' +
      csp +
      '"><style>html{color-scheme:light dark}body{margin:12px;font:14px/1.5 system-ui,sans-serif;overflow-wrap:anywhere}</style>' +
      markup
    );
  }, [html]);
  const frameRef = useRef<HTMLIFrameElement>(null);
  const [height, setHeight] = useState<number>();
  // Fit the frame to its page instead of a fixed box. Scripts stay off: the
  // parent reads the height, which only a same-origin document allows.
  const measure = useCallback(() => {
    const root = frameRef.current?.contentDocument?.documentElement;
    const h = root ? Math.ceil(root.getBoundingClientRect().height) : 0;
    if (h > 0) setHeight(Math.min(h, MAX_HEIGHT));
  }, []);
  const onLoad = useCallback(() => {
    measure();
    frameRef.current?.contentDocument?.addEventListener(
      "toggle",
      measure,
      true,
    );
  }, [measure]);
  useEffect(() => {
    const frame = frameRef.current;
    if (thumbnail || !frame || typeof ResizeObserver === "undefined") return;
    // Re-measure on width changes only: pages sized in vh would otherwise
    // grow every time the frame does. A hidden dock tab measures when shown.
    let width = 0;
    const observer = new ResizeObserver(([entry]) => {
      const next = Math.round(entry.contentRect.width);
      if (next && next !== width) {
        width = next;
        measure();
      }
    });
    observer.observe(frame);
    return () => observer.disconnect();
  }, [thumbnail, measure]);
  return (
    <iframe
      ref={frameRef}
      className={styles.frame}
      style={height ? { height } : undefined}
      title={title}
      tabIndex={thumbnail ? -1 : undefined}
      sandbox={thumbnail ? "" : "allow-same-origin"}
      onLoad={thumbnail ? undefined : onLoad}
      referrerPolicy="no-referrer"
      srcDoc={srcDoc}
    />
  );
}

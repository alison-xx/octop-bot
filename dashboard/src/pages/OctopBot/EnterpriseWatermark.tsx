import { useEffect, useMemo, useState } from "react";
import { enterpriseApi } from "../../api/modules/botEnterprise";
import { useTheme } from "../../context/ThemeContext";
import { useServerTimezone } from "../../hooks/useServerTimezone";
import { formatServerDateTime } from "../../utils/formatMessageTime";

const CLOCK_MS = 60_000;
/** How often the company switch is read again, so turning it on or off reaches open windows. */
const SETTING_MS = 5 * 60_000;
const FONT_SIZE = 14;
const LINE_HEIGHT = 20;
const ANGLE = -22;

function escapeXml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

/** Rough drawn width: wide (CJK and similar) characters about a full em, others about half. */
export function textWidth(text: string): number {
  let width = 0;
  for (const char of text) {
    width += char.codePointAt(0)! > 0x2e7f ? FONT_SIZE : FONT_SIZE * 0.6;
  }
  return width;
}

/**
 * An SVG tile with the label and the time on two centred lines, repeated as a CSS
 * background. The tile grows with the text so a long name is never cut off.
 */
export function watermarkTile(lines: string[], dark: boolean): string {
  const fill = dark ? "rgba(255,255,255,0.07)" : "rgba(0,0,0,0.06)";
  const textW = Math.max(...lines.map(textWidth), 1);
  const textH = lines.length * LINE_HEIGHT;
  const rad = (Math.abs(ANGLE) * Math.PI) / 180;
  // The rotated text's bounding box, plus room between tiles.
  const width = Math.ceil(textW * Math.cos(rad) + textH * Math.sin(rad) + 80);
  const height = Math.ceil(textW * Math.sin(rad) + textH * Math.cos(rad) + 80);
  const cx = width / 2;
  const cy = height / 2;
  const first = cy - ((lines.length - 1) * LINE_HEIGHT) / 2;
  const spans = lines
    .map(
      (line, i) =>
        `<tspan x="${cx}" y="${first + i * LINE_HEIGHT}">${escapeXml(
          line,
        )}</tspan>`,
    )
    .join("");
  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}">` +
    `<text fill="${fill}" font-size="${FONT_SIZE}" text-anchor="middle" ` +
    `dominant-baseline="middle" ` +
    `font-family="-apple-system,'PingFang SC',sans-serif" ` +
    `transform="rotate(${ANGLE} ${cx} ${cy})">${spans}</text></svg>`;
  return `url("data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}")`;
}

/**
 * The company's watermark over the window: the member's name and account with the current
 * time, when the company turned it on (enterprise instance only). It never takes clicks.
 * The switch is read again every few minutes and when the window comes back into view.
 */
export default function EnterpriseWatermark({
  enterprise,
}: {
  enterprise: boolean;
}) {
  const timeZone = useServerTimezone();
  const [label, setLabel] = useState<string | null>(null);
  const [now, setNow] = useState(() => Math.floor(Date.now() / 1000));
  const { isDark: dark } = useTheme();

  useEffect(() => {
    if (!enterprise) {
      setLabel(null);
      return;
    }
    let alive = true;
    const read = () => {
      enterpriseApi.me().then(
        (me) => {
          if (alive) setLabel(me.watermark ? me.watermark_label ?? null : null);
        },
        // Keep what is shown: a failed read must not take the watermark away.
        () => undefined,
      );
    };
    const onVisible = () => {
      if (document.visibilityState === "visible") read();
    };
    read();
    const timer = window.setInterval(read, SETTING_MS);
    window.addEventListener("focus", read);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      alive = false;
      window.clearInterval(timer);
      window.removeEventListener("focus", read);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [enterprise]);

  useEffect(() => {
    if (!label) return;
    setNow(Math.floor(Date.now() / 1000));
    const timer = window.setInterval(
      () => setNow(Math.floor(Date.now() / 1000)),
      CLOCK_MS,
    );
    return () => window.clearInterval(timer);
  }, [label]);

  const background = useMemo(
    () =>
      label
        ? watermarkTile([label, formatServerDateTime(now, timeZone)], dark)
        : null,
    [label, now, timeZone, dark],
  );
  if (!background) return null;
  return (
    <div
      aria-hidden="true"
      data-testid="enterprise-watermark"
      data-label={label ?? undefined}
      style={{
        position: "fixed",
        inset: 0,
        zIndex: 900,
        pointerEvents: "none",
        backgroundImage: background,
        backgroundRepeat: "repeat",
      }}
    />
  );
}

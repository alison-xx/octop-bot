import { useEffect, useMemo, useState } from "react";
import { enterpriseApi } from "../../api/modules/botEnterprise";
import { useTheme } from "../../context/ThemeContext";
import { useServerTimezone } from "../../hooks/useServerTimezone";
import { formatServerDateTime } from "../../utils/formatMessageTime";

const REFRESH_MS = 60_000;

/** An SVG tile with the label and time, repeated diagonally as a CSS background. */
export function watermarkTile(text: string, dark: boolean): string {
  const escaped = text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
  const fill = dark ? "rgba(255,255,255,0.07)" : "rgba(0,0,0,0.06)";
  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" width="320" height="200">` +
    `<text x="20" y="120" fill="${fill}" font-size="14" ` +
    `font-family="-apple-system,'PingFang SC',sans-serif" ` +
    `transform="rotate(-22 160 100)">${escaped}</text></svg>`;
  return `url("data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}")`;
}

/**
 * The company's watermark over the window: the member's name and account with the current
 * time, when the company turned it on (enterprise instance only). It never takes clicks.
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
    if (!enterprise) return;
    let alive = true;
    enterpriseApi.me().then(
      (me) => {
        if (alive) setLabel(me.watermark ? me.watermark_label ?? null : null);
      },
      () => undefined,
    );
    return () => {
      alive = false;
    };
  }, [enterprise]);

  useEffect(() => {
    if (!label) return;
    const timer = window.setInterval(
      () => setNow(Math.floor(Date.now() / 1000)),
      REFRESH_MS,
    );
    return () => window.clearInterval(timer);
  }, [label]);

  const background = useMemo(
    () =>
      label
        ? watermarkTile(
            `${label}  ${formatServerDateTime(now, timeZone)}`,
            dark,
          )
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

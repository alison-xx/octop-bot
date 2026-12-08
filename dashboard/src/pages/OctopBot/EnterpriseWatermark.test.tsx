import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { enterpriseApi } from "../../api/modules/botEnterprise";
import EnterpriseWatermark, { watermarkTile } from "./EnterpriseWatermark";

vi.mock("../../hooks/useServerTimezone", () => ({
  useServerTimezone: () => "UTC",
}));
vi.mock("../../context/ThemeContext", () => ({
  useTheme: () => ({ isDark: false }),
}));

const ME = {
  organization_name: "Acme",
  department: null,
  role: "user",
  role_name: null,
  employment_status: "active" as const,
  manages: false,
};

function size(tile: string): [number, number] {
  const svg = decodeURIComponent(tile);
  const w = Number(/width="(\d+)"/.exec(svg)![1]);
  const h = Number(/height="(\d+)"/.exec(svg)![1]);
  return [w, h];
}

describe("EnterpriseWatermark", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.useRealTimers());

  it("escapes the label into an SVG tile", () => {
    const tile = decodeURIComponent(watermarkTile(["<A & B>", "t"], false));
    expect(tile).toContain("&lt;A &amp; B&gt;");
    expect(tile).not.toContain("<A & B>");
  });

  it("puts the label and the time on their own centred lines", () => {
    const svg = decodeURIComponent(watermarkTile(["Amy", "10:00"], false));
    expect(svg.match(/<tspan/g)).toHaveLength(2);
    expect(svg).toContain('text-anchor="middle"');
  });

  it("grows the tile with the text so long names are not cut off", () => {
    const [shortW, shortH] = size(watermarkTile(["Amy", "10:00"], false));
    const long = "研发中心·基础架构部·张三丰 · zhangsanfeng-0001";
    const [longW, longH] = size(watermarkTile([long, "10:00"], false));
    expect(longW).toBeGreaterThan(shortW);
    expect(longH).toBeGreaterThan(shortH);
    // The rotated text fits: its width along the slope stays inside the tile.
    expect(longW).toBeGreaterThan(long.length * 10);
  });

  it("draws only when the company turned it on", async () => {
    const me = vi.spyOn(enterpriseApi, "me").mockResolvedValue({
      ...ME,
      watermark: true,
      watermark_label: "Amy · u1",
    });
    render(<EnterpriseWatermark enterprise />);
    const layer = await screen.findByTestId("enterprise-watermark");
    expect(layer.style.pointerEvents).toBe("none");
    expect(layer.dataset.label).toBe("Amy · u1");
    expect(me).toHaveBeenCalledOnce();
  });

  it("stays away elsewhere or when off", async () => {
    const me = vi
      .spyOn(enterpriseApi, "me")
      .mockResolvedValue({ ...ME, watermark: false, watermark_label: "x" });
    const { rerender } = render(<EnterpriseWatermark enterprise={false} />);
    expect(me).not.toHaveBeenCalled();
    rerender(<EnterpriseWatermark enterprise />);
    await waitFor(() => expect(me).toHaveBeenCalled());
    expect(screen.queryByTestId("enterprise-watermark")).toBeNull();
  });

  it("picks up the switch when the window comes back", async () => {
    const me = vi
      .spyOn(enterpriseApi, "me")
      .mockResolvedValueOnce({ ...ME, watermark: false, watermark_label: "x" })
      .mockResolvedValue({ ...ME, watermark: true, watermark_label: "Amy" });
    render(<EnterpriseWatermark enterprise />);
    await waitFor(() => expect(me).toHaveBeenCalledOnce());
    expect(screen.queryByTestId("enterprise-watermark")).toBeNull();
    act(() => {
      window.dispatchEvent(new Event("focus"));
    });
    expect(await screen.findByTestId("enterprise-watermark")).toBeTruthy();
  });

  it("reads the switch again every few minutes", async () => {
    vi.useFakeTimers();
    const me = vi
      .spyOn(enterpriseApi, "me")
      .mockResolvedValueOnce({ ...ME, watermark: true, watermark_label: "Amy" })
      .mockResolvedValue({ ...ME, watermark: false, watermark_label: "Amy" });
    render(<EnterpriseWatermark enterprise />);
    await act(async () => {
      await Promise.resolve();
    });
    expect(screen.getByTestId("enterprise-watermark")).toBeTruthy();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5 * 60_000);
    });
    expect(me).toHaveBeenCalledTimes(2);
    expect(screen.queryByTestId("enterprise-watermark")).toBeNull();
  });
});

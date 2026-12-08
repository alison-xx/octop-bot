import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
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

describe("EnterpriseWatermark", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("escapes the label into an SVG tile", () => {
    const tile = decodeURIComponent(watermarkTile("<A & B>", false));
    expect(tile).toContain("&lt;A &amp; B&gt;");
    expect(tile).not.toContain("<A & B>");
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
});

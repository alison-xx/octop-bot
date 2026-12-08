import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { OCTOP_VERSION } from "../../octopVersion";

const updateStatus = vi.hoisted(() => ({
  current: null as { current_version?: string } | null,
}));

vi.mock("react-router-dom", () => ({ useNavigate: () => vi.fn() }));
vi.mock("../../hooks/useCurrentUser", () => ({ useCurrentUser: () => null }));
vi.mock("../../hooks/useUpdateStatus", () => ({
  useUpdateStatus: () => ({ status: updateStatus.current }),
}));

import CurrentVersionBadge from "./index";

describe("CurrentVersionBadge", () => {
  beforeEach(() => {
    updateStatus.current = null;
  });

  it("shows the upstream Octop version, not Octop Bot's own", () => {
    updateStatus.current = { current_version: "1.0.7" };
    render(<CurrentVersionBadge />);
    expect(screen.getByText(`v${OCTOP_VERSION}`)).toBeInTheDocument();
    expect(screen.queryByText("v1.0.7")).not.toBeInTheDocument();
  });

  it("renders nothing until the update status has loaded", () => {
    const { container } = render(<CurrentVersionBadge />);
    expect(container).toBeEmptyDOMElement();
  });
});

/**
 * ExtractionPanel.test.tsx — the backlog hint says when distillation runs on its own.
 */

import "@testing-library/jest-dom/vitest";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { App } from "antd";

vi.mock("../../../../api/modules/memoryDashboard", () => ({
  memoryDashboardApi: {
    extractionStatus: vi.fn(),
    startExtraction: vi.fn(),
  },
}));

import { memoryDashboardApi } from "../../../../api/modules/memoryDashboard";
import ExtractionPanel from "./ExtractionPanel";

const api = vi.mocked(memoryDashboardApi, true);

beforeEach(() => {
  vi.clearAllMocks();
  api.extractionStatus.mockResolvedValue({
    pending_events: 7,
    pending_sessions: 2,
    latest_pending_at: null,
    job: null,
  });
});

describe("<ExtractionPanel />", () => {
  it("names the quiet window in idle mode", async () => {
    render(
      <App>
        <ExtractionPanel agentId="A1" idleSeconds={300} />
      </App>,
    );
    expect(
      await screen.findByText(/对话安静 5 分钟后会自动提炼/),
    ).toBeVisible();
  });

  it("names the fixed interval when the expert distills on a schedule", async () => {
    render(
      <App>
        <ExtractionPanel agentId="A1" intervalSeconds={21600} />
      </App>,
    );
    expect(await screen.findByText(/每 6 小时自动提炼一次/)).toBeVisible();
  });

  it("uses minutes for short intervals", async () => {
    render(
      <App>
        <ExtractionPanel agentId="A1" intervalSeconds={1800} />
      </App>,
    );
    expect(await screen.findByText(/每 30 分钟自动提炼一次/)).toBeVisible();
  });
});

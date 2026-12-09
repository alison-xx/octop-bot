/**
 * MemoryPipelineEmpty.test.tsx — guided empty state for tree / atom list.
 *
 * Coverage:
 *   - raw material present -> "no long-term memory yet" copy with raw count
 *   - pending candidates append the review suffix
 *   - undistilled backlog -> "distill now" starts an on-demand run
 *   - zero raw events -> plain "start chatting" empty
 *   - stats failure degrades to the no-raw empty (never crashes)
 */

import "@testing-library/jest-dom/vitest";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { App } from "antd";

import { statsCountsFixture } from "../../../../test/memoryFixtures";

vi.mock("../../../../api/modules/memoryDashboard", () => ({
  memoryDashboardApi: {
    statsCounts: vi.fn(),
    extractionStatus: vi.fn(),
    startExtraction: vi.fn(),
  },
}));

import { memoryDashboardApi } from "../../../../api/modules/memoryDashboard";
import MemoryPipelineEmpty from "./MemoryPipelineEmpty";

const api = vi.mocked(memoryDashboardApi, true);

const idle = {
  pending_events: 0,
  pending_sessions: 0,
  latest_pending_at: null,
  job: null,
};

beforeEach(() => {
  vi.clearAllMocks();
  api.extractionStatus.mockResolvedValue(idle);
});

describe("<MemoryPipelineEmpty />", () => {
  it("explains distillation when raw material exists but atoms don't", async () => {
    api.statsCounts.mockResolvedValue(
      statsCountsFixture({ raw_events: 42, atoms: 0, candidates_pending: 0 }),
    );

    render(<MemoryPipelineEmpty agentId="A1" />);

    await waitFor(() => {
      expect(screen.getByText("还没有长期记忆")).toBeInTheDocument();
    });
    expect(screen.getByText(/已记下 42 条对话记忆/)).toBeInTheDocument();
    expect(screen.queryByText(/记忆草稿等你确认/)).not.toBeInTheDocument();
    expect(api.statsCounts).toHaveBeenCalledWith("A1");
  });

  it("appends the pending-review suffix when candidates are waiting", async () => {
    api.statsCounts.mockResolvedValue(
      statsCountsFixture({ raw_events: 42, atoms: 0, candidates_pending: 3 }),
    );

    render(<MemoryPipelineEmpty agentId="A1" />);

    await waitFor(() => {
      expect(screen.getByText(/另有 3 条记忆草稿等你确认/)).toBeInTheDocument();
    });
  });

  it("offers to distill the undistilled backlog on demand", async () => {
    api.statsCounts.mockResolvedValue(
      statsCountsFixture({ raw_events: 42, atoms: 0, candidates_pending: 0 }),
    );
    api.extractionStatus.mockResolvedValue({
      ...idle,
      pending_events: 42,
      pending_sessions: 3,
    });
    api.startExtraction.mockResolvedValue({
      pending_events: 42,
      pending_sessions: 3,
      latest_pending_at: null,
      job: {
        phase: "done",
        total_sessions: 3,
        total_events: 42,
        done_sessions: 3,
        remaining_sessions: 0,
        error: "",
        started_at: 1,
        finished_at: 2,
      },
    });
    const onExtracted = vi.fn();

    render(
      <App>
        <MemoryPipelineEmpty agentId="A1" onExtracted={onExtracted} />
      </App>,
    );

    const button = await screen.findByRole("button", { name: "立即提炼" });
    expect(
      screen.getByText("42 条对话记忆还没提炼成长期记忆"),
    ).toBeInTheDocument();
    fireEvent.click(button);

    await waitFor(() => expect(api.startExtraction).toHaveBeenCalledWith("A1"));
  });

  it("shows the start-chatting empty when nothing was captured yet", async () => {
    api.statsCounts.mockResolvedValue(
      statsCountsFixture({ raw_events: 0, atoms: 0, candidates_pending: 0 }),
    );

    render(<MemoryPipelineEmpty agentId="A1" />);

    await waitFor(() => {
      expect(screen.getByText(/还没有记忆。开始对话后/)).toBeInTheDocument();
    });
  });

  it("degrades to the plain empty when stats loading fails", async () => {
    api.statsCounts.mockRejectedValue(new Error("boom"));

    render(<MemoryPipelineEmpty agentId="A1" />);

    await waitFor(() => {
      expect(screen.getByText(/还没有记忆。开始对话后/)).toBeInTheDocument();
    });
  });
});

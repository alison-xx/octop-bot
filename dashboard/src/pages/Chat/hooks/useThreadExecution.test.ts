import { renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import * as requestModule from "../../../api/request";
import { useThreadExecution } from "./useThreadExecution";

afterEach(() => vi.restoreAllMocks());

describe("useThreadExecution", () => {
  it("does not ask the server about a chat that is still pending", () => {
    const request = vi
      .spyOn(requestModule, "request")
      .mockResolvedValue({ phase: "idle" });
    renderHook(() => useThreadExecution("a1", "__pending__"));
    expect(request).not.toHaveBeenCalled();

    renderHook(() => useThreadExecution("a1", "thr_1"));
    expect(request).toHaveBeenCalledWith("/agents/a1/threads/thr_1/execution");
  });
});

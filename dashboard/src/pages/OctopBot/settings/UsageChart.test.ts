import { describe, expect, it } from "vitest";
import { tickIndexes, trimLeadingEmpty } from "./UsageChart";

const days = (totals: number[]) =>
  totals.map((total_tokens, i) => ({ key: String(i), total_tokens }));

describe("trimLeadingEmpty", () => {
  it("starts at the first bucket with use", () => {
    const points = days([...Array(19).fill(0), ...Array(11).fill(5)]);
    expect(trimLeadingEmpty(points).map((p) => p.key)[0]).toBe("19");
    expect(trimLeadingEmpty(points)).toHaveLength(11);
  });

  it("keeps at least seven buckets", () => {
    const points = days([...Array(28).fill(0), 3, 4]);
    expect(trimLeadingEmpty(points)).toHaveLength(7);
  });

  it("keeps every bucket when the first one has use or none do", () => {
    expect(trimLeadingEmpty(days([1, 0, 2]))).toHaveLength(3);
    expect(trimLeadingEmpty(days([0, 0, 0]))).toHaveLength(3);
  });
});

describe("tickIndexes", () => {
  it("labels every bucket in a short range", () => {
    expect(tickIndexes(7)).toEqual([0, 1, 2, 3, 4, 5, 6]);
  });

  it("spaces labels evenly back from the latest bucket", () => {
    expect(tickIndexes(30)).toEqual([5, 11, 17, 23, 29]);
    expect(tickIndexes(11)).toEqual([0, 2, 4, 6, 8, 10]);
    expect(tickIndexes(24)).toEqual([3, 8, 13, 18, 23]);
  });
});

import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { frame, stubFetch, timelineOf } from "./testkit";
import { TIMELINE_MIN_MS, useTimeline } from "./useTimeline";

const answer = { "GET /work-items/w1/timeline": [200, timelineOf([frame(1, "2026-10-24T01:00:00Z")])] as [number, unknown] };
beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: false }));
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });
const reads = (calls: ReturnType<typeof stubFetch>) => calls.filter((c) => c.path === "/work-items/w1/timeline").length;

describe("useTimeline", () => {
  it("reads once on load and holds resolved frames", async () => {
    const calls = stubFetch(answer);
    const { result } = renderHook(({ v }) => useTimeline("w1", v), { initialProps: { v: "1" } });
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(reads(calls)).toBe(1);
    expect(result.current).toMatchObject({ state: "ready", frames: [{ seq: 1, atMs: Date.parse("2026-10-24T01:00:00Z") }] });
  });
  it.each([
    ["inside the window waits for it", 3_000, 0, 1],
    ["after the window reads at once", TIMELINE_MIN_MS, 0, 2],
    ["inside the window, then the rest of it, reads once more", 3_000, TIMELINE_MIN_MS - 3_000, 2],
  ])("a new version %s", async (_id, first, then, want) => {
    const calls = stubFetch(answer);
    const { rerender } = renderHook(({ v }) => useTimeline("w1", v), { initialProps: { v: "1" } });
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    await act(async () => { await vi.advanceTimersByTimeAsync(first); });
    rerender({ v: "2" });
    await act(async () => { await vi.advanceTimersByTimeAsync(then); });
    expect(reads(calls)).toBe(want);
  });
  it("answers loading for another item until its own read lands", async () => {
    stubFetch({ ...answer, "GET /work-items/w2/timeline": [200, timelineOf([frame(2, "2026-10-24T02:00:00Z")])] });
    const { result, rerender } = renderHook(({ id }) => useTimeline(id, "1"), { initialProps: { id: "w1" } });
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    rerender({ id: "w2" });
    expect(result.current.state).toBe("loading");
  });
  it("is failed when the read is refused and nothing was held", async () => {
    stubFetch({ "GET /work-items/w1/timeline": [404, { detail: "no" }] });
    const { result } = renderHook(() => useTimeline("w1", "1"));
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(result.current.state).toBe("failed");
  });
});

import { describe, expect, it } from "vitest";
import { frame, span, timelineOf } from "./testkit";
import { FOLD_PX, MIN_PX, SNAP_MS, layoutOf, momentAtX, momentWords, snapEnd, stepFrame, summaryLine, visitAt, xAtTime } from "./barLayout";
import { resolve, type Timeline, type Visit } from "./timeline";

const at = (min: number) => new Date(2026, 9, 24, 0, min).toISOString();
const ms = (min: number) => Date.parse(at(min));
const seg = (kind: "working" | "you", a: number, b: number | null, sa: number, sb: number | null) => ({ kind, ...span(at(a), b == null ? null : at(b), sa, sb) });
const visit = (node: string, n: number, of: number, a: number, b: number | null, sa: number, sb: number | null, over: Partial<Visit> = {}): Visit =>
  ({ node_id: node, number: n, of, send_back: false, open: b == null, ...span(at(a), b == null ? null : at(b), sa, sb), segments: [seg("working", a, b, sa, sb)], marks: [], idle: [], ...over });

// plan 0-10, paused 10-400 (6h 30m), implementation 400-410 and 420-480 (a second, send-back visit), verification 480-
const tl: Timeline = timelineOf(
  [frame(1, at(0)), frame(2, at(10), { type: "paused", display_status: "paused", current_node_id: "plan" }), frame(3, at(400), { current_node_id: "implementation" }), frame(4, at(480), { current_node_id: "verification" })],
  {
    visits: [visit("plan", 1, 1, 0, 10, 1, 2), visit("implementation", 1, 2, 400, 410, 3, 3), visit("implementation", 2, 2, 420, 480, 3, 4, { send_back: true, marks: [{ session_id: "s1", node_id: "implementation", hook_point: "implementation.work.code", round: 2, attempt: 1, status: null, ...span(at(430), null, 3, null) }], idle: [{ ...span(at(440), at(475), 3, 4), seconds: 2100 }] }), visit("verification", 1, 1, 480, null, 4, null)],
    quiet: [{ kind: "paused", ...span(at(10), at(400), 2, 3), seconds: 23_400 }],
    ticks: [{ seq: 3, index: 3, at: at(405), node_id: "implementation", task: 1, total: 3, title: "write it" }],
  },
);
const frames = resolve(tl.frames);
const L = layoutOf(tl, frames, 600, ms(500));

describe("layoutOf", () => {
  it("folds a quiet stretch over 30 minutes to a fixed piece and scales the rest to the width", () => {
    const folded = L.pieces.filter((p) => p.folded);
    expect(folded.map((p) => [p.kind, p.w])).toEqual([["paused", FOLD_PX]]);
    expect(L.pieces.reduce((s, p) => s + p.w, 0)).toBeCloseTo(600, 3);
    expect(L.pieces.every((p) => p.w >= MIN_PX - 1e-9)).toBe(true);
    expect(L.pieces.map((p) => p.x)).toEqual([...L.pieces.map((p) => p.x)].sort((a, b) => a - b));
  });
  // The line is 30 minutes: 15 draws to scale, 45 folds (a threshold of 3 hours would keep the second to scale).
  it.each([[15, false], [45, true]])("a quiet stretch of %i minutes folds: %s", (mins, folds) => {
    const q = layoutOf({ ...tl, quiet: [{ ...tl.quiet[0], ...span(at(10), at(10 + mins), 2, 3), seconds: mins * 60 }], visits: [visit("plan", 1, 1, 0, 10, 1, 2), visit("implementation", 1, 1, 10 + mins, null, 3, null)] }, frames.slice(0, 2), 600, ms(10 + mins + 30));
    expect(q.pieces.some((p) => p.folded)).toBe(folds);
  });
  it("draws the send-back, the tick, the inner mark and the idle piece at their times", () => {
    expect(L.sendBacks).toHaveLength(1);
    expect(L.sendBacks[0].x).toBeCloseTo(xAtTime(L, ms(420)), 3);
    expect(L.ticks[0].x).toBeCloseTo(xAtTime(L, ms(405)), 3);
    expect(L.marks.map((m) => m.x)).toEqual([expect.closeTo(xAtTime(L, ms(430)), 3)]);
    expect(L.idles[0]).toMatchObject({ x: expect.closeTo(xAtTime(L, ms(440)), 3), words: "quiet 35m" });
  });
  it("tolerates a width of zero", () => {
    const z = layoutOf(tl, frames, 0, ms(500));
    expect(z.pieces.every((p) => Number.isFinite(p.x) && Number.isFinite(p.w))).toBe(true);
  });
});

describe("momentAtX", () => {
  it("maps a position to the newest frame at or before its time, with the pointer's time", () => {
    const m = momentAtX(L, frames, xAtTime(L, ms(450)));
    expect(m.seq).toBe(3);
    expect(m.ms).toBeCloseTo(ms(450), -3);
  });
  it("lands on the start of a folded piece", () => {
    const p = L.pieces.find((q) => q.folded)!;
    expect(momentAtX(L, frames, p.x + p.w / 2)).toEqual({ seq: 2, ms: ms(10) });
  });
});

describe("the words", () => {
  it("summarises the visit under the handle", () => {
    // seq 3, not 4: implementation's visit 2 ends at `end_seq` 4, and `seq < end_seq` is what puts a seq inside a visit.
    expect(summaryLine(tl, frames, { seq: 3, ms: ms(470) }, ms(500))).toBe("implementation · visit 2 of 2 · round 2 · 50m, last event 1h 10m ago");
  });
  it.each([
    ["inside a quiet stretch, with its whole length", { seq: 2, ms: ms(100) }, "paused 1h 30m of 6h 30m"],
    ["now, in the open visit", null, "verification · visit 1 of 1 · 20m, last event 20m ago"],
  ])("summarises %s", (_n, m, want) => expect(summaryLine(tl, frames, m, ms(500))).toBe(want));
  it.each([
    ["an event", "plan started", { seq: 1, ms: ms(0) }, "24 Oct 00:00, plan started, event 1 of 4", tl],
    ["a send-back's first moment", "sent back", { seq: 3, ms: ms(400) }, "24 Oct 06:40, sent back to implementation, event 3 of 4", tl],
    ["a folded stretch", "folded", { seq: 2, ms: ms(100) }, "24 Oct 01:40, paused 6h 30m, folded, event 2 of 4", tl],
    ["a fork", "retried", { seq: 4, ms: ms(480) }, "24 Oct 08:00, retried from here, event 4 of 4", { ...tl, changes: [{ kind: "fork" as const, seq: 4, index: 4, at: at(480) }] }],
  ])("names %s for a screen reader, with its place among the events", (_n, _id, m, want, t) => {
    expect(momentWords(t, frames, m)).toBe(want);
  });
  it("snaps the clock's end to 30 s, never earlier, so a running item's blocks do not rescale every second", () => {
    expect(snapEnd(ms(0) + 1)).toBe(ms(0) + SNAP_MS);
    expect(snapEnd(ms(0) + SNAP_MS)).toBe(ms(0) + SNAP_MS);
    expect(snapEnd(ms(0) + SNAP_MS + 999)).toBe(ms(0) + 2 * SNAP_MS);
  });
  it("finds the visit a seq falls in", () => {
    expect(visitAt(tl, 3)?.number).toBe(2);
  });
});

describe("stepFrame", () => {
  const f = (seq: number) => frames.find((x) => x.seq === seq)!;
  it.each([["ArrowLeft", 3, 2], ["ArrowRight", 3, 4], ["Home", 3, 1], ["PageDown", 3, 4], ["PageUp", 4, 3]])("%s from seq %i goes to %i", (key, from, to) => {
    expect((stepFrame(frames, tl, f(from), key) as { seq: number }).seq).toBe(to);
  });
  it("End is now, and ArrowRight past the last frame stays put", () => {
    expect(stepFrame(frames, tl, f(4), "End")).toBe("now");
    expect(stepFrame(frames, tl, f(4), "ArrowRight")).toBe(f(4));
  });
  it("ignores another key", () => expect(stepFrame(frames, tl, f(2), "a")).toBeNull());
});

import { describe, expect, it } from "vitest";
import { frame, span, timelineOf } from "./testkit";
import { FOLD_PX, MIN_PX, layoutOf, momentAtX, momentWords, snapEnd, stepFrame, summaryLine, visitAt, xAtTime } from "./barLayout";
import { resolve, type SegKind, type Timeline, type Visit } from "./timeline";

const at = (min: number) => new Date(2026, 9, 24, 0, min).toISOString();
const ms = (min: number) => Date.parse(at(min));
const seg = (kind: SegKind, a: number, b: number | null, sa: number, sb: number | null) => ({ kind, ...span(at(a), b == null ? null : at(b), sa, sb) });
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
  // The line is "over 30 minutes", as the server's rule (src/kraft/timeline.py): 30 draws to scale, 31 folds. 29 and 31
  // pin the number, 30 pins `>` against `>=`; 15 and 45 stay as the far cases.
  it.each([[15, false], [29, false], [30, false], [31, true], [45, true]])("a quiet stretch of %i minutes folds: %s", (mins, folds) => {
    const q = layoutOf({ ...tl, quiet: [{ ...tl.quiet[0], ...span(at(10), at(10 + mins), 2, 3), seconds: mins * 60 }], visits: [visit("plan", 1, 1, 0, 10, 1, 2), visit("implementation", 1, 1, 10 + mins, null, 3, null)] }, frames.slice(0, 2), 600, ms(10 + mins + 30));
    expect(q.pieces.some((p) => p.folded)).toBe(folds);
  });
  // A long wait at a gate or for a slot folds like a quiet stretch, keeping its colour; running and failed time never
  // folds. Same "over 30 minutes" line: 30 stays to scale.
  it.each([["you", 31, true], ["waiting", 31, true], ["you", 30, false], ["working", 120, false], ["failed", 120, false]] as const)("a %s block of %i minutes folds: %s", (kind, mins, folds) => {
    const v = visit("verification", 1, 1, 0, null, 1, null, { segments: [seg("working", 0, 5, 1, 2), seg(kind, 5, 5 + mins, 2, 3), seg("working", 5 + mins, null, 3, null)] });
    const q = layoutOf({ ...tl, quiet: [], visits: [v] }, frames, 600, ms(5 + mins + 10));
    const p = q.pieces.find((x) => x.kind === kind && x.startMs === ms(5))!;
    expect([p.folded, p.w === FOLD_PX]).toEqual([folds, folds]);
    expect(q.pieces.reduce((s, x) => s + x.w, 0)).toBeCloseTo(600, 3);
  });
  it("draws a send-back that ends a folded wait after the chip, not before it", () => {
    const q = layoutOf({ ...tl, quiet: [], visits: [visit("verification", 1, 1, 0, 65, 1, 2, { segments: [seg("working", 0, 5, 1, 2), seg("you", 5, 65, 2, 2)] }), visit("implementation", 2, 2, 65, null, 2, null, { send_back: true })] }, frames, 600, ms(80));
    const chip = q.pieces.find((p) => p.folded)!;
    expect(q.sendBacks[0].x).toBeCloseTo(chip.x + chip.w, 3);
  });
  it("draws the send-back, the tick, the inner mark and the idle piece at their times", () => {
    expect(L.sendBacks).toHaveLength(1);
    expect(L.sendBacks[0].x).toBeCloseTo(xAtTime(L, ms(420)), 3);
    expect(L.ticks[0].x).toBeCloseTo(xAtTime(L, ms(405)), 3);
    expect(L.marks.map((m) => m.x)).toEqual([expect.closeTo(xAtTime(L, ms(430)), 3)]);
    expect(L.idles[0]).toMatchObject({ x: expect.closeTo(xAtTime(L, ms(440)), 3), words: "quiet 35m" });
  });
  it("draws a fork where its change happened, and nothing for a change of another kind", () => {
    const f = layoutOf({ ...tl, changes: [{ kind: "fork", seq: 3, index: 3, at: at(450) }, { kind: "revision", seq: 3, index: 3, at: at(460) }] }, frames, 600, ms(500));
    expect(f.forks).toHaveLength(1);
    expect(f.forks[0].x).toBeCloseTo(xAtTime(f, ms(450)), 3);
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
  // Pointer capture lets a drag leave the bar: the time stays between its two ends, never in the future or before the start.
  it.each([["past the right edge", L.width + 200, { seq: 4, ms: ms(500) }], ["past the left edge", -50, { seq: 1, ms: ms(0) }]])("clamps a drag %s to the bar's ends", (_n, x, want) => {
    expect(momentAtX(L, frames, x)).toEqual(want);
  });
  it("lands on now past the right end of a strip that ends in a folded wait", () => {
    const q = layoutOf({ ...tl, visits: [...tl.visits.slice(0, 3), { ...tl.visits[3], segments: [seg("you", 480, null, 4, null)] }] }, frames, 600, ms(560));
    expect(q.pieces.at(-1)!.folded).toBe(true);
    expect(momentAtX(q, frames, q.width + 10)).toEqual({ seq: 4, ms: ms(560) });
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
    // The words fold on the bar's own line, "over 30 minutes": 30 is drawn to scale and says no "folded", 31 does.
    ["a quiet stretch of exactly 30 minutes", "30m", { seq: 2, ms: ms(20) }, "24 Oct 00:20, paused, event 2 of 4", { ...tl, quiet: [{ ...tl.quiet[0], ...span(at(10), at(40), 2, 3), seconds: 1800 }] }],
    ["a quiet stretch of 31 minutes", "31m", { seq: 2, ms: ms(20) }, "24 Oct 00:20, paused 31m, folded, event 2 of 4", { ...tl, quiet: [{ ...tl.quiet[0], ...span(at(10), at(41), 2, 3), seconds: 1860 }] }],
    ["a folded wait for a person", "needs you", { seq: 3, ms: ms(440) }, "24 Oct 07:20, needs you 1h, folded, event 3 of 4", { ...tl, visits: [...tl.visits.slice(0, 2), { ...tl.visits[2], send_back: false, segments: [seg("you", 420, 480, 3, 4)] }, tl.visits[3]] }],
    // Only the wait's first event says so: an event inside it keeps its own words.
    ["an event inside a folded wait", "inside", { seq: 4, ms: ms(480) }, "24 Oct 08:00, verification started, event 4 of 4", { ...tl, visits: [...tl.visits.slice(0, 2), { ...tl.visits[2], send_back: false, ...span(at(420), at(490), 3, 5), segments: [seg("you", 420, 480, 3, 5)] }] }],
    // A wait that starts mid-write (seq 2.5) is said on the first frame after it starts.
    ["a folded wait that starts mid-write", "mid-write", { seq: 3, ms: ms(440) }, "24 Oct 07:20, needs you 1h, folded, event 3 of 4", { ...tl, visits: [...tl.visits.slice(0, 2), { ...tl.visits[2], send_back: false, segments: [seg("you", 420, 480, 2.5, 4)] }, tl.visits[3]] }],
    ["a fork", "retried", { seq: 4, ms: ms(480) }, "24 Oct 08:00, retried from here, event 4 of 4", { ...tl, changes: [{ kind: "fork" as const, seq: 4, index: 4, at: at(480) }] }],
  ])("names %s for a screen reader, with its place among the events", (_n, _id, m, want, t) => {
    expect(momentWords(t, frames, m)).toBe(want);
  });
  // A mark belongs to the one event it sits on: the frames around it say nothing of it.
  describe("a send-back's and a fork's marks sit on their own event only", () => {
    const five = resolve([frame(1, at(0)), frame(2, at(10)), frame(3, at(20), { current_node_id: "implementation" }), frame(4, at(30), { type: "agent_done" }), frame(5, at(40), { type: "gate_requested" })]);
    const marked = timelineOf(five.map(({ atMs: _a, sessions: _s, children: _c, ...rest }) => rest as never), {
      visits: [visit("plan", 1, 1, 0, 20, 1, 3), visit("implementation", 2, 2, 20, null, 3, null, { send_back: true })],
      changes: [{ kind: "fork", seq: 2, index: 2, at: at(10) }],
    });
    it.each([
      ["the event that began the send-back's visit", 3, "sent back to implementation"],
      ["the next event inside that visit", 4, "agent done"],
      ["the event that forked", 2, "retried from here"],
      ["the event before the fork", 1, "plan started"],
    ])("%s", (_n, seq, want) => {
      expect(momentWords(marked, five, { seq, ms: ms(seq * 10 - 10) })).toContain(`, ${want}, `);
    });
  });
  it("snaps the clock's end to 30 s, never earlier, so a running item's blocks do not rescale every second", () => {
    expect(snapEnd(ms(0) + 1)).toBe(ms(0) + 30_000);
    expect(snapEnd(ms(0) + 30_000)).toBe(ms(0) + 30_000);
    expect(snapEnd(ms(0) + 30_999)).toBe(ms(0) + 60_000);
  });
  it("finds the visit a seq falls in", () => {
    expect(visitAt(tl, 3)?.number).toBe(2);
  });
});

describe("stepFrame", () => {
  const f = (seq: number) => frames.find((x) => x.seq === seq)!;
  it.each([["ArrowLeft", 3, 2], ["ArrowLeft", 4, 3], ["ArrowRight", 2, 3], ["Home", 3, 1], ["PageUp", 4, 3]])("%s from seq %i goes to %i", (key, from, to) => {
    expect((stepFrame(frames, tl, f(from), key) as { seq: number }).seq).toBe(to);
  });
  // The newest frame is the present: landing on it is going to now, or the page would look like now and be "looking".
  it.each([["End", 2], ["ArrowRight", 3], ["ArrowRight", 4], ["PageDown", 3]])("%s from seq %i is now and not a look at the newest frame", (key, from) => {
    expect(stepFrame(frames, tl, f(from), key)).toBe("now");
  });
  it("ignores another key", () => expect(stepFrame(frames, tl, f(2), "a")).toBeNull());
});

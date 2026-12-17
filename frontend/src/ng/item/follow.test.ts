import { describe, expect, it } from "vitest";
import { echoOf, followNode, runStart } from "./follow";
import { frame, SLICED, span, timelineOf, V1 } from "./testkit";
import { resolve } from "./timeline";

const at = (min: number) => new Date(2026, 9, 24, 0, min).toISOString();
const visit = (node_id: string, a: number, b: number | null, seqA: number, seqB: number | null, marks: object[] = []) =>
  ({ node_id, number: 1, of: 1, send_back: false, open: b == null, ...span(at(a), b == null ? null : at(b), seqA, seqB), segments: [], marks, idle: [] }) as never;
const frames = [
  frame(1, at(0), { current_node_id: "plan" }),
  frame(2, at(30), { pending_gate: "plan_approval", current_node_id: "plan_approval", display_status: "needs_you" }),
  frame(3, at(40), { type: "paused", status: "paused", display_status: "paused", current_node_id: "plan_approval", pending_gate: null }),
  frame(5, at(300), { current_node_id: "verification" }),
  frame(6, at(310), { pending_gate: "plan_approval", current_node_id: "verification", display_status: "needs_you" }),
];
const tl = timelineOf(frames, {
  visits: [visit("plan", 0, 30, 1, 2), visit("plan_approval", 30, 40, 2, 3), visit("verification", 300, null, 5, null)],
  quiet: [{ kind: "paused", ...span(at(40), at(300), 3, 5), seconds: 15_600 }],
});
const whole = resolve(frames);
const f = (seq: number) => whole.find((x) => x.seq === seq)!;

describe("followNode", () => {
  it.each([
    ["inside a visit", 1, undefined, "plan"],
    ["a gate waiting for you", 2, undefined, "plan_approval"],
    ["a folded stretch with nothing running: the last node the item was in", 3, "verification", "plan_approval"],
    ["the next visit's first event", 5, undefined, "verification"],
    ["a gate waiting while another node's visit is open: the gate wins", 6, undefined, "plan_approval"],
  ])("%s", (_id, seq, stay, want) => expect(followNode(tl, f(seq), stay)).toBe(want));

  it("reads the visit the moment is inside, not the one that began last", () => {
    // `plan` runs from event 1 to 10 and `plan_approval` is a short visit inside it: at event 6 the node is `plan`.
    const nested = timelineOf(frames, { visits: [visit("plan", 0, 60, 1, 10), visit("plan_approval", 5, 6, 3, 4)] });
    expect(followNode(nested, f(5))).toBe("plan");
  });
  it("skips a node the moment's chain did not have and has no answer when none is left", () => {
    const old = resolve([frame(1, at(0), { chain: { template_id: "t", nodes: [V1[1]] } })])[0];
    expect(followNode(timelineOf([frame(1, at(0))], { visits: [visit("plan", 0, null, 1, null)] }), old)).toBeUndefined();
    expect(followNode(timelineOf([frame(1, at(0))], { visits: [visit("plan", 0, null, 1, null)] }), old, "plan_approval")).toBe("plan_approval");
  });
  it("follows a slice group's body node as the group", () => {
    const g = resolve([frame(1, at(0), { chain: { template_id: "t", nodes: SLICED } })])[0];
    expect(followNode(timelineOf([frame(1, at(0))], { visits: [visit("slices.implementation", 0, null, 1, null)] }), g)).toBe("slices");
  });
});

describe("runStart", () => {
  const passes = (n: number) => Array.from({ length: n }, (_, i) => ({ pass: i + 1 }));
  const fr = [
    frame(1, at(0), { current_node_id: "verification" }),
    frame(4, at(60), { node_passes: { verification: passes(2) } }),
    frame(6, at(90), { node_passes: { verification: passes(2) }, gate_rounds: { plan_approval: [{}, {}] } as never }),
  ];
  const mark = (session_id: string, hook_point: string, round: number, a: number, b: number, seqA: number, seqB: number) =>
    ({ session_id, node_id: "verification", hook_point, round, attempt: 1, status: "done", ...span(at(a), at(b), seqA, seqB) });
  const marks = [
    mark("a", "verification.checks.lint", 0, 1, 5, 1, 2),
    // The fix loop's repair carries the round it leads INTO (round index 1): it is not where round 2's own tasks start.
    mark("r", "verification.fix_loop.repair", 1, 62, 68, 4, 4),
    mark("b", "verification.checks.lint", 1, 70, 80, 5, 5),
  ];
  // An earlier pass has its own round index 1: round 2 of pass 2 is not found there.
  const early = mark("e", "verification.checks.lint", 1, 20, 30, 2, 2);
  const t2 = timelineOf(fr, { visits: [visit("verification", 0, null, 1, null, [marks[0], early, ...marks.slice(1)])] });
  const w = resolve(fr);
  it.each([
    ["pass 1 is the node's first visit", { pass: 1 }, 1],
    ["pass 2 is the first frame that lists two passes", { pass: 2 }, 4],
    ["round 2 starts at the first task of round index 1 and not at the repair that led into it", { pass: 2, round: 2 }, 6],
    ["round 1 of the first pass starts with the pass", { pass: 1, round: 1 }, 1],
    ["a gate's second round is the first frame that lists two", { gateRound: 2 }, 6],
    ["a pass nobody started has no first frame", { pass: 3 }, undefined],
  ] as [string, { pass?: number; round?: number; gateRound?: number }, number | undefined][])("%s", (_id, pick, seq) => expect(runStart(w, t2, pick.gateRound ? "plan_approval" : "verification", pick)?.seq).toBe(seq));
});

// Navigation runs in a transition: the address can show a value the bar wrote a beat late, after the bar has written a newer one.
describe("echoOf", () => {
  it.each([
    ["an at the bar wrote that the address shows late: the newer one is still in flight", [2, 3], 2, true, [3]],
    ["the newest one the bar wrote: nothing is left in flight", [3], 3, true, []],
    ["an at nobody wrote (Back or a pasted link) while nothing is in flight", [], 1, false, []],
    ["Back to now's own echo: the address with no at", [undefined], undefined, true, []],
    ["an address that skipped the first: it shows the second, and the first is over too", [2, 3], 3, true, []],
    ["the same at written twice: the first is the one consumed", [2, 3, 2], 2, true, [3, 2]],
  ])("%s", (_id, wrote, got, echo, rest) => expect(echoOf(wrote as never, got)).toEqual({ echo, rest }));
});

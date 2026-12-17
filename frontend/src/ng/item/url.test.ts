import { describe, expect, it } from "vitest";
import type { ChainNode } from "../../types";
import { SLICED } from "./testkit";
import { placeUrl, pushes, readAt, readPlace, stopPlace } from "./url";

const nodes: ChainNode[] = [
  { id: "plan", gate_after: null, tasks: ["plan.write.plan"], steps: [["plan.write.plan"]] },
  { id: "verification", gate_after: null, tasks: ["verification.checks.lint", "verification.checks.typecheck"], steps: [["verification.checks.lint", "verification.checks.typecheck"]] },
];
const gated: ChainNode[] = [...nodes, { id: "final_review", kind: "gate", gate_after: null, tasks: [], steps: [] }];
const q = (s: string) => new URLSearchParams(s);

describe("item URL", () => {
  it("writes the moment (?at=) after pass and round and readPlace leaves it to the item page", () => {
    const sel = { kind: "node", node: "verification" } as const;
    expect(placeUrl("w1", { node: "verification", sel, round: 2, pass: 1, at: 14 })).toBe("/work-items/w1/nodes/verification?round=2&pass=1&at=14");
    expect(placeUrl("w1", { sel: { kind: "chain" }, at: 14 })).toBe("/work-items/w1?at=14");
    expect(readPlace("verification", q("at=14&round=2"), nodes)).not.toHaveProperty("at");
  });
  it.each([["14", 14], ["0", undefined], ["-3", undefined], ["1.5", undefined], ["x", undefined], ["", undefined]])("reads ?at=%s as %s", (raw, want) => {
    expect(readAt(q(`at=${raw}`))).toBe(want);
  });
  it("reads node view, selection, tab and attempt", () => {
    expect(readPlace("verification", q("sel=verification.checks.lint&tab=log&attempt=2"), nodes)).toEqual({
      node: "verification",
      sel: { kind: "task", node: "verification", step: "checks", task: "lint" },
      tab: "log",
      attempt: 2,
    });
  });

  it("round-trips the sub-agent a task's log is filtered to, only with a task selected", () => {
    const sel = { kind: "task", node: "verification", step: "checks", task: "lint" } as const;
    const url = placeUrl("w1", { node: "verification", sel, tab: "log", agent: "a1" });
    expect(url).toContain("agent=a1");
    expect(readPlace("verification", new URLSearchParams(url.split("?")[1]), nodes)).toMatchObject({ sel, tab: "log", agent: "a1" });
    expect(placeUrl("w1", { node: "verification", sel: { kind: "node", node: "verification" }, agent: "a1" })).not.toContain("agent");
    expect(readPlace("verification", q("agent=a1"), nodes).agent).toBeUndefined();
  });

  it("reads and writes a fix loop's tasks, the task `<step>.<task>` in a loop of steps, only on a node that has a loop", () => {
    const looped: ChainNode[] = [{ ...nodes[1], fix_loop: "verification.fix_loop" }];
    expect(readPlace("verification", q("sel=verification.fix_loop.judge"), looped).sel).toEqual({ kind: "task", node: "verification", step: "fix_loop", task: "judge" });
    const deep = readPlace("verification", q("sel=verification.fix_loop.repair.fix"), looped);
    expect(deep.sel).toEqual({ kind: "task", node: "verification", step: "fix_loop", task: "repair.fix" });
    expect(placeUrl("w1", deep)).toBe("/work-items/w1/nodes/verification?sel=verification.fix_loop.repair.fix");
    expect(readPlace("verification", q("sel=verification.fix_loop.judge"), nodes).sel).toEqual({ kind: "node", node: "verification" });
  });

  it("reads and writes an on_failure handler's task, `<step>.<task>`, only one the node lists", () => {
    const handled: ChainNode[] = [{ ...nodes[1], on_failure: ["verification.on_failure.repair.fix"] }];
    const place = readPlace("verification", q("sel=verification.on_failure.repair.fix"), handled);
    expect(place.sel).toEqual({ kind: "task", node: "verification", step: "on_failure", task: "repair.fix" });
    expect(placeUrl("w1", place)).toBe("/work-items/w1/nodes/verification?sel=verification.on_failure.repair.fix");
    expect(readPlace("verification", q("sel=verification.on_failure.repair.other"), handled).sel).toEqual({ kind: "node", node: "verification" });
    // A step's and a task's own handler, under that step: the task `[<task>.]on_failure.<step>.<task>`.
    expect(readPlace("verification", q("sel=verification.checks.on_failure.again.rerun"), handled).sel).toEqual({ kind: "task", node: "verification", step: "checks", task: "on_failure.again.rerun" });
    expect(readPlace("verification", q("sel=verification.checks.lint.on_failure.main.fix"), handled).sel).toEqual({ kind: "task", node: "verification", step: "checks", task: "lint.on_failure.main.fix" });
    expect(readPlace("verification", q("sel=verification.checks.nope.on_failure.main.fix"), handled).sel).toEqual({ kind: "node", node: "verification" });
  });

  it.each([
    // Stopped inside the node's on_failure handler, which the chain does not show: the node opens on that task.
    ["verification.on_failure.repair.fix", "/work-items/w1/nodes/verification?sel=verification.on_failure.repair.fix"],
    ["verification.checks.lint.on_failure.main.fix", "/work-items/w1/nodes/verification?sel=verification.checks.lint.on_failure.main.fix"],
    // Any other stop selects the node on the chain, as before.
    ["verification.checks.lint", "/work-items/w1?sel=verification"],
    [null, "/work-items/w1?sel=verification"],
  ])("opens a stop on %s at %s", (task, want) => {
    const handled: ChainNode[] = [{ ...nodes[1], on_failure: ["verification.on_failure.repair.fix"] }];
    expect(placeUrl("w1", stopPlace({ node: "verification", task }, "verification", handled))).toBe(want);
  });

  it("reads and writes the document open over the page, so a shared link lands on it", () => {
    expect(readPlace(undefined, q("doc=d1"), nodes).doc).toBe("d1");
    expect(readPlace(undefined, q(""), nodes).doc).toBeUndefined();
    expect(placeUrl("w1", { sel: { kind: "chain" }, doc: "d1" })).toBe("/work-items/w1?doc=d1");
    // The search that opened it rides along, and means nothing without a document.
    expect(readPlace(undefined, q("doc=d1&q=cache+bound"), nodes)).toMatchObject({ doc: "d1", q: "cache bound" });
    expect(readPlace(undefined, q("q=cache"), nodes).q).toBeUndefined();
    expect(placeUrl("w1", { sel: { kind: "chain" }, doc: "d1", q: "cache bound" })).toBe("/work-items/w1?doc=d1&q=cache+bound");
    expect(placeUrl("w1", { sel: { kind: "chain" }, q: "cache" })).toBe("/work-items/w1");
  });

  it("knows a node's escalation task, which no step lists", () => {
    expect(readPlace("verification", q("sel=verification.escalation.escalation&tab=thread"), nodes).sel).toEqual({ kind: "task", node: "verification", step: "escalation", task: "escalation" });
  });

  it("round-trips the fix-loop round a node view shows, and reads no round that is not a count", () => {
    const sel = { kind: "task", node: "verification", step: "checks", task: "lint" } as const;
    expect(readPlace("verification", q("sel=verification.checks.lint&round=2"), nodes)).toMatchObject({ sel, round: 2 });
    expect(placeUrl("w1", { node: "verification", sel, round: 2 })).toBe("/work-items/w1/nodes/verification?sel=verification.checks.lint&round=2");
    for (const not of ["0", "1.5", "two"]) expect(readPlace("verification", q(`round=${not}`), nodes).round).toBeUndefined();
    // A round is a node view's: the chain view neither reads one nor writes one.
    expect(readPlace(undefined, q("round=2"), nodes).round).toBeUndefined();
    expect(placeUrl("w1", { sel: { kind: "chain" }, round: 2 })).toBe("/work-items/w1");
    // The pass of the node, which the round is counted in, travels the same way.
    expect(readPlace("verification", q("sel=verification.checks.lint&round=2&pass=1"), nodes)).toMatchObject({ sel, round: 2, pass: 1 });
    expect(placeUrl("w1", { node: "verification", sel, round: 2, pass: 1 })).toBe("/work-items/w1/nodes/verification?sel=verification.checks.lint&round=2&pass=1");
    for (const not of ["0", "1.5", "two"]) expect(readPlace("verification", q(`pass=${not}`), nodes).pass).toBeUndefined();
    expect(readPlace(undefined, q("pass=2"), nodes).pass).toBeUndefined();
    expect(placeUrl("w1", { sel: { kind: "chain" }, pass: 2 })).toBe("/work-items/w1");
  });

  it("round-trips a gate's reviewer as <gate>.auto_review, and reads it on no other node", () => {
    const sel = { kind: "task", node: "final_review", step: "auto_review", task: "auto_review" } as const;
    expect(readPlace("final_review", q("sel=final_review.auto_review&tab=log&attempt=2"), gated)).toMatchObject({ sel, tab: "log", attempt: 2 });
    expect(placeUrl("w1", { node: "final_review", sel, tab: "log", attempt: 2 })).toBe("/work-items/w1/nodes/final_review?sel=final_review.auto_review&tab=log&attempt=2");
    expect(readPlace("verification", q("sel=verification.auto_review"), gated).sel).toEqual({ kind: "node", node: "verification" });
  });

  it("reads a node inside a group by its path, its steps and tasks after that path, and writes it back", () => {
    expect(readPlace("slices.implementation", q("sel=slices.implementation.run.work"), SLICED)).toMatchObject({ node: "slices.implementation", sel: { kind: "task", node: "slices.implementation", step: "run", task: "work" } });
    expect(readPlace("slices", q("sel=slices.verification"), SLICED)).toMatchObject({ node: "slices", sel: { kind: "node", node: "slices.verification" } });
    const step = { node: "slices.verification", sel: { kind: "step", node: "slices.verification", step: "run" } } as const;
    expect(readPlace(step.node, q(placeUrl("w", step).split("?")[1]), SLICED).sel).toEqual(step.sel);
  });

  it("falls back to the floor for an unknown sel, and to the chain for an unknown node", () => {
    expect(readPlace("verification", q("sel=verification.nope"), nodes).sel).toEqual({ kind: "node", node: "verification" });
    expect(readPlace(undefined, q("sel=ghost"), nodes).sel).toEqual({ kind: "chain" });
    expect(readPlace("ghost", q(""), nodes)).toEqual({ node: undefined, sel: { kind: "chain" }, tab: undefined, attempt: undefined });
  });

  it("writes the same place back, leaving out what the route already says", () => {
    const place = readPlace("verification", q("sel=verification.checks&tab=config"), nodes);
    expect(placeUrl("w1", place)).toBe("/work-items/w1/nodes/verification?sel=verification.checks&tab=config");
    expect(placeUrl("w1", { node: "verification", sel: { kind: "node", node: "verification" } })).toBe("/work-items/w1/nodes/verification");
    expect(placeUrl("w1", { sel: { kind: "chain" } })).toBe("/work-items/w1");
    expect(placeUrl("w1", { sel: { kind: "node", node: "plan" }, tab: "config" })).toBe("/work-items/w1?sel=plan&tab=config");
  });

  it("pushes only when entering or leaving a node view", () => {
    const chain = { sel: { kind: "chain" as const } };
    expect(pushes(chain, { node: "plan", sel: { kind: "node", node: "plan" } })).toBe(true);
    expect(pushes({ node: "plan", sel: { kind: "node", node: "plan" } }, chain)).toBe(true);
    expect(pushes(chain, { sel: { kind: "node", node: "plan" } })).toBe(false);
  });
});

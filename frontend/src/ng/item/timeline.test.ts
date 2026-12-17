import { describe, expect, it } from "vitest";
import { detail, FROZEN, frame } from "./testkit";
import { isReviewRound } from "./gateRounds";
import { asOf, frameAt, resolve } from "./timeline";
import type { ItemDetail } from "./useItem";

const T = (m: number) => new Date(Date.UTC(2026, 9, 24, 1, m)).toISOString();

describe("resolve", () => {
  it("carries the keys a frame leaves out, and keeps an explicit null", () => {
    const a = frame(1, T(0), { chain: { template_id: "default", nodes: [] }, policy_override: { x: 1 } });
    const b = frame(2, T(1), { chain: undefined, policy_override: null });
    const c = frame(3, T(2), { chain: undefined, policy_override: undefined });
    const [fa, fb, fc] = resolve([a, b, c]);
    expect(fb.chain).toEqual(fa.chain);
    expect(fa.policy_override).toEqual({ x: 1 });
    expect(fb.policy_override).toBeNull();
    expect(fc.policy_override).toBeNull();
    expect(fc.atMs).toBe(Date.parse(T(2)));
  });
  it("merges sessions by id and orders children by child_ids", () => {
    const s = (id: string, status: string) => ({ id, node_id: "plan", hook_point: "plan.write.plan", round: 0, attempt: 1, status, pass: 1, skipped: false });
    const kid = (id: string, st: string) => ({ id, title: id, slice_key: 1, status: st, current_node_id: null, display_status: st, takeover: null });
    const frames = resolve([
      frame(1, T(0), { worker_sessions: [s("a", "running")], children: [kid("k1", "active")], child_ids: ["k1"] }),
      frame(2, T(1), { worker_sessions: [s("a", "done"), s("b", "pending")], children: [kid("k2", "active")], child_ids: ["k2", "k1"] }),
      frame(3, T(2), { worker_sessions: undefined, children: undefined, child_ids: undefined }),
    ]);
    expect(frames[0].sessions.map((x) => x.status)).toEqual(["running"]);
    expect(frames[2].sessions.map((x) => `${x.id}:${x.status}`)).toEqual(["a:done", "b:pending"]);
    expect(frames[2].children!.map((k) => k.id)).toEqual(["k2", "k1"]);
  });
});

describe("frameAt", () => {
  const frames = resolve([frame(10, T(0)), frame(20, T(1)), frame(30, T(2))]);
  it.each([[5, 10], [10, 10], [25, 20], [30, 30], [99, 30]])("seq %i picks the frame closed at or before it: %i", (seq, want) => {
    expect(frameAt(frames, seq)!.seq).toBe(want);
  });
});

describe("asOf", () => {
  const live = detail({ id: "w1", display_status: "done", status: "completed", current_node_id: null, ended_at: "2026-09-13T12:00:00Z", progress: { current: 3 } as never, usage: { cost_usd: 9 } as never, worktree_exists: true, actions: ["archive"],
    // Today's values the frame does not carry: every one must be gone from the past item.
    materialized_chain: FROZEN, effective_chain: { template_id: "today", nodes: [{ id: "today_only" }] } as never,
    stop_reason: "today", ended_reason: "today", needs_context_question: "today?", test_result: { passed: true } as never, scope_runs: [{}] as never,
    deferred_findings: [{}] as never, concerns: ["today"], rate_limit: { count: 1, cap: 3 }, dependencies: [{ id: "d", title: "d", status: "completed", met: true }], step: { index: 1, count: 2 }, pending_steer_context: "today", gate_artifact: ".engineering/plans/p.md", review_head: "abc", judge_stop_note: [{ node_id: "plan", reasoning: "r", findings: [] }],
    worker_sessions: [
      { id: "a", node_id: "plan", hook_point: "plan.write.plan", status: "done", attempt: 1, round: 0, pass: 1, created_at: "t0", started_at: "t1", exited_at: "t2", wall_ms: 5000, cost_usd: 1, tokens_in: 3, tokens_out: 4, thread: 1, work_item_id: "w1" },
      { id: "later", node_id: "verification", hook_point: "verification.checks.lint", status: "done", attempt: 1, round: 0, created_at: "t5", started_at: "t6", exited_at: "t7", wall_ms: 10, cost_usd: 1, tokens_in: 1, tokens_out: 1, thread: 1, work_item_id: "w1" },
    ] as never });
  const f = resolve([frame(7, T(3), { status: "active", display_status: "running", current_node_id: "plan", stop: { kind: "x" }, worker_sessions: [{ id: "a", node_id: "plan", hook_point: "plan.write.plan", round: 0, attempt: 1, status: "running", pass: 1, skipped: false }] })])[0];
  const past = asOf(live, f);

  it("takes the frame's status, node and sessions, and drops sessions that did not exist yet", () => {
    expect(past.display_status).toBe("running");
    expect(past.current_node_id).toBe("plan");
    expect(past.worker_sessions.map((s) => s.id)).toEqual(["a"]);
    expect(past.worker_sessions[0]).toMatchObject({ status: "running", started_at: "t1", exited_at: null, wall_ms: null, cost_usd: null });
  });
  it("hides what the log does not hold, and admits no action", () => {
    expect(past).toMatchObject({ progress: null, usage: undefined, worktree_exists: undefined, mr_ref: null, actions: [], ended_at: null });
    expect(past.stop).toEqual({ kind: "x" });
    expect(past.updated_at).toBe(T(3));
  });
  // One row per field the frame does not carry: each fails if `asOf` leaves today's value on the past item.
  it.each([
    ["materialized_chain", (p: ItemDetail) => expect(p.materialized_chain).toBeNull()],
    ["effective_chain", (p: ItemDetail) => expect(p.effective_chain).toEqual(p.chain_definition)],
    ["stop_reason", (p: ItemDetail) => expect(p.stop_reason).toBeNull()],
    ["ended_reason", (p: ItemDetail) => expect(p.ended_reason).toBeNull()],
    ["needs_context_question", (p: ItemDetail) => expect(p.needs_context_question).toBeNull()],
    ["test_result", (p: ItemDetail) => expect(p.test_result).toBeNull()],
    ["scope_runs", (p: ItemDetail) => expect(p.scope_runs ?? []).toEqual([])],
    ["deferred_findings", (p: ItemDetail) => expect(p.deferred_findings ?? []).toEqual([])],
    ["concerns", (p: ItemDetail) => expect(p.concerns ?? []).toEqual([])],
    ["rate_limit", (p: ItemDetail) => expect(p.rate_limit ?? null).toBeNull()],
    ["dependencies", (p: ItemDetail) => expect(p.dependencies ?? []).toEqual([])],
    ["step", (p: ItemDetail) => expect(p.step ?? null).toBeNull()],
    ["pending_steer_context", (p: ItemDetail) => expect(p.pending_steer_context ?? null).toBeNull()],
    ["judge_stop_note", (p: ItemDetail) => expect(p.judge_stop_note ?? []).toEqual([])],
    ["gate_artifact", (p: ItemDetail) => expect(p.gate_artifact ?? null).toBeNull()],
    ["review_head", (p: ItemDetail) => expect(p.review_head ?? null).toBeNull()],
  ])("leaves no live value in %s", (_field, check) => check(past));
  // The frame's own value, where today's is different: each fails if `asOf` keeps the live one.
  it("takes the frame's status, pending gate and chain, not today's", () => {
    const today = { ...live, pending_gate: "final_review", chain_definition: { template_id: "today", nodes: [{ id: "today_only" }] } as never };
    const g = resolve([frame(6, T(6), { status: "needs_human", pending_gate: "plan_approval", chain: { template_id: "then", nodes: [{ id: "plan" }] } })])[0];
    const p = asOf(today, g);
    expect(p.status).toBe("needs_human");
    expect(p.pending_gate).toBe("plan_approval");
    expect(p.chain_definition).toEqual({ template_id: "then", nodes: [{ id: "plan" }] });
    expect(p.effective_chain).toEqual(p.chain_definition);
  });
  // The header's clock counts from `started_at`: a past moment before it must not read an elapsed time from today's start.
  it.each([["after the frame: it had not started", 10 * 60_000, true], ["before the frame: the start stands", -10 * 60_000, false]])("the item's started_at %s", (_n, offset, cleared) => {
    const g = resolve([frame(5, T(3))])[0];
    const startedAt = new Date(g.atMs + offset).toISOString();
    expect(asOf({ ...live, started_at: startedAt }, g).started_at).toBe(cleared ? null : startedAt);
  });
  it("nulls the live started_at of a session still pending at that frame", () => {
    const g = resolve([frame(8, T(4), { worker_sessions: [{ id: "later", node_id: "verification", hook_point: "verification.checks.lint", round: 0, attempt: 1, status: "pending" }] })])[0];
    expect(asOf(live, g).worker_sessions[0]).toMatchObject({ id: "later", status: "pending", started_at: null });
  });
  it("gives a frame's gate round the review and thread keys the server strips, so the gate views read it", () => {
    // What the server sends for a round: no `review`, `threads` or `first_threads` (tests/test_timeline.py).
    const round = { n: 1, requested_at: T(1), ended_at: T(2), outcome: "approved", by: "human", note: null, sent_to: null, verdict: null, reopened: false, reviewer: null };
    const g = resolve([frame(9, T(5), { gate_rounds: { plan_approval: [round] } })])[0];
    const [r] = asOf(live, g).gate_rounds!.plan_approval;
    expect(r).toMatchObject({ review: null, threads: { total: 0, open: 0, by_label: { must_fix: 0, question: 0, nit: 0 } }, first_threads: [] });
    // The two readers that threw on the stripped keys.
    expect(isReviewRound(r)).toBe(false);
    expect(r.first_threads.map((t) => t.id)).toEqual([]);
  });
});

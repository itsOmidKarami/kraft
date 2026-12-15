import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { buildScenario, type Scenario } from "../e2e/contract/mocks/fixtures";
import { mockServer, type Answer, type MockOptions } from "../e2e/contract/mocks/mockApi";
import { FRESH_TITLES } from "../e2e/contract/mocks/motion";
import { agentUsage } from "../e2e/contract/mocks/nodeRecipe";
import { sizeOf } from "../e2e/contract/mocks/ngContent";
import { NG_NOW } from "../e2e/contract/mocks/ngItems";
import { RESUME_PROMPT, type Ev } from "../e2e/contract/mocks/transitions";
import { recent } from "../src/ng/item/events";
import { budgetRaise } from "../src/ng/item/status";

/** The demo's live motion (motion.ts), on fake timers: what one tick does to the board's running items. */

/** With `random` at 0 every tick is 8 s after the last. */
const TICK = 8_000;
/** `"omit"` leaves `motion` out of the options altogether, as the contract suite calls the mock. */
const started = (motion: MockOptions["motion"] | "omit" = { random: () => 0 }, now: () => string = () => NG_NOW) => {
  const S = buildScenario("default");
  const told: Ev[] = [];
  const serve = mockServer(S, { ngBoard: true, now, onEvent: (e) => told.push(e), ...(motion === "omit" ? {} : { motion }) });
  const call = async (method: string, path: string, body?: unknown) => {
    const a = (await serve({ method, url: `http://x/api${path}`, json: () => body ?? null })) as Answer;
    return { status: a.status, body: a.body ? JSON.parse(a.body) : null };
  };
  /** Run `n` ticks; what they appended to `id`, as [type, payload] pairs. */
  const ticks = (n: number, id?: string) => {
    const had = told.length;
    vi.advanceTimersByTime(TICK * n);
    return told.slice(had).filter((e) => !id || e.work_item_id === id).map((e) => [e.type, e.payload] as const);
  };
  return { S, serve, call, told, ticks };
};
/** As `started`, its clock going on with the ticks, so a forge wait's poll comes due. */
const clocked = () => {
  const base = Date.now();
  return started(undefined, () => new Date(Date.parse(NG_NOW) + Date.now() - base).toISOString());
};
/** What an agent's session reports on its way out (its task's recipe), as its exit event carries it. */
const usageOf = (S: Scenario, id: string, sid: string) => {
  const b = S.bundles[id];
  const s = b.sessions.find((x) => x.id === sid)!;
  return agentUsage(s.hook_point, b.sessions.indexOf(s), sizeOf(b.content));
};
/** A board row's id by its bead. */
const board = (S: Scenario, bead: string) => S.ngBoard.find((id) => S.bundles[id].item.bead_id === bead)!;
const RUNNING = "kraft-91bc";
const GATED = "kraft-cb59";
const FAILED = "kraft-b108";
/** The escalated row: stopped, an escalation turn running on it, so it is not active. */
const ESCALATED = "kraft-2c77";
/** Filed paused and never started. */
const NEVER_STARTED = "kraft-f5d3";
/** Rate limited on implementation (docs_only has no verification), its retry due at 10:13:42 (NG_NOW is 10:10). */
const WAITING = "kraft-e410";
const count = (S: Scenario, id: string, type: string, node: string) => S.bundles[id].events.filter((e) => e.type === type && e.payload.node_id === node).length;
const types = (evs: readonly (readonly [string, unknown])[]) => evs.map(([t]) => t);

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => { vi.useRealTimers(); });

describe("one step", () => {
  it("an agent node's session ends with its usage, and the next node's session starts", async () => {
    const { S, ticks, call, told } = started();
    const id = board(S, RUNNING);
    const b = S.bundles[id];
    const was = b.sessions.find((s) => s.status === "running")!;
    const top = Math.max(...Object.values(S.bundles).flatMap((x) => x.events.map((e) => e.seq)));
    // What its task's recipe says a code review reports, not a draw.
    const u = usageOf(S, id, was.id);
    expect(u).toMatchObject({ model: "claude-sonnet-5-5", tokens_out: expect.any(Number) });
    expect(ticks(1, id)).toEqual([
      ["worker_session_exited", { session_id: was.id, status: "done", wall_ms: expect.any(Number), ...u }],
      ["node_completed", { node_id: "verification" }],
      ["node_started", { node_id: "work_brief" }],
      ["worker_session_created", { session_id: expect.any(String), node_id: "work_brief", hook_point: "work_brief.main.author", round: 0, attempt: 1, thread: 1 }],
      ["worker_session_started", expect.objectContaining({ session_id: expect.any(String), node_id: "work_brief", hook_point: "work_brief.main.author", attempt: 1 })],
    ]);
    const now = b.sessions.at(-1)!;
    expect([was.status, was.cost_usd, was.tokens_in]).toEqual(["done", u.cost_usd, u.tokens_in]);
    expect([now.node_id, now.status, now.started_at, b.logs[now.id].length > 0]).toEqual(["work_brief", "running", NG_NOW, true]);
    // seq goes on from the sample data's highest, and every event sent is on its item's bundle.
    expect(told[0].seq).toBeGreaterThan(top);
    expect(told.map((e) => e.seq)).toEqual(told.map((_, k) => told[0].seq + k));
    expect(told.filter((e) => e.work_item_id === id)).toEqual(b.events.slice(-5));
    // The list's row and the detail read the same item.
    const row = (await call("GET", "/work-items")).body.items.find((i: any) => i.id === id);
    const detail = (await call("GET", `/work-items/${id}`)).body;
    expect([row.current_node_id, row.display_status, row.step]).toEqual(["work_brief", "running", null]);
    expect(detail.worker_sessions.at(-1)).toMatchObject({ id: now.id, status: "running" });
  });

  it("names the step of a node of several steps, as the list row draws it", async () => {
    const { S, ticks, call } = started();
    const id = board(S, GATED);
    await call("POST", `/work-items/${id}/gates/final_review/reject`, { note: "again" });
    // implementation's three beats, then verification's tests step: a session for each scope command, then its code review.
    ticks(5, id);
    // verification's agent task is its code review, in the second of its two steps.
    expect(S.bundles[id].item).toMatchObject({ current_node_id: "verification", step: { index: 2, count: 2, name: "review", task: "code_review" }, summary: expect.objectContaining({ step: { index: 2, count: 2 } }) });
  });

  // The tour's "request changes": the gated sample has spent most of the shipped 10, and the demo team's policy cap leaves room to rerun it.
  it("the gated sample, sent back for changes, reruns its work to the code review with no budget stop", async () => {
    const { S, ticks, call } = started();
    const id = board(S, GATED);
    const had = S.bundles[id].item.budget_cap.spent_usd;
    await call("POST", `/work-items/${id}/gates/final_review/reject`, { note: "again" });
    // implementation's three beats, then verification's tests step and its code review: the next launch after the spend of the rerun.
    ticks(5, id);
    const it = S.bundles[id].item;
    expect(it).toMatchObject({ status: "active", stop: null, current_node_id: "verification" });
    expect(it.budget_cap.spent_usd).toBeGreaterThan(had + 2);
    expect(it.budget_cap.spent_usd).toBeLessThan(it.budget_cap.cap_usd);
  });

  it("a node of a builtin and a forge task runs them in turn, each ended with no usage; its open task pushes the branch and opens the MR", async () => {
    const { S, ticks, call } = started();
    const id = board(S, FAILED);
    expect((await call("POST", `/work-items/${id}/retry`, {})).status).toBe(200);
    expect(ticks(1, id)).toEqual([
      ["node_started", { node_id: "draft_merge_request" }],
      ["worker_session_created", expect.objectContaining({ node_id: "draft_merge_request", hook_point: "draft_merge_request.rebase.rebase", attempt: 2 })],
    ]);
    expect(S.bundles[id].item).toMatchObject({ current_node_id: "draft_merge_request", display_status: "running" });
    // Stamped started as it is made, as the store writes every session; a builtin's is never `running`.
    expect(S.bundles[id].sessions.slice(-1).map((s) => [s.status, s.started_at])).toEqual([["pending", NG_NOW]]);
    expect(ticks(1, id)).toEqual([
      ["worker_session_exited", { session_id: expect.any(String), status: "done", wall_ms: expect.any(Number) }],
      ["worker_session_created", expect.objectContaining({ node_id: "draft_merge_request", hook_point: "draft_merge_request.open.open", attempt: 2 })],
      ["branch_pushed", expect.objectContaining({ node_id: "draft_merge_request" })],
      // Its own merge request (ngContent.ts), on its repo's GitLab (NG_REPOS, the shared-gl account).
      ["mr_opened", { number: 125, url: "https://code.corp.example/gitlab/acme/kraft-api/-/merge_requests/125" }],
    ]);
    expect(ticks(1, id)).toEqual([
      ["worker_session_exited", { session_id: expect.any(String), status: "done", wall_ms: expect.any(Number) }],
      ["node_completed", { node_id: "draft_merge_request" }],
      // Review feedback starts with its CI wait: one poll, pending, and the item waits for the next.
      ["node_started", { node_id: "merge_request_feedback" }],
      ["worker_session_created", expect.objectContaining({ hook_point: "merge_request_feedback.ci.await_ci" })],
      // `waits.observe`: its deadline the start plus its timeout, its next look the backoff's first 30 s, which live
      // motion's clock (a recipe minute is 3 s) makes 1.5 s.
      ["external_wait_started", { task: "merge_request_feedback.ci.await_ci", node_id: "merge_request_feedback", kind: "mr.ci", timeout_s: 5_400, initial_interval_s: 30, max_interval_s: 300, started_at: NG_NOW, deadline: "2026-09-13T11:40:00.000Z" }],
      ["external_wait_observed", { task: "merge_request_feedback.ci.await_ci", node_id: "merge_request_feedback", observation: 1, condition: "ci", state: "pending", result: "pending", next_observation_at: "2026-09-13T10:10:01.500Z" }],
      ["worker_session_exited", expect.objectContaining({ status: "waiting" })],
      ["work_item_waiting", { node_id: "merge_request_feedback", retry_at: "2026-09-13T10:10:01.500Z" }],
    ]);
    // `store.session_exited` stamps a waiting exit too.
    expect(S.bundles[id].sessions.at(-1)).toMatchObject({ status: "waiting", exited_at: NG_NOW });
    // No node is left standing finished: the tick that completed it entered the next.
    expect(S.bundles[id].item).toMatchObject({ current_node_id: "merge_request_feedback", status: "waiting", display_status: "waiting", stop: { kind: "wait", reason: null } });
    expect(S.bundles[id].sessions.filter((s) => s.node_id === "draft_merge_request").slice(-2).map((s) => [s.status, s.cost_usd])).toEqual([["done", null], ["done", null]]);
    expect(S.bundles[id].item.mr_ref).toEqual({ number: 125, url: "https://code.corp.example/gitlab/acme/kraft-api/-/merge_requests/125" });
    expect(S.bundles[id].events.find((e) => e.type === "mr_opened")?.node_id).toBe("draft_merge_request");
  });

  it("stops at a gate, asking for it with its artifact; its reviewer runs and says it is ready, and it goes no further", () => {
    const { S, ticks } = started();
    const id = board(S, RUNNING);
    ticks(1, id);
    expect(ticks(1, id).slice(2)).toEqual([["node_started", { node_id: "local_review" }], ["gate_requested", { gate: "local_review", node_id: "local_review" }]]);
    const gated = {
      status: "needs_human", display_status: "needs_you", current_node_id: "local_review", pending_gate: "local_review",
      gate_artifact: `items/${id}/docs/work_brief.md`, stop: { kind: "gate", node: "local_review" },
    };
    expect(S.bundles[id].item).toMatchObject(gated);
    // `gate_review`: the gate's reviewer, an agent, while the item waits.
    expect(types(ticks(1, id))).toEqual(["worker_session_created", "gate_auto_review_started", "worker_session_started"]);
    const reviewer = S.bundles[id].sessions.at(-1)!;
    expect(ticks(1, id)).toEqual([
      ["worker_session_exited", { session_id: reviewer.id, status: "done", wall_ms: expect.any(Number), ...usageOf(S, id, reviewer.id) }],
      ["gate_auto_review_skipped", { gate: "local_review", reason: "passed", note: expect.any(String) }],
    ]);
    expect(reviewer).toMatchObject({ hook_point: "local_review.auto_review", harness: "claude", status: "done" });
    expect(S.bundles[id].item).toMatchObject(gated);
    expect(ticks(3, id)).toEqual([]);
  });

  it("passes chain_revision_approval itself when the revision changed nothing, and goes on", async () => {
    const { S, ticks, call } = started();
    const id = board(S, NEVER_STARTED);
    await call("POST", `/work-items/${id}/resume`, {});
    for (let k = 0; k < 20 && S.bundles[id].item.current_node_id !== "chain_revision"; k++) {
      ticks(1, id);
      const g = S.bundles[id].item.pending_gate;
      if (g && S.bundles[id].events.at(-1)!.type === "gate_auto_review_skipped") await call("POST", `/work-items/${id}/gates/${g}/approve`);
    }
    expect(types(ticks(1, id))).toEqual([
      "worker_session_exited", "node_completed",
      "node_started", "chain_revision_unchanged", "gate_approved", "node_completed",
      "node_started", "worker_session_created", "worker_session_started",
    ]);
    expect(S.bundles[id].events.filter((e) => e.type === "gate_approved").at(-1)!.payload).toEqual({ gate: "chain_revision_approval", by: "kraft" });
    expect(S.bundles[id].events.some((e) => e.type === "gate_requested" && e.payload.gate === "chain_revision_approval")).toBe(false);
    expect(S.bundles[id].item).toMatchObject({ status: "active", current_node_id: "implementation" });
  });
});

describe("after the visitor", () => {
  it("approve sets it going: the next tick steps past the gate", async () => {
    const { S, ticks, call } = started();
    const id = board(S, GATED);
    expect(ticks(2, id)).toEqual([]);
    expect((await call("POST", `/work-items/${id}/gates/final_review/approve`)).status).toBe(200);
    expect(types(ticks(1, id))).toEqual(["node_started", "worker_session_created"]);
    expect(S.bundles[id].item.current_node_id).toBe("mark_ready");
  });

  it("approve counts its gate at once, and a re-approve after a reject writes no second node_completed", async () => {
    const { S, ticks, call } = clocked();
    const id = board(S, GATED);
    const passed = () => S.bundles[id].item.summary.gates_passed;
    const before = passed();
    await call("POST", `/work-items/${id}/gates/final_review/approve`);
    expect(passed()).toBe(before + 1);
    // Changes asked at implementation while it runs on: back there once release completes (no fork), then round to
    // the gate again, which asks again since the rewind went back before it.
    expect((await call("POST", `/work-items/${id}/review`, { outcome: "request_changes", node: "implementation" })).body.action).toBe("queued");
    for (let k = 0; k < 60 && S.bundles[id].item.pending_gate !== "final_review"; k++) {
      ticks(1, id);
      const g = S.bundles[id].item.pending_gate;
      if (g && g !== "final_review") await call("POST", `/work-items/${id}/gates/${g}/approve`);
    }
    expect(S.bundles[id].item.pending_gate).toBe("final_review");
    await call("POST", `/work-items/${id}/gates/final_review/approve`);
    expect(count(S, id, "node_completed", "final_review")).toBe(1);
  });

  it("completes in the tick its last node completes, shown done", async () => {
    const { S, ticks, call } = clocked();
    const id = board(S, GATED);
    await call("POST", `/work-items/${id}/gates/final_review/approve`);
    // mark_ready, external_approval, merge: a session each, created on one tick, ended on the next; then post_merge_ci,
    // the last, whose wait polls once pending and leaves the item waiting.
    ticks(4, id);
    expect(S.bundles[id].item).toMatchObject({ current_node_id: "post_merge_ci", status: "waiting", retry_at: expect.any(String) });
    // Its poller re-enters it once `retry_at` passes, and the second poll settles it.
    expect(types(ticks(1, id))).toEqual(["node_started", "external_wait_observed", "external_wait_ended", "worker_session_exited", "node_completed", "work_item_completed"]);
    expect(S.bundles[id].sessions.filter((s) => s.node_id === "post_merge_ci").map((s) => [s.hook_point, s.status])).toEqual([["post_merge_ci.main.await", "done"]]);
    expect(S.bundles[id].item).toMatchObject({ status: "completed", display_status: "done", pending_gate: null });
    expect(ticks(3, id)).toEqual([]);
  });

  // `_pending_gate_doc`: the gate's document is listed in place of the copy an earlier approval indexed at its path.
  it("a gate asked again after a rejection lists its document once, the pending one first, not beside the copy its earlier approval filed", async () => {
    const { S, ticks, call } = started();
    const id = board(S, GATED);
    const filed = S.docs[id].find((d) => d.path === `items/${id}/docs/work_brief.md`);
    expect(filed).toBeDefined();
    await call("POST", `/work-items/${id}/gates/final_review/reject`, { note: "again" });
    for (let k = 0; k < 40 && S.bundles[id].item.pending_gate !== "local_review"; k++) ticks(1, id);
    expect(S.bundles[id].item.pending_gate).toBe("local_review");
    const docs = (await call("GET", `/work-items/${id}/documents`)).body.documents;
    const paths = docs.map((d: any) => d.path);
    expect(paths.filter((p: string, k: number) => paths.indexOf(p) !== k)).toEqual([]);
    expect([docs[0].document_id, docs[0].path, docs.some((d: any) => d.document_id === filed!.document_id)]).toEqual([`gate:${id}:local_review`, filed!.path, false]);
  });

  it("reject sends it back to the gate's reject_to, which runs again", async () => {
    const { S, ticks, call } = started();
    const id = board(S, GATED);
    expect((await call("POST", `/work-items/${id}/gates/final_review/reject`, { note: "cache is unbounded" })).status).toBe(200);
    expect(types(ticks(1, id))).toEqual(["node_started", "worker_session_created", "worker_session_started"]);
    expect(S.bundles[id].sessions.at(-1)).toMatchObject({ node_id: "implementation", hook_point: "implementation.main.implement", status: "running" });
  });

  it("a resume with a steer starts the attempt it queued", async () => {
    const { S, ticks, call } = started();
    const id = board(S, RUNNING);
    await call("POST", `/work-items/${id}/pause`);
    await call("POST", `/work-items/${id}/resume`, { steer: "look at the invalidation path" });
    const queued = S.bundles[id].sessions.at(-1)!;
    // The walk enters its node again before the task starts (`dispatch`).
    expect(ticks(1, id)).toEqual([["node_started", { node_id: "verification" }], ["worker_session_started", expect.objectContaining({ session_id: queued.id, node_id: "verification" })]]);
    expect(types(ticks(1, id))).toEqual(["worker_session_exited", "node_completed", "node_started", "worker_session_created", "worker_session_started"]);
  });

  it("a steered resume of an item never started is an agent's attempt: it starts, then ends with usage", async () => {
    const { S, ticks, call } = started();
    const id = board(S, NEVER_STARTED);
    await call("POST", `/work-items/${id}/resume`, { steer: "keep it to one file" });
    const queued = S.bundles[id].sessions.at(-1)!;
    expect(queued).toMatchObject({ status: "pending", harness: "claude" });
    expect(types(ticks(1, id))).toContain("worker_session_started");
    const exit = ticks(1, id).find(([type]) => type === "worker_session_exited");
    expect(exit?.[1]).toMatchObject({ session_id: queued.id, ...usageOf(S, id, queued.id) });
  });

  it("a rejection that sends the walk back to the first node loads the chain once", async () => {
    const { S, ticks, call } = started();
    const id = board(S, NEVER_STARTED);
    expect((await call("POST", `/work-items/${id}/resume`, {})).status).toBe(200);
    ticks(8, id);
    expect(S.bundles[id].item.pending_gate).toBe("spec_approval");
    expect((await call("POST", `/work-items/${id}/gates/spec_approval/reject`, { note: "again" })).status).toBe(200);
    ticks(4, id);
    const types = S.bundles[id].events.map((e) => e.type);
    expect(types.filter((t) => t === "node_started").length).toBeGreaterThan(2);
    expect(types.filter((t) => t === "chain_loaded")).toHaveLength(1);
  });

  it("Start on an item never started reads 0 of N, and runs its first node", async () => {
    const { S, ticks, call } = started();
    const id = board(S, NEVER_STARTED);
    const b = S.bundles[id];
    expect([b.sessions, b.events.map((e) => e.type), b.item.budget_cap.spent_usd, b.item.usage.total.cost_usd, b.item.worktree_exists]).toEqual([[], ["work_item_created"], 0, 0, false]);
    expect((await call("GET", `/work-items/${id}/diff`)).body.files).toEqual([]);
    expect(ticks(2, id)).toEqual([]);
    expect((await call("POST", `/work-items/${id}/resume`, {})).status).toBe(200);
    expect((await call("GET", `/work-items/${id}`)).body.summary).toEqual({ nodes_done: 0, nodes_total: 19, gates_passed: 0, step: null });
    expect(ticks(1, id)).toEqual([
      ["chain_loaded", {}],
      ["node_started", { node_id: "spec" }],
      ["worker_session_created", expect.objectContaining({ node_id: "spec", hook_point: "spec.main.author", attempt: 1 })],
      ["worker_session_started", expect.objectContaining({ node_id: "spec" })],
    ]);
    expect(b.sessions.map((s) => `${s.node_id}:${s.status}`)).toEqual(["spec:running"]);
    expect(b.item.worktree_exists).toBe(true);
  });

  it.each([
    // The walk runs one task a node: skipping it ends the node, and the task is not run again.
    ["a skip of the task it runs ends the node", { path: "work_brief.main.author" }, [["node_completed", { node_id: "work_brief" }]]],
    ["a node skip passes the node", {}, []],
  ])("%s: the walk moves on", async (_, body, first) => {
    const { S, ticks, call } = started();
    const id = board(S, RUNNING);
    ticks(1, id);
    expect((await call("POST", `/work-items/${id}/skip`, body)).status).toBe(200);
    expect(ticks(1, id)).toEqual([...first, ["node_started", { node_id: "local_review" }], ["gate_requested", { gate: "local_review", node_id: "local_review" }]]);
    expect(S.bundles[id].sessions.filter((s) => s.hook_point === "work_brief.main.author").map((s) => s.status)).toEqual(["paused"]);
  });

  it("a skip refuses a scope outside the node the item stands on, in the server's words", async () => {
    const { S, call } = started();
    const id = board(S, RUNNING);
    expect(await call("POST", `/work-items/${id}/skip`, { path: "implementation.main" })).toEqual({ status: 409, body: { detail: "path: 'implementation.main' is not inside the node the item stands on ('verification')" } });
  });

  it("a skipped step stops only its own sessions, and is passed over when a reject reruns its node", async () => {
    const { S, ticks, call } = started();
    const id = board(S, RUNNING);
    const b = S.bundles[id];
    const running = b.sessions.find((s) => s.status === "running")!;
    const others = () => b.sessions.filter((s) => s.node_id === "verification" && s.id !== running.id).map((s) => s.status);
    const was = others();
    // The tests step, while the code review runs in the review step: the review's session is not its own, so it keeps running, and the tests step's are left as they were.
    expect((await call("POST", `/work-items/${id}/skip`, { path: "verification.tests" })).status).toBe(200);
    expect([running.status, others()]).toEqual(["running", was]);
    ticks(2, id);
    await call("POST", `/work-items/${id}/gates/local_review/reject`, { note: "again" });
    // implementation's three beats, then verification.
    ticks(3, id);
    // Its tests step passed over, verification runs its review step alone.
    expect(b.sessions.at(-1)).toMatchObject({ node_id: "verification", hook_point: "verification.review.code_review", status: "running" });
  });

  it("a retry forks the run: a gate approved before is asked again", async () => {
    const { S, ticks, call } = started();
    const id = board(S, FAILED);
    const had = S.bundles[id].events.length;
    expect((await call("POST", `/work-items/${id}/review`, { outcome: "request_changes", node: "implementation" })).body.action).toBe("retried");
    expect(S.bundles[id].events.slice(had).map((e) => e.type)).toEqual(["rewind_requested", "work_item_retried", "gate_reopened", "run_forked", "cap_counters_reset", "review_submitted"]);
    for (let k = 0; k < 12 && S.bundles[id].item.status === "active"; k++) ticks(1, id);
    expect(S.bundles[id].item).toMatchObject({ status: "needs_human", pending_gate: "local_review" });
    // A new run: implementation, completed in the intake run, writes its completion again in this one.
    expect(count(S, id, "node_completed", "implementation")).toBe(2);
  });

  it("a gate already approved is asked again when a rewind walks back through it", async () => {
    const { S, ticks, call } = started();
    const id = board(S, RUNNING);
    ticks(2, id);
    await call("POST", `/work-items/${id}/gates/local_review/approve`);
    ticks(1, id);
    expect((await call("POST", `/work-items/${id}/review`, { outcome: "request_changes", node: "work_brief" })).body.action).toBe("queued");
    ticks(1, id);
    expect(S.bundles[id].item.current_node_id).toBe("work_brief");
    // The rewound `work_brief` is new work under `local_review`, so its approval no longer stands
    // (`store.approval_stands`): the walk asks it again rather than passing over it.
    expect(ticks(1, id)).toEqual([
      ["worker_session_exited", expect.objectContaining({ status: "done" })],
      ["node_started", { node_id: "local_review" }],
      ["gate_requested", { gate: "local_review", node_id: "local_review" }],
    ]);
  });

  it("a rewind refused and cancelled leaves an approval standing: the walk passes the gate", async () => {
    const { S, ticks, call } = started();
    const id = board(S, RUNNING);
    const b = S.bundles[id];
    ticks(2, id);
    await call("POST", `/work-items/${id}/gates/local_review/approve`);
    ticks(1, id);
    // What a refused request_changes writes (`review._request_changes_now`), then the walk back on work_brief by a door
    // the mock has none of (the server's base-change restart): only the cancel stops this rewind asking the gate again.
    const seq = Math.max(...b.events.map((e) => e.seq));
    b.events.push(
      { ...b.events.at(-1)!, seq: seq + 1, type: "rewind_requested", node_id: "work_brief", payload: { review_id: "r9", target: "work_brief", note: "redo" } },
      { ...b.events.at(-1)!, seq: seq + 2, type: "rewind_cancelled", node_id: null, payload: { review_id: "r9" } },
    );
    Object.assign(b.item, { current_node_id: "work_brief" });
    const evs = ticks(2, id);
    expect(evs).toContainEqual(["node_started", { node_id: "describe_merge_request" }]);
    expect(types(evs)).not.toContain("gate_requested");
  });

  it("a resume after a node skip passes the skipped node", async () => {
    const { S, ticks, call } = started();
    const id = board(S, RUNNING);
    ticks(1, id);
    await call("POST", `/work-items/${id}/skip`, {});
    await call("POST", `/work-items/${id}/pause`);
    await call("POST", `/work-items/${id}/resume`, {});
    expect(ticks(1, id)).toEqual([["node_started", { node_id: "local_review" }], ["gate_requested", { gate: "local_review", node_id: "local_review" }]]);
  });

  it.each([
    ["a pause and resume mid-agent-node", "kraft-91bc", 0],
    ["a pause and resume mid-builtin-node", "kraft-b108", 1],
  ])("%s runs the node again", async (_, bead, before) => {
    const { S, ticks, call } = started();
    const id = board(S, bead);
    if (bead === FAILED) await call("POST", `/work-items/${id}/retry`, {});
    ticks(before, id);
    const node = S.bundles[id].item.current_node_id;
    await call("POST", `/work-items/${id}/pause`);
    await call("POST", `/work-items/${id}/resume`, {});
    const evs = ticks(1, id);
    expect(evs[0]).toEqual(["node_started", { node_id: node }]);
    expect(types(evs)).toContain("worker_session_created");
  });

  it("a pause and resume during a CI wait go on with its waiting session and its open wait, numbering its looks on", async () => {
    const { S, ticks, call } = started();
    const id = board(S, FAILED);
    const b = S.bundles[id];
    const CI = "merge_request_feedback.ci.await_ci";
    await call("POST", `/work-items/${id}/retry`, {});
    ticks(3, id);
    expect(b.item).toMatchObject({ current_node_id: "merge_request_feedback", status: "waiting" });
    const waiting = b.sessions.at(-1)!;
    // A pause stops only live sessions (`store.running_sessions_for_node`): the waiting one is left as it is.
    expect((await call("POST", `/work-items/${id}/pause`)).body.paused_sessions).toEqual([]);
    await call("POST", `/work-items/${id}/resume`, {});
    for (let k = 0; k < 6 && !count(S, id, "node_completed", "merge_request_feedback"); k++) ticks(1, id);
    expect(count(S, id, "node_completed", "merge_request_feedback")).toBe(1);
    expect(b.sessions.filter((s) => s.hook_point === CI).map((s) => [s.id, s.status])).toEqual([[waiting.id, "done"]]);
    const looks = b.events.filter((e) => e.payload.task === CI && e.type.startsWith("external_wait_"));
    expect(looks.map((e) => [e.type, e.payload.observation ?? e.payload.observations ?? null, e.payload.state ?? e.payload.outcome ?? null])).toEqual([
      ["external_wait_started", null, null], ["external_wait_observed", 1, "pending"], ["external_wait_observed", 2, "settled"], ["external_wait_ended", 2, "settled"],
    ]);
    // A settled look's result is its session's status, and so is the end's (`waits.observe`).
    expect(looks.slice(2).map((e) => e.payload)).toEqual([
      { task: CI, node_id: "merge_request_feedback", observation: 2, condition: "ci", state: "settled", result: "done" },
      { task: CI, node_id: "merge_request_feedback", outcome: "settled", result: "done", observations: 2, session_id: waiting.id },
    ]);
  });

  it("an already-completed builtin node run again writes node_completed once, and the walk still moves on", async () => {
    const { S, ticks, call } = clocked();
    const id = board(S, FAILED);
    const on = () => S.bundles[id].item.current_node_id;
    await call("POST", `/work-items/${id}/retry`, {});
    ticks(3, id);
    // Waiting on merge_request_feedback's CI; changes asked at draft_merge_request wait for it to finish, then take it back there.
    expect(S.bundles[id].item).toMatchObject({ current_node_id: "merge_request_feedback", status: "waiting" });
    expect((await call("POST", `/work-items/${id}/review`, { outcome: "request_changes", node: "draft_merge_request" })).body.action).toBe("queued");
    for (let k = 0; k < 6 && on() !== "draft_merge_request"; k++) ticks(1, id);
    expect(on()).toBe("draft_merge_request");
    expect(count(S, id, "node_completed", "merge_request_feedback")).toBe(1);
    for (let k = 0; k < 6 && on() === "draft_merge_request"; k++) ticks(1, id);
    // Entered three times (the sample's failed run, the retry, the rewind), completed once in this run.
    expect([on(), count(S, id, "node_completed", "draft_merge_request"), count(S, id, "node_started", "draft_merge_request")]).toEqual(["merge_request_feedback", 1, 3]);
  });

  it("a request for changes made while it runs takes it back to that node once the one it is on completes", async () => {
    const { S, ticks, call } = started();
    const id = board(S, RUNNING);
    const r = await call("POST", `/work-items/${id}/review`, { outcome: "request_changes", node: "implementation", summary: "the cache is unbounded" });
    expect(r.body.action).toBe("queued");
    expect(ticks(1, id).slice(1, 3)).toEqual([["node_completed", { node_id: "verification" }], ["node_started", { node_id: "implementation" }]]);
    // Spent by its target's node_started: on from there, not back again. implementation completed once already.
    expect(types(ticks(1, id))).toEqual(["plan_progress", "plan_progress", "plan_progress"]);
    expect(types(ticks(1, id))).toEqual(["plan_progress", "plan_progress", "plan_progress", "worker_session_exited", "node_started", "test_scopes_selected", "worker_session_created"]);
    expect(count(S, id, "node_completed", "implementation")).toBe(1);
    expect(S.bundles[id].item.current_node_id).toBe("verification");
  });
});

describe("the clock and the purse", () => {
  /** `n` more relaunches the rate-limit poller wrote on implementation (kraft-e410 is docs_only), after the sample's own two. */
  const relaunched = (b: Scenario["bundles"][string], n: number) => {
    for (let k = 0; k < n; k++) b.events.push({ ...b.events.at(-1)!, seq: b.events.at(-1)!.seq + 1, type: "work_item_retried", node_id: "implementation", payload: { node_id: "implementation", loop: null, steer: RESUME_PROMPT, escalated: false, seeded: false } });
  };
  it.each<[string, (b: Scenario["bundles"][string]) => void, unknown[], Record<string, unknown>]>([
    // kraft-e410 is a rate limit: its poller counts the retry and retries it on its node (`rate_limit_retry.py`).
    ["a rate limit is retried on its node, its count up", () => {}, [
      ["work_item_retried", { node_id: "implementation", loop: null, steer: RESUME_PROMPT, escalated: false, seeded: false }],
      ["node_started", { node_id: "implementation" }], ["worker_session_created", expect.anything()], ["worker_session_started", expect.anything()],
    ], { status: "active", display_status: "running", retry_at: null, stop: null, rate_limit: null }],
    // Its counter is its relaunches: the sample's two and three more make five, the policy's retries.
    ["a rate limit past its retries stops for a person", (b) => relaunched(b, 3), [
      ["work_item_needs_human", { node_id: "implementation", reason: "rate_limit retries exhausted after 5 attempt(s)", kind: "cap" }],
    ], { status: "needs_human", display_status: "needs_you", stop: expect.objectContaining({ kind: "cap" }), rate_limit: null }],
    // A CI wait is re-entered with no event of its own (`waits.py`, `store.mark_reentered`).
    ["a CI wait is re-entered", ({ item: it }) => { Object.assign(it, { status: "waiting", stop: { ...it.stop, kind: "wait" } }); }, [
      ["node_started", { node_id: "implementation" }], ["worker_session_created", expect.anything()], ["worker_session_started", expect.anything()],
    ], { status: "active", display_status: "running", retry_at: null, stop: null }],
  ])("once its retry time passes, %s", (_, setup, want, item) => {
    let at = NG_NOW;
    const { S, ticks } = started(undefined, () => at);
    const id = board(S, WAITING);
    setup(S.bundles[id]);
    expect(ticks(2, id)).toEqual([]);
    at = "2026-09-13T10:13:43.000Z";
    expect(ticks(1, id)).toEqual(want);
    expect(S.bundles[id].item).toMatchObject(item);
  });

  it("the rate-limit relaunch leaves a pending rewind waiting: it is taken once the node completes", async () => {
    let at = NG_NOW;
    const { S, ticks, call } = started(undefined, () => at);
    const id = board(S, WAITING);
    expect((await call("POST", `/work-items/${id}/review`, { outcome: "request_changes", node: "spec" })).body.action).toBe("queued");
    at = "2026-09-13T10:13:43.000Z";
    expect(types(ticks(1, id)).slice(0, 2)).toEqual(["work_item_retried", "node_started"]);
    expect(S.bundles[id].item.current_node_id).toBe("implementation");
    // implementation's next two beats, the second ending it.
    ticks(1, id);
    expect(ticks(1, id).filter(([t]) => t === "node_completed" || t === "node_started")).toEqual([["node_completed", { node_id: "implementation" }], ["node_started", { node_id: "spec" }]]);
  });

  it("stops for a spend cap before the next agent task, and raising it lets it go on", async () => {
    const { S, ticks, call } = started();
    const id = board(S, RUNNING);
    // A cent over what it spent, so what the code review reports on its way out takes it past the cap.
    const was = S.bundles[id].item.budget_cap.spent_usd;
    const review = S.bundles[id].sessions.find((s) => s.status === "running")!;
    const cap = Math.round((was + 0.01) * 100) / 100;
    const spent = Math.round((was + usageOf(S, id, review.id).cost_usd) * 10_000) / 10_000;
    S.bundles[id].item.budget_cap.cap_usd = cap;
    const reason = `budget cap reached: $${spent.toFixed(2)} spent on this work item, cap $${cap.toFixed(2)}. Nothing new was started; a running agent was not interrupted.`;
    expect(ticks(1, id).slice(1)).toEqual([
      ["node_completed", { node_id: "verification" }],
      ["node_started", { node_id: "work_brief" }],
      ["work_item_needs_human", { node_id: "work_brief", reason, kind: "budget", budget: { scope: "work_item", spent_usd: spent, cap_usd: cap } }],
    ]);
    expect(S.bundles[id].item).toMatchObject({ status: "needs_human", display_status: "needs_you", stop: { kind: "budget", node: "work_brief", reason, scope: "work_item" }, step: null, summary: expect.objectContaining({ step: null }) });
    // The UI offers the item's own Raise budget for it (`budgetRaise`), as it does for the board's sample.
    expect([budgetRaise((await call("GET", `/work-items/${id}`)).body), budgetRaise(S.bundles[board(S, "kraft-58e2")].item)]).toEqual(["item", "item"]);
    expect(ticks(2, id)).toEqual([]);
    expect((await call("POST", `/work-items/${id}/budget/raise`, { budget_usd: 40 })).status).toBe(200);
    expect(types(ticks(1, id))).toEqual(["node_started", "worker_session_created", "worker_session_started"]);
  });

  // `_stopped_step`: its tests passed before the cap stopped it, so the retry the raise makes goes on at its code review.
  // Their sessions are still the round's (`collect_findings` reads round 0's rows), so the measurement counts them.
  it("the spend-capped sample, raised, runs only its code review: its tests are not paid for again", async () => {
    const { S, ticks, call } = started();
    const id = board(S, "kraft-58e2");
    const b = S.bundles[id];
    const had = b.sessions.length;
    expect((await call("POST", `/work-items/${id}/budget/raise`, { budget_usd: 40 })).body).toMatchObject({ node_id: "verification", path: "verification.review", attempt: 1 });
    expect(types(ticks(1, id))).toEqual(["node_started", "worker_session_created", "worker_session_started"]);
    expect(ticks(1, id).filter(([t]) => ["findings_measured", "node_completed", "node_started"].includes(t))).toEqual([
      ["findings_measured", expect.objectContaining({ measured_tasks: ["verification.review.code_review", "verification.tests.test_changed_scopes"], unmeasured_tasks: [] })],
      ["node_completed", { node_id: "verification" }],
      ["node_started", { node_id: "work_brief" }],
    ]);
    expect(b.sessions.slice(had).filter((s) => s.node_id === "verification").map((s) => [s.hook_point, s.attempt])).toEqual([["verification.review.code_review", 1]]);
  });
  // `RunFork.start` holds only until the node completes: a rejection that walks back through it runs every step again.
  it("the raised sample, sent back from its review gate, runs its tests again", async () => {
    const { S, ticks, call } = started();
    const id = board(S, "kraft-58e2");
    const b = S.bundles[id];
    await call("POST", `/work-items/${id}/budget/raise`, { budget_usd: 40 });
    for (let k = 0; k < 20 && b.item.pending_gate !== "local_review"; k++) ticks(1, id);
    const had = b.sessions.length;
    await call("POST", `/work-items/${id}/gates/local_review/reject`, { note: "again" });
    for (let k = 0; k < 20 && !b.sessions.slice(had).some((s) => s.hook_point === "verification.review.code_review"); k++) ticks(1, id);
    expect([...new Set(b.sessions.slice(had).filter((s) => s.node_id === "verification").map((s) => s.hook_point))]).toEqual(["verification.tests.test_changed_scopes", "verification.review.code_review"]);
  });
  it("checks the cap at every agent launch, one in the middle of a node too: the tests run, the code review does not", async () => {
    const { S, ticks, call } = started();
    const id = board(S, RUNNING);
    const b = S.bundles[id];
    await call("POST", `/work-items/${id}/pause`);
    await call("POST", `/work-items/${id}/resume`, {});
    // Spent to the cent: verification's scope commands cost nothing and launch no agent, so they run under it.
    b.item.budget_cap.cap_usd = b.item.budget_cap.spent_usd;
    expect(types(ticks(1, id))).toEqual(["node_started", "test_scopes_selected", "worker_session_created"]);
    expect(types(ticks(1, id))).toEqual(["worker_session_exited", "worker_session_created"]);
    expect(ticks(1, id)).toEqual([
      ["worker_session_exited", expect.objectContaining({ status: "done" })],
      ["work_item_needs_human", expect.objectContaining({ node_id: "verification", kind: "budget" })],
    ]);
    expect(b.sessions.at(-1)).toMatchObject({ hook_point: "verification.tests.test_changed_scopes", status: "done" });
    // Its stop's task and attempt are the node's latest session's, and its step that session's (`board._stop`, `_step_of`);
    // the step cursor is the code review's, recorded before the cap check refused it (`set_current_step`).
    expect([b.item.stop.task, b.item.stop.attempt, b.item.step, b.item.summary.step, b.item.current_step]).toEqual(["verification.tests.test_changed_scopes", b.sessions.at(-1).attempt, { index: 1, count: 2, name: "tests", task: "test_changed_scopes" }, { index: 1, count: 2 }, 1]);
  });

  it("checks the cap before a steer's queued attempt starts too", async () => {
    const { S, ticks, call } = started();
    const id = board(S, RUNNING);
    await call("POST", `/work-items/${id}/pause`);
    await call("POST", `/work-items/${id}/resume`, { steer: "bound it" });
    const queued = S.bundles[id].sessions.at(-1)!;
    S.bundles[id].item.budget_cap.cap_usd = S.bundles[id].item.budget_cap.spent_usd;
    // Stopped before the attempt launched: it is taken back, and the steer it would have carried reported undelivered.
    expect(ticks(1, id)).toEqual([
      ["node_started", { node_id: "verification" }],
      ["work_item_needs_human", expect.objectContaining({ node_id: "verification", kind: "budget" })],
      ["steer_undelivered", { steer: "bound it" }],
    ]);
    expect(S.bundles[id].item.stop).toMatchObject({ kind: "budget", node: "verification", scope: "work_item" });
    expect(S.bundles[id].sessions.some((s) => s.id === queued.id)).toBe(false);
    // A raise retries it with no steer: the node runs again from its start, its tests step first.
    await call("POST", `/work-items/${id}/budget/raise`, { budget_usd: 40 });
    expect(S.bundles[id].events.filter((e) => e.type === "work_item_retried").at(-1)?.payload.steer).toBeNull();
    expect(types(ticks(1, id))).toEqual(["node_started", "test_scopes_selected", "worker_session_created"]);
  });
});

describe("an escalation turn", () => {
  it.each([
    // The sample's turn is running when the demo opens; it is stuck on verification, which is not a failure kind.
    ["the escalated sample's", ESCALATED, null, "verification", "needs_you", "The repair rounds in verification keep fixing what its last measurement reported"],
    ["a visitor's, on a failed item", FAILED, "why does the forge refuse the token?", "draft_merge_request", "failed", "open fails the same way on every attempt"],
    // A question is answered by a resume that carries the answer, and a gate is decided: neither is retried.
    ["a visitor's, on an item stopped on its agent's question", "kraft-a3f0", "which way should this go?", "verification", "needs_you", "waiting on the question its agent asked", "Answer it by resuming the item with your answer as the steer", "I read why verification stopped"],
    ["a visitor's, at a gate", GATED, "is this ready?", "final_review", "needs_you", "The document at this gate reads complete", "Approve or reject it when you are ready", "I read the document at final_review and the change it is about."],
  ])("%s ends on its own on the second tick that sees it, as its agent finishing ends it", async (_, bead, message, node, shown, found, next = `Retry ${node} when you are ready`, read = `I read why ${node} stopped, its last attempt's log, and the branch.`) => {
    const { S, ticks, call } = started();
    const id = board(S, bead);
    if (message) expect((await call("POST", `/work-items/${id}/escalate`, { message })).status).toBe(200);
    const b = S.bundles[id];
    const s = b.sessions.find((x) => x.hook_point === "escalation" && x.status === "running")!;
    expect(ticks(1, id)).toEqual([]);
    // `store.session_exited`: done, with the usage it reported and the summary it wrote in its thread's folder.
    const ref = `items/${id}/sessions/escalation-1/out/summary.md`;
    // What an escalation turn's recipe says it reports.
    const u = usageOf(S, id, s.id);
    expect(ticks(1, id)).toEqual([["worker_session_exited", { session_id: s.id, status: "done", wall_ms: expect.any(Number), ...u }]]);
    expect(s).toMatchObject({ status: "done", exited_at: NG_NOW, session_summary_ref: ref, cost_usd: u.cost_usd });
    // The item stays as it stopped, its thread ended with its turn; the chat shows its reply as the turn's final answer.
    const detail = (await call("GET", `/work-items/${id}`)).body;
    expect(detail).toMatchObject({ status: "needs_human", display_status: shown, escalation_threads: [{ thread: 1, session_id: s.id, status: "done", ended_at: NG_NOW }] });
    expect(detail.chat.turns.find((x: any) => x.session_id === s.id)).toMatchObject({ status: "done", cost_usd: u.cost_usd, answer: expect.stringContaining(found) });
    // The indexer files the summary as the item's document, the one the task's Output links by its path.
    // Beside the documents its nodes and earlier sessions wrote, one at the thread's path.
    const at = async () => (await call("GET", `/work-items/${id}/documents`)).body.documents.filter((d: any) => d.path === ref);
    const docs = await at();
    expect(docs).toEqual([expect.objectContaining({ path: ref, title: `Escalation reply on ${node}`, kind: "sessions", source_kind: "session_summary", node_id: node, hook_point: "escalation", worker_session_id: s.id, session_status: "done" })]);
    const doc = (await call("GET", `/documents/${docs[0].document_id}`)).body;
    expect([doc.title, doc.metadata, doc.source_created_at, doc.source_updated_at]).toEqual([`Escalation reply on ${node}`, {}, null, null]);
    for (const words of [`# Escalation reply on ${node}\n`, read, found, next]) expect(doc.content).toContain(words);
    if (next !== `Retry ${node} when you are ready`) expect(doc.content).not.toContain("Retry");
    // Recent tells it, and the thread takes a reply: the next turn of the same thread, the answered one's summary its own again.
    expect(recent(b.events as any).map((l) => l.line)).toContain("escalation answered");
    // The thread's turns so far: kraft-a3f0's had two before the visitor's.
    const turns = b.sessions.filter((x) => x.hook_point === "escalation").length;
    const others = async () => (await call("GET", `/work-items/${id}/documents`)).body.documents.filter((d: any) => d.path !== ref).map((d: any) => d.path);
    const before = await others();
    expect(before.length).toBeGreaterThan(0);
    expect((await call("POST", `/work-items/${id}/escalate`, { message: "go on" })).status).toBe(200);
    expect([s.session_summary_ref, b.events.filter((e) => e.type === "escalation_message").at(-1)?.payload]).toEqual([`items/${id}/sessions/${s.id}/out/summary.md`, expect.objectContaining({ thread: 1, turn: turns + 1 })]);
    ticks(2, id);
    // That turn's summary is filed at the thread's path again: one document, the newest turn's.
    expect(await at()).toEqual([expect.objectContaining({ document_id: docs[0].document_id, path: ref, worker_session_id: b.sessions.at(-1)!.id })]);
    // Its other documents are as they were: the turn filed its own and dropped none.
    expect(await others()).toEqual(before);
  });

  it("a turn the visitor stopped (Stop agent) is not ended again", async () => {
    const { S, ticks, call } = started();
    const id = board(S, ESCALATED);
    const s = S.bundles[id].sessions.find((x) => x.hook_point === "escalation" && x.status === "running")!;
    ticks(1, id);
    expect((await call("POST", `/work-items/${id}/escalate/stop`)).status).toBe(200);
    expect(ticks(3, id)).toEqual([]);
    expect([s.status, s.session_summary_ref, S.docs[id].filter((d) => d.hook_point === "escalation")]).toEqual(["paused", null, []]);
  });
});

describe("when the board goes quiet", () => {
  /** Pause the running item; `gate` also ends the one waiting at a gate. */
  const quiet = async (call: ReturnType<typeof started>["call"], S: Scenario, gate: boolean) => {
    for (const bead of [RUNNING]) expect((await call("POST", `/work-items/${board(S, bead)}/pause`)).status).toBe(200);
    if (gate) expect((await call("POST", `/work-items/${board(S, GATED)}/cancel`, { reason: "superseded" })).status).toBe(200);
  };

  it.each([
    // No gate waits once the gated item is cancelled: only the running item holds it back.
    ["while an item is active", async (call: ReturnType<typeof started>["call"], S: Scenario) => {
      expect((await call("POST", `/work-items/${board(S, GATED)}/cancel`, { reason: "superseded" })).status).toBe(200);
    }],
    ["while a gate waits", async (call: ReturnType<typeof started>["call"], S: Scenario) => quiet(call, S, false)],
  ])("files nothing %s", async (_, setup) => {
    const { S, ticks, call } = started();
    const had = S.ngBoard.length;
    await setup(call, S);
    ticks(4);
    expect(S.ngBoard.length).toBe(had);
  });

  it("files a fresh item once nothing is active and no gate waits, and starts it", async () => {
    const { S, ticks, call } = started();
    const had = S.ngBoard.length;
    await quiet(call, S, true);
    const evs = ticks(1);
    const id = S.ngBoard.at(-1)!;
    expect(S.ngBoard.length).toBe(had + 1);
    expect(S.bundles[id].item).toMatchObject({ title: FRESH_TITLES[0], status: "active", display_status: "running", current_node_id: "spec" });
    expect(types(evs)).toEqual(["work_item_created", "chain_loaded", "node_started", "worker_session_created", "worker_session_started"]);
    // It reaches its first gate, and while that waits nothing more is filed.
    ticks(1);
    expect(S.bundles[id].item.pending_gate).toBe("spec_approval");
    ticks(5);
    expect(S.ngBoard.length).toBe(had + 1);
  });
});

describe("a long walk", () => {
  it("finishes the board's active items over 200 ticks with every gate approved, and an item it files never stands on a node its chain lacks", async () => {
    const { S, ticks, call } = clocked();
    const had = new Set(S.ngBoard);
    // The running row, and the rate-limited one its poller wakes.
    const going = [RUNNING, WAITING].map((bead) => board(S, bead));
    const approve = (id: string) => call("POST", `/work-items/${id}/gates/${S.bundles[id].item.pending_gate}/approve`);
    for (const id of had) if (S.bundles[id].item.pending_gate) expect((await approve(id)).status).toBe(200);
    const strays: string[] = [];
    for (let k = 0; k < 200; k++) {
      ticks(1);
      for (const id of S.ngBoard) {
        const b = S.bundles[id];
        if (b.item.pending_gate && b.events.at(-1)?.type === "gate_auto_review_skipped") expect((await approve(id)).status).toBe(200);
        const nodes = b.item.chain_definition.nodes.map((n: any) => n.id);
        if (!had.has(id) && b.item.current_node_id != null && !nodes.includes(b.item.current_node_id)) strays.push(`${b.item.title}: ${b.item.current_node_id}`);
      }
    }
    expect(strays).toEqual([]);
    expect(going.map((id) => S.bundles[id].item.status)).toEqual(["completed", "completed"]);
    const filed = S.ngBoard.filter((id) => !had.has(id));
    expect(filed.length).toBeGreaterThan(2);
    expect(filed.slice(0, -1).map((id) => S.bundles[id].item.status)).toEqual(filed.slice(0, -1).map(() => "completed"));
  });
});

describe("what never moves", () => {
  it("one step a tick, however often it is resumed while it runs", () => {
    const { S, serve, ticks } = started();
    // The demo's boot: armed when made, then resumed by `whileShown` on a shown tab.
    serve.motion!.resume();
    serve.motion!.resume();
    expect(types(ticks(1, board(S, RUNNING)))).toEqual(["worker_session_exited", "node_completed", "node_started", "worker_session_created", "worker_session_started"]);
  });

  it("a tick that throws still arms the next", () => {
    const { S, ticks } = started();
    const b = S.bundles[board(S, RUNNING)];
    const real = b.sessions;
    let thrown = false;
    Object.defineProperty(b, "sessions", { configurable: true, get: () => { if (!thrown) { thrown = true; throw new Error("boom"); } return real; } });
    expect(() => ticks(1)).toThrow("boom");
    expect(types(ticks(1, b.item.id))).toContain("node_started");
  });

  it("nothing, while paused; it goes on once resumed", () => {
    const { serve, ticks } = started();
    serve.motion!.pause();
    expect(ticks(10)).toEqual([]);
    serve.motion!.resume();
    expect(ticks(1).length).toBeGreaterThan(0);
  });

  it.each([
    ["motion: false", false],
    ["motion left out, as the contract suite calls the mock", "omit"],
  ] as const)("nothing, in a mock with %s, however long it runs: an escalation turn runs on", async (_, motion) => {
    const { S, serve, ticks, call } = started(motion);
    // The sample's turn, and one the visitor starts.
    expect((await call("POST", `/work-items/${board(S, FAILED)}/escalate`, { message: "help" })).status).toBe(200);
    const before = JSON.stringify(S.bundles);
    expect([serve.motion, ticks(20)]).toEqual([null, []]);
    expect(JSON.stringify(S.bundles)).toBe(before);
    expect([ESCALATED, FAILED].map((bead) => S.bundles[board(S, bead)].item.display_status)).toEqual(["escalated", "escalated"]);
  });

  it("a board item that is not active: the escalated row, once its turn answered", () => {
    const { S, ticks } = started();
    const b = S.bundles[board(S, ESCALATED)];
    ticks(2);
    expect([b.item.status, b.item.display_status]).toEqual(["needs_human", "needs_you"]);
    const before = JSON.stringify(b);
    ticks(6);
    expect(JSON.stringify(b)).toBe(before);
  });

  it("the item page's scenario bundles, which are not on the board", () => {
    const { S, ticks } = started();
    const off = Object.keys(S.bundles).filter((id) => !S.ngBoard.includes(id));
    expect(off).toContain(S.ng.running);
    expect(S.bundles[S.ng.running].item.status).toBe("active");
    const before = JSON.stringify(off.map((id) => S.bundles[id]));
    ticks(12);
    expect(JSON.stringify(off.map((id) => S.bundles[id]))).toBe(before);
  });

  it.each([
    ["the shortest pause", () => 0, 8_000],
    ["the longest", () => 1, 15_000],
  ])("each tick waits its jittered 8–15 s: %s", (_, random, wait) => {
    const { told } = started({ random });
    vi.advanceTimersByTime(wait - 1);
    expect(told).toEqual([]);
    vi.advanceTimersByTime(1);
    expect(told.length).toBeGreaterThan(0);
  });
});

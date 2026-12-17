import type { WorkerSession, WorkItemStop } from "../../types";
import type { ItemDetail } from "./useItem";

export type SegKind = "working" | "waiting" | "you" | "failed";
/** The six keys every span of the answer names its ends with; `end_*` is null while open. */
export type Span = { start: string; end: string | null; start_seq: number; end_seq: number | null; start_index: number; end_index: number | null };
export type Segment = Span & { kind: SegKind };
export type Mark = Span & { session_id: string; node_id: string | null; hook_point: string | null; round: number; attempt: number; status: string | null };
export type Idle = Span & { seconds: number };
export type Visit = Span & { node_id: string; number: number; of: number; send_back: boolean; open: boolean; segments: Segment[]; marks: Mark[]; idle: Idle[] };
export type Quiet = Span & { kind: "paused" | "queued" | "blocked"; seconds: number | null };
export type Tick = { seq: number; index: number; at: string; node_id: string | null; task: number | null; total: number | null; title: string | null };
export type Gap = Span & { kind: string; note: string };
export type Change = { kind: "fork" | "revision" | "reread" | "unrecorded"; seq: number; index: number; at: string };
export type FrameSession = { id: string; node_id: string; hook_point: string; round: number; attempt: number; status: string; pass?: number; skipped?: boolean };
export type FrameChild = { id: string; title: string; slice_key: number | null; status: string; current_node_id: string | null; display_status: string; takeover: Record<string, unknown> | null };
export type Frame = {
  seq: number; index: number; at: string; type: string;
  status: string; stop_kind: string | null; current_node_id: string | null; active_node_id: string | null; retry_at: string | null; archived_at: string | null;
  takeover: Record<string, unknown> | null; paused_by_parent: boolean; queued: Record<string, unknown> | null;
  display_status: string; stop: Record<string, unknown> | null; pending_gate: string | null; summary: Record<string, unknown>;
  gate_rounds?: Record<string, unknown[]>; node_passes?: Record<string, unknown>; skipped_paths?: string[]; worker_sessions?: FrameSession[];
  chain?: { template_id: string; nodes: unknown[] }; node_overrides?: Record<string, unknown>; policy_override?: Record<string, unknown> | null; agent_overrides?: Record<string, unknown> | null;
  slices?: Record<string, number>; children?: FrameChild[]; child_ids?: string[]; child_id?: string | null;
};
export type Timeline = {
  last_seq: number; events_total: number; children_events_total: number;
  visits: Visit[]; quiet: Quiet[]; ticks: Tick[]; frames: Frame[]; gaps: Gap[]; changes: Change[];
};
/** A frame with every carried key filled in, its time as a number, and its sessions and children whole. */
export type Whole = Omit<Frame, "children"> & { atMs: number; sessions: FrameSession[]; children: FrameChild[] | null };
/** Where the bar rests: a frame's `seq`, and the time shown there (the frame's own, or the pointer's between two frames). */
export type Moment = { seq: number; ms: number };

/** The keys the server sends only when they changed (the HTTP docs' "Frames"). `undefined` is "not sent"; `null` is a value. */
const CARRIED = ["gate_rounds", "node_passes", "skipped_paths", "chain", "node_overrides", "policy_override", "agent_overrides", "slices"] as const;

/** Frames as sent (deltas) to frames a reader can use alone, oldest first. */
export function resolve(frames: Frame[]): Whole[] {
  const keep: Partial<Frame> = {};
  const sessions = new Map<string, FrameSession>();
  const kids = new Map<string, FrameChild>();
  let order: string[] | null = null;
  return frames.map((f) => {
    for (const k of CARRIED) if (f[k] !== undefined) (keep as Record<string, unknown>)[k] = f[k];
    for (const s of f.worker_sessions ?? []) sessions.set(s.id, s);
    for (const c of f.children ?? []) kids.set(c.id, c);
    if (f.child_ids) order = f.child_ids;
    const children = kids.size || order ? (order ?? [...kids.keys()]).flatMap((id) => kids.get(id) ?? []) : null;
    return { ...f, ...keep, atMs: Date.parse(f.at), sessions: [...sessions.values()], children };
  });
}

/** The newest frame closed at or before `seq`; the first one when `seq` is earlier than all. Frames are in `seq` order. */
export function frameAt(frames: Whole[], seq: number): Whole | undefined {
  let lo = 0, hi = frames.length - 1, at = 0;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (frames[mid].seq <= seq) { at = mid; lo = mid + 1; } else hi = mid - 1;
  }
  return frames[at];
}

/** The empty review keys a frame's gate round lacks (the server strips them: a frame has no reviews to fetch, and its
 *  defaults would read as "0 threads"). The gate views read `threads.total` and `first_threads`, so a past moment after a
 *  gate round would throw without them. They are "none", never today's: the gate pane reads the threads itself and filters them by date (`GateBody`'s `until`). */
function withReviewKeys(rounds: Record<string, unknown[]> | undefined): ItemDetail["gate_rounds"] {
  const none = { review: null, threads: { total: 0, open: 0, by_label: { must_fix: 0, question: 0, nit: 0 } }, first_threads: [] };
  return Object.fromEntries(Object.entries(rounds ?? {}).map(([gate, list]) => [gate, list.map((r) => ({ ...none, ...(r as object) }))])) as never;
}

/** The item as the frame left it, in the shape the page already draws. Only what the log holds is replaced; what it does
 *  not (the plan file, usage, the worktree, the merge request, the test result, findings, the frozen chain text) is
 *  hidden, never today's value. The doors are shut: `actions` is empty. The chain is the frame's (`chain_definition` and
 *  `effective_chain` both); with `materialized_chain` null the graphs draw by name only, as the HTTP docs say a frame's
 *  chain does. A frame's `stop` has its kind only: the server leaves out `stop.facts` and `stop.limit`. */
export function asOf(live: ItemDetail, f: Whole): ItemDetail {
  const have = new Map(live.worker_sessions.map((s) => [s.id, s]));
  const worker_sessions = f.sessions.map((s) => {
    const base = have.get(s.id) ?? ({ work_item_id: live.id, thread: 1, created_at: f.at } as Partial<WorkerSession>);
    const open = s.status === "pending" || s.status === "running";
    // A session still pending at the frame had not started: the live `started_at` is a later time.
    return { ...base, ...s, started_at: s.status === "pending" ? null : (base.started_at ?? null), exited_at: open ? null : (base.exited_at ?? null), wall_ms: open ? null : (base.wall_ms ?? null), cost_usd: null, tokens_in: null, tokens_out: null, tokens_cache_read: null, tokens_cache_write: null } as WorkerSession;
  });
  return {
    ...live,
    status: f.status as ItemDetail["status"], current_node_id: f.current_node_id, retry_at: f.retry_at, archived_at: f.archived_at, updated_at: f.at,
    ended_at: ["done", "cancelled", "archived"].includes(f.display_status) ? live.ended_at : null,
    // The item's clock counts from its first node: before that moment it had not started (today's `started_at` is later).
    started_at: live.started_at && Date.parse(live.started_at) <= f.atMs ? live.started_at : null,
    display_status: f.display_status as ItemDetail["display_status"], stop: (f.stop as unknown as WorkItemStop | null) ?? null, pending_gate: f.pending_gate, summary: f.summary as never,
    takeover: f.takeover as never, queued: f.queued as never,
    gate_rounds: withReviewKeys(f.gate_rounds), node_passes: f.node_passes as never, skipped_paths: f.skipped_paths,
    chain_definition: f.chain as never, effective_chain: f.chain as never, materialized_chain: null,
    node_overrides: f.node_overrides as never, policy_override: f.policy_override as never, agent_overrides: f.agent_overrides as never,
    slices: (f.slices as never) ?? null, children: (f.children as never) ?? null,
    worker_sessions, actions: [],
    progress: null, group: null, mr_ref: null, usage: undefined, running_time: null, budget_cap: undefined, worktree_exists: undefined,
    // Fields the frame does not carry, each today's value if left: hidden here (the HTTP docs name them as not in a frame).
    stop_reason: null, ended_reason: null, pending_steer_context: undefined, judge_stop_note: undefined, gate_artifact: undefined, review_head: undefined, needs_context_question: null, test_result: null, scope_runs: undefined,
    deferred_findings: undefined, concerns: undefined, rate_limit: null, dependencies: undefined, step: null,
  };
}

import { LIVE_SESSION_STATUSES } from "../../../src/types/vocab.generated";
import { hex, type ItemBundle, type Scenario } from "./fixtures";
import { agentUsage, nodeBeats, type Beats, type Writer } from "./nodeRecipe";
import { FRESH_CONTENT, isLate, planOf, sizeOf, type Content } from "./ngContent";
import { isAgentSession, taskRun } from "./taskKinds";
import { pendingRewind, sinceFork, stepIndex, threadSummary, type Transitions } from "./transitions";

/**
 * Live motion for the dashboard demo (`MockOptions.motion`): the board's items walk their chains on their own, as
 * the executor would, through transitions.ts's doors only. Off unless asked, so the contract suite and every unit
 * row stay still.
 *
 * One tick every 8–15 s (jittered). Each tick first wakes the board items whose `retry_at` has passed, as their
 * pollers do: a CI wait (`waiting`) is re-entered (`waits.py`, `store.mark_reentered`, no event), a rate limit
 * (`rate_limited`) is retried on its node (`rate_limit_retry.py`: its counter up, `work_item_retried`, or past the
 * policy's retries a stop). An escalation turn on a board item ends on the second tick that sees it running, as its
 * agent finishing does: `worker_session_exited` with its usage and the summary it wrote, filed as the item's document,
 * and the item left as it stopped. Then it moves every board item (`S.ngBoard`) whose status is `active` one beat.
 *
 * A node runs as the sample items show it ran (nodeRecipe.ts, the one recipe both read): its tasks in order, each a
 * session with what its task reports (an agent's usage from its recipe; a command's output), and the events the
 * walk writes between them. One beat a tick, and the tick that completes a node enters the next one, or completes
 * the item past the last. A gate is requested, its reviewer runs on the next ticks and says it is ready, and the item
 * waits there for a person; `chain_revision_approval` passes itself. A forge wait polls: its item waits a few seconds
 * and is re-entered. The first fresh item the walk files fails its first round of tests, so a fix cycle runs once.
 * A spend cap reached stops the item before its next agent task launches. Where an item goes on from is read from
 * its own events, so whatever the visitor did meanwhile (approve, reject, skip a node or a task, retry, resume, a
 * review's request for changes) is where it carries on: a node the walk was playing is run again from its start,
 * except past a skip of one of its tasks or steps, which it plays on without.
 *
 * When no board item is active and none waits at a gate, a tick files a fresh item and starts it, so a gate always
 * comes round again; a new one is filed only once everything else has stopped, finished or is waiting.
 */

export interface MotionOptions {
  /** The pause before each tick, in ms, drawn from [min, max]. Default 8–15 s. */
  every?: [number, number];
  /** Draws the jitter. Default `Math.random`. */
  random?: () => number;
}

/** The simulator's handle: the demo pauses it while the tab is hidden. */
export interface Motion {
  pause(): void;
  resume(): void;
  /** For good: no tick runs again. */
  stop(): void;
}

/** What a refiled item is called, in turn. */
export const FRESH_TITLES = [
  "Cache the forge's merge request lookups",
  "Show each session's model in the log header",
  "Retry a flaky CI poll once before stopping",
  "Add a --since filter to kraft view events",
  "Warn when a gate names no artifact",
];
/** The walk's `n`th filing (from 0): the stories in turn, each in its own repo (ngContent.ts FRESH_CONTENT), and a merge
 *  request of its own each time, the story's number on by one round of the titles per earlier filing of it. */
export function refile(n: number): { title: string; repo: string; content: Content } {
  const title = FRESH_TITLES[n % FRESH_TITLES.length];
  const entry = FRESH_CONTENT[title];
  return { title, repo: `/Users/dev/code/${entry.repo}`, content: { ...entry, mr: entry.mr + FRESH_TITLES.length * Math.floor(n / FRESH_TITLES.length) } };
}
/** The ticks an escalation turn runs before its agent answers. */
const TURN_TICKS = 2;
/** A minute of the recipe's clock on the live one: a forge wait's next poll, two of them, is due in six seconds, so the
 *  next tick re-enters it. */
const MINUTE_MS = 3_000;
/** How many polls a forge wait takes live: one pending, then settled. */
const POLLS = 2;
/** Thrown out of a node's beats when a spend cap stops the item before an agent launches: the play ends there. */
const STOPPED = Symbol("stopped");

/** What the escalation agent found, by the kind of stop it was asked about; `task` is the stopped task's name. */
const FOUND: Record<string, (node: string, task: string) => string> = {
  stuck: (node) => `The repair rounds in ${node} keep fixing what its last measurement reported, not why it reports it, so each round finds something new to fix. A steer that names the cause should get it through.`,
  failed: (_, task) => `${task} fails the same way on every attempt, for a reason outside the code, so retrying it alone will not change the answer. Fix what its log names first.`,
  cap: (node) => `${node} was still making progress when it reached its cap. A higher cap, or a retry with a narrower steer, should let it finish.`,
  conflict: () => "Both sides changed the conflicting files for different reasons, so neither can simply win: keep main's version and redo this item's change on top of it.",
  mr_closed: () => "The merge request was closed on the forge without a merge. Reopen it there, or retry to open a new one.",
  gate: () => "The document at this gate reads complete: nothing in it needs another pass before you decide.",
  question: () => "It is waiting on the question its agent asked, and only you can answer that: nothing in the log or the branch decides it.",
};
/** The summary an escalation turn writes on its way out: what it read, what it found, and what is the visitor's to do. */
function reply(b: ItemBundle, s: any): string {
  const node = s.node_id;
  const stop = b.item.stop;
  const task = String(stop?.task ?? node).split(".").at(-1)!;
  const read = stop?.kind === "gate" ? `I read the document at ${node} and the change it is about.`
    : stop ? `I read why ${node} stopped, its last attempt's log, and the branch.` : `I read where ${node} paused, its last attempt's log, and the branch.`;
  const found = FOUND[stop?.kind]?.(node, task) ?? "Nothing in its log points at a fault in the work itself.";
  // Each stop's own door: a gate is decided, a question answered by a resume that carries the answer, the rest retried.
  const next = stop?.kind === "gate" ? "Approve or reject it when you are ready"
    : stop?.kind === "question" ? "Answer it by resuming the item with your answer as the steer"
    : stop ? `Retry ${node} when you are ready, with a steer if you want one` : "Resume it when you are ready";
  return `# Escalation reply on ${node}\n\n${read}\n\n${found}\n\nI changed nothing on the branch. ${next}, or reply here and I will look further.\n`;
}

/** The positional events: the newest of these says whether the node the item stands on is behind it (completed,
 *  skipped, its gate approved) or still to run. Anything else that moves the item (a rejection, a retry, a resume
 *  at a rewind or of a never-started item) moves `current_node_id` or follows a `node_started`, so the node it stands
 *  on runs. A resume after a skip passes the skipped node, as the server's walk does. */
const WHERE = new Set(["node_started", "node_completed", "node_skipped", "scope_skipped", "gate_approved"]);
/** The events that open or close a gate: the newest naming a gate says whether it is cleared (`store.approval_stands`). */
const GATE_WORD = new Set(["gate_requested", "gate_approved", "gate_rejected", "gate_reopened"]);

/** A node's beats the walk is playing on an item, and how many events the item had after the last one. */
type Play = { node: string; beats: Beats; at: number };

export function motion(S: Scenario, T: Transitions, o: MotionOptions = {}): Motion {
  const [lo, hi] = o.every ?? [8_000, 15_000];
  const random = o.random ?? Math.random;
  let timer: ReturnType<typeof setTimeout> | null = null;
  let paused = false;
  let stopped = false;
  let filed = 0;
  /** The items whose first round of tests fails: the first one the walk files. */
  const red = new Set<string>();
  const plays = new Map<string, Play>();
  /** The sessions of an agent's task that started no agent (review feedback's triage with nothing to read). */
  const noAgent = new Set<string>();

  /** The paths a `scope_skipped` passed over in this run fork (`store.skipped_paths`): a task, or a step and its tasks. */
  const skipped = (b: ItemBundle) => sinceFork(b.events).filter((e) => e.type === "scope_skipped").map((e) => String(e.payload.path));
  const under = (path: string, scope: string) => path === scope || path.startsWith(`${scope}.`);
  /** A step retry's fork starts at its step (`RunFork.start`): the node's steps before it passed already and are not run
   *  again, until the node completes in this run. */
  const passed = (b: ItemBundle, path: string) => {
    const f = [...b.events].reverse().find((e) => e.type === "run_forked");
    if (f?.payload.scope !== "step") return false;
    const node = String(f.payload.path).split(".")[0];
    if (!path.startsWith(`${node}.`) || sinceFork(b.events).some((e) => e.type === "node_completed" && e.payload.node_id === node)) return false;
    const nodes = b.item.chain_definition?.nodes ?? [];
    const at = stepIndex(nodes, node, path);
    return at >= 0 && at < stepIndex(nodes, node, String(f.payload.path));
  };

  /** The recipe's writes on item `id`, each through a door at the mock's clock. */
  const writer = (id: string): Writer => {
    const b = () => S.bundles[id];
    return {
      id,
      get sessions() { return b().sessions; },
      get events() { return b().events; },
      get frozen() { return b().item.materialized_chain; },
      get repo() { return b().item.repo; },
      get head() { return b().item.head_sha ?? null; },
      get plan() { return planOf(b().item.materialized_chain, b().content); },
      get late() { return b().content?.files.find(isLate)?.[0] ?? null; },
      polls: POLLS,
      get size() { return sizeOf(b().content); },
      ev: (type, payload = {}) => {
        const node = payload.node_id ?? payload.node ?? payload.gate;
        T.append(id, type, payload, typeof node === "string" ? node : null);
      },
      enter: (node) => { T.enterNode(id, node); },
      open: (path, node, op = {}) => {
        const agent = !op.noAgent && isAgentSession(b().item.materialized_chain, path);
        // `dispatch.over_budget`, before every agent task's launch. shortcut: a gate's reviewer is not checked (its own
        // launch checks and logs a skip, `gate_review`); add that skip if a demo item ever reaches a gate over its cap.
        if (agent && !path.endsWith(".auto_review") && overBudget(b())) { T.stopForBudget(id, node, path); throw STOPPED; }
        const sid = T.createSession(id, node, path, op).body.session_id;
        if (op.noAgent) noAgent.add(sid);
        if (path.endsWith(".auto_review")) T.append(id, "gate_auto_review_started", { gate: node, session_id: sid }, node);
        if (agent) T.sessionRunning(id, sid);
        return b().sessions.find((s) => s.id === sid);
      },
      close: (s, status = "done") => {
        // A skip stopped it already: nothing to end.
        if (!LIVE_SESSION_STATUSES.includes(s.status) && s.status !== "waiting") return s;
        const skippedAgent = noAgent.has(s.id);
        const usage = isAgent(b(), s) && !skippedAgent ? agentUsage(s.hook_point, b().sessions.indexOf(s), sizeOf(b().content)) : null;
        const summary = usage && status === "done" ? `items/${id}/sessions/${s.id}/out/summary.md` : null;
        T.sessionExited(id, s.id, usage, summary, { status, noAgent: skippedAgent });
        return s;
      },
      wait: (s, _node, next) => { T.sessionWaiting(id, s.id, next); },
      at: (dm) => new Date(Date.parse(T.now()) + dm * MINUTE_MS).toISOString(),
      clock: () => {},
      sha: (k) => hex(700_000 + k).slice(0, 40),
      requestGate: (gate) => { T.requestGate(id, gate); },
      selfApprove: (gate) => { T.selfApprove(id, gate); },
      mrOpened: (node) => { T.mrOpened(id, node); },
      complete: (node) => { T.completeNode(id, node); },
      skipped: (path) => skipped(b()).some((g) => under(path, g)) || passed(b(), path),
      passed: (path) => passed(b(), path),
    };
  };

  /** Whether the walk is still playing a node's beats on the item: on that node, and nothing written since its last
   *  beat but a skip of one of its tasks or steps (and the sessions that stopped). Anything else is the visitor's door,
   *  and the walk picks up from the item's events instead. */
  const playing = (id: string) => {
    const p = plays.get(id);
    const b = S.bundles[id];
    if (p && p.node === b.item.current_node_id && b.events.slice(p.at).every((e) => e.type === "scope_skipped" || e.type === "worker_session_paused")) return true;
    plays.delete(id);
    return false;
  };
  /** The next beat of the node the walk is playing on the item; past its last, the next node (an exec node completed,
   *  or a gate that passed itself). */
  const advance = (id: string) => {
    const b = S.bundles[id];
    const p = plays.get(id)!;
    let r: IteratorResult<void, void>;
    try {
      r = p.beats.next();
    } catch (e) {
      plays.delete(id);
      if (e === STOPPED) return;
      throw e;
    }
    if (!r.done) { p.at = b.events.length; return; }
    plays.delete(id);
    // Played out and still active, it is done (a node completed once already this run writes no second completion);
    // a gate played out waits for a person instead.
    if (b.item.status === "active") enter(id, nextNode(b, false));
  };

  /** Whether a session's task is an agent's (`isAgentSession`: one the frozen chain does not name, a steer's on a never-run node, is). */
  const isAgent = (b: ItemBundle, s: any) => isAgentSession(b.item.materialized_chain, s.hook_point, !!s.model);

  /** `store.approval_stands`: the newest gate event naming this gate is its approval, and nothing since sent the
   *  chain back at or before it -- a rejection re-entering at its `node`, or a rewind to its `target` not cancelled
   *  after it -- since that re-run walks back through the gate, which asks again. */
  const cleared = (b: ItemBundle, gate: string) => {
    const at = b.events.map((e) => GATE_WORD.has(e.type) && e.payload.gate === gate).lastIndexOf(true);
    if (at < 0 || b.events[at].type !== "gate_approved") return false;
    const nodes: any[] = b.item.chain_definition?.nodes ?? [];
    const upstream = nodes.slice(0, nodes.findIndex((n) => n.id === gate) + 1).map((n) => n.id);
    const since = b.events.slice(at + 1);
    return !since.some((e, k) =>
      (e.type === "gate_rejected" && upstream.includes(e.payload.node ?? e.payload.gate)) ||
      (e.type === "rewind_requested" && upstream.includes(e.payload.target) &&
        !since.slice(k + 1).some((c) => c.type === "rewind_cancelled" && c.payload.review_id === e.payload.review_id)));
  };

  /** How the item stands on its node, by its newest positional event: `done` past it (completed, skipped, its gate
   *  approved), `skipped` when a task or step of it was skipped with no beats of it left to play (a sample item's node,
   *  which the walk did not start: that ends it), else `again`: the node runs (a rejection's target, a retry, a resume, a node never started or left mid-way). */
  const standing = (b: ItemBundle): "done" | "skipped" | "again" => {
    const cur = b.item.current_node_id;
    const last = [...b.events].reverse().find((e) => WHERE.has(e.type));
    if (!last || !cur) return "again";
    const p = last.payload as Record<string, unknown>;
    if ((last.type === "node_completed" || last.type === "node_skipped") && p.node_id === cur) return "done";
    if (last.type === "gate_approved" && p.gate === cur) return "done";
    if (last.type === "scope_skipped" && under(String(p.path), cur)) return "skipped";
    return "again";
  };

  /** The node after the one the item stands on, once that one is done: a pending rewind's target at or before it
   *  (`walk.run_once`), else the next. With `again`, the one it stands on (the first, for an item never started). */
  const nextNode = (b: ItemBundle, again: boolean): any | undefined => {
    const nodes: any[] = b.item.chain_definition?.nodes ?? [];
    const at = nodes.findIndex((n) => n.id === b.item.current_node_id);
    if (at < 0) return nodes[0];
    if (again) return nodes[at];
    const rewind = pendingRewind(b);
    const back = rewind ? nodes.findIndex((n) => n.id === rewind.target) : -1;
    return back >= 0 && back <= at ? nodes[back] : nodes[at + 1];
  };
  const after = (b: ItemBundle, node: any) => {
    const nodes: any[] = b.item.chain_definition?.nodes ?? [];
    return nodes[nodes.findIndex((n) => n.id === node.id) + 1];
  };

  /** `dispatch.over_budget`, checked before every agent launch: the item's spend has reached its cap. */
  const overBudget = (b: ItemBundle) => {
    const cap = b.item.budget_cap?.cap_usd;
    return cap != null && (b.item.budget_cap?.spent_usd ?? 0) >= cap;
  };

  /** The walk entering `node`, its first beat played, or past the last one completing the item. A gate this item
   *  already cleared is passed over, with no second `node_started` (`walk.run_once`). */
  const enter = (id: string, node: any | undefined): void => {
    const b = S.bundles[id];
    if (!node) { T.markCompleted(id); return; }
    if (node.kind === "gate" && cleared(b, node.id)) return enter(id, after(b, node));
    // `walk` writes `chain_loaded` on a walk from the first node; the demo models an item's first walk only (a retry at the first node, which the server writes it again for, is not modelled).
    if (node.id === b.item.chain_definition?.nodes?.[0]?.id && !b.events.some((e) => e.type === "chain_loaded")) T.append(id, "chain_loaded", {});
    const fails = red.has(id) && !b.events.some((e) => e.type === "fix_cycle_started");
    plays.set(id, { node: node.id, beats: nodeBeats(writer(id), node, { red: fails }), at: b.events.length });
    advance(id);
  };

  /** One beat of one active item. */
  const step = (id: string) => {
    if (playing(id)) return advance(id);
    const b = S.bundles[id];
    const node = b.item.current_node_id;
    const live = b.sessions.filter((s) => s.node_id === node && s.hook_point !== "escalation" && LIVE_SESSION_STATUSES.includes(s.status));
    // A steer's next attempt waits pending: the walk enters its node again and starts it (`dispatch` enters the node
    // before its tasks), and it ends on the next tick.
    const queued = live.find((s) => s.status === "pending" && isAgent(b, s));
    if (queued) {
      T.enterNode(id, node);
      if (!overBudget(b)) { T.sessionRunning(id, queued.id); return; }
      // Stopped before it launched: the attempt never was, and the steer it would have carried is reported
      // undelivered after the stop, as the walk reports it. A retry after the raise starts with no steer.
      T.withdrawSession(id, queued.id);
      T.stopForBudget(id, node, queued.hook_point);
      const steer = [...b.events].reverse().find((e) => e.type === "work_item_resumed")?.payload.steer;
      if (typeof steer === "string" && steer) T.steerUndelivered(id, steer);
      return;
    }
    // Sessions it was left running with no beats to play (a sample item's, or a node the visitor's door broke off):
    // they end, and the node with them.
    if (live.length) {
      for (const s of live) {
        // The forge's draft task opens the merge request (`forge.run`), recorded as it ends.
        if (taskRun(b.item.materialized_chain, s.hook_point) === "mr.open_draft") T.mrOpened(id, node);
        T.sessionExited(id, s.id, isAgent(b, s) ? agentUsage(s.hook_point, b.sessions.indexOf(s), sizeOf(b.content)) : null);
      }
      T.completeNode(id, node);
      return enter(id, nextNode(b, false));
    }
    const how = standing(b);
    if (how === "skipped") T.completeNode(id, node);
    enter(id, nextNode(b, how === "again"));
  };

  /** How many ticks each live escalation turn has been seen running, by item and session. */
  let turns = new Map<string, number>();
  /** Each live escalation turn on the board, its agent finishing on the second tick that sees it (`escalate.dispatch`
   *  returning): its session done with its usage and its thread's summary (`store.session_exited`), which the indexer
   *  then files as the item's document. The item stays as it stopped, for the visitor to reply, retry or decide. A
   *  turn already stopped (Stop agent, a retry, a decision) is not live, so nothing ends it again. */
  const answerTurns = (board: string[]) => {
    const seen = new Map<string, number>();
    for (const id of board) {
      const b = S.bundles[id];
      for (const s of b.sessions.filter((y) => y.hook_point === "escalation" && LIVE_SESSION_STATUSES.includes(y.status))) {
        const key = `${id}/${s.id}`;
        const n = (turns.get(key) ?? 0) + 1;
        if (n < TURN_TICKS) { seen.set(key, n); continue; }
        // Its reply is both its final answer, which the chat shows under the turn, and its summary, which is indexed.
        const said = reply(b, s);
        T.sessionExited(id, s.id, agentUsage(s.hook_point, b.sessions.indexOf(s), sizeOf(b.content)), threadSummary(id, s.thread ?? 1), { answer: said });
        T.indexSummary(id, s.id, said);
      }
    }
    turns = seen;
  };

  const tick = () => {
    timer = null;
    try {
      const board = S.ngBoard.filter((id) => S.bundles[id]);
      const now = Date.parse(T.now());
      for (const id of board) {
        const it = S.bundles[id].item;
        if (!it.retry_at || Date.parse(it.retry_at) > now) continue;
        if (it.status === "waiting") T.reenter(id);
        else if (it.status === "rate_limited") T.rateLimitRetry(id);
      }
      answerTurns(board);
      // A gate's reviewer runs while its item waits for a person (`gate_review`).
      for (const id of board) {
        const it = S.bundles[id].item;
        if (it.status === "needs_human" && it.pending_gate && playing(id)) advance(id);
      }
      const active = board.filter((id) => S.bundles[id].item.status === "active");
      for (const id of active) step(id);
      const gated = board.some((id) => S.bundles[id].item.status === "needs_human" && S.bundles[id].item.pending_gate);
      if (!active.length && !gated) {
        const n = filed++;
        const { title, repo, content } = refile(n);
        const made = T.create({ title, description: content.description, repo, chain_template: "default", autostart: true });
        if (made.status === 201) {
          // Its own files and merge request (ngContent.ts), as a board row has.
          S.bundles[made.body.id].content = content;
          if (n === 0) red.add(made.body.id);
          step(made.body.id);
        }
      }
    } finally {
      arm();
    }
  };

  /** One timer at a time: a resume while one is pending (the demo's boot: armed here, then `whileShown` resumes a
   *  shown tab) starts no second chain. */
  const arm = () => {
    if (paused || stopped || timer) return;
    timer = setTimeout(tick, lo + random() * (hi - lo));
  };
  const disarm = () => {
    if (timer) clearTimeout(timer);
    timer = null;
  };

  arm();
  return {
    pause() { paused = true; disarm(); },
    resume() { paused = false; arm(); },
    stop() { stopped = true; disarm(); },
  };
}

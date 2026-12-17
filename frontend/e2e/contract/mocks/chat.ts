import { LIVE_SESSION_STATUSES, type SessionStatus } from "../../../src/types/vocab.generated";
import type { ChatBreach, ChatDivider, ChatRecord, ChatState, ChatTurn, ItemChat } from "../../../src/types";
import { NG_NOW } from "./clock";
import type { ItemBundle } from "./fixtures";

/**
 * The item's chat with its escalation agent, as the server builds it (`kraft.chat_view`, and `board.chat_state` for its
 * state), read off the bundle: its `escalation_message` events joined to their sessions, its message records
 * (`b.chat`, `store.chat`'s rows) and the events that change the conversation. The detail's `chat` and the board row's
 * `chat_state` are both read here, at the time of the read, so whatever moved the bundle (a door, a seed, the demo's
 * motion) shows.
 */

const live = (status: unknown) => LIVE_SESSION_STATUSES.includes(status as SessionStatus);
/** `kraft.vocab.work_item`: the statuses the `escalate` door admits. */
const ESCALATE_ADMITS = ["needs_human", "paused"];

/** `kraft.usage.usd`: dollars as the budget meter prints them. */
const meter = (n: number) => `$${n.toFixed(n >= 1 ? 2 : 3)}`;
/** `kraft.usage.cap_usd`: a cap as it was set, with more digits where it has more. */
const capUsd = (n: number) => ((String(n).split(".")[1]?.length ?? 0) > (n >= 1 ? 2 : 3) ? `$${n}` : meter(n));
/** `escalate._DAILY_WHERE`. */
const DAILY_WHERE = "raise budget.daily_usd on Settings › Policy, or wait for local midnight";
/** `executor.stops.budget_reason`'s tail. */
const TAIL = " Nothing new was started; a running agent was not interrupted.";

/** `chat_view.CLOSING_WHY` and `STUCK_WHY`, and `deps.STOPPED_EXIT_S` the door's wait. */
const CLOSING_WHY = "Closing the agent…";
const STUCK_WHY = "Couldn't stop the agent: restart Kraft";
const STOPPED_EXIT_S = 15;
/** `supervisor.IDLE_CLOSE_S`. */
const IDLE_CLOSE_S = 900;

/** `chat_view._ENDED`: how a failed chat says its last turn ended. */
const ENDED: Record<string, string> = { failed: "The agent's last turn failed.", config_error: "The agent's last turn couldn't start." };

/** The message records the item's chat holds (`chat_messages`), oldest first: none until a message is refused or waits. */
export const recordsOf = (b: ItemBundle): ChatRecord[] => (b.chat ??= []);

/** `escalate.turn_refusal`'s spend half: the item's effective cap (its own, else the policy's `work_item_usd`), then the
 *  daily cap, each reached; the reason as `stops.budget_reason` words it, ending where to change it. shortcut: no
 *  node, step or task `budget_usd` (no sample chain sets one), and no ACP agent (every turn is Claude Code's). */
export function turnRefusal(b: ItemBundle): { reason: string; breach: ChatBreach } | null {
  const id = b.item.id;
  const cap = b.item.budget_cap;
  if (cap?.cap_usd != null && (cap.spent_usd ?? 0) >= cap.cap_usd) {
    const where = `raise this item's own cap (\`kraft item raise-budget ${id} --usd N\`)`;
    return {
      reason: `budget cap reached: ${meter(cap.spent_usd ?? 0)} spent on this work item, cap ${capUsd(cap.cap_usd)}.${TAIL} To send it, ${where}.`,
      breach: { scope: "work_item", spent_usd: cap.spent_usd ?? 0, cap_usd: cap.cap_usd, raisable: true, where },
    };
  }
  const daily = cap?.daily;
  if (daily?.cap_usd != null && (daily.spent_usd ?? 0) >= daily.cap_usd) {
    return {
      reason: `budget cap reached: ${meter(daily.spent_usd ?? 0)} spent on today, across every work item, cap ${capUsd(daily.cap_usd)}.${TAIL} To send it, ${DAILY_WHERE}.`,
      breach: { scope: "daily", spent_usd: daily.spent_usd ?? 0, cap_usd: daily.cap_usd, raisable: false, where: DAILY_WHERE },
    };
  }
  return null;
}

/** `board.cap_asked`: whether the escalate door runs the pre-turn check on the item (a started item it admits). */
const capAsked = (it: any) => ESCALATE_ADMITS.includes(it.status) && it.current_node_id != null;

/** The item's escalation sessions, as created. */
const escalations = (b: ItemBundle) => b.sessions.filter((s) => s.hook_point === "escalation");
/** A walk of the item's own runs (a gate's reviewer, say), not an escalation turn: `deps.task_is_live`. */
const walkLive = (b: ItemBundle) => b.sessions.some((s) => s.hook_point !== "escalation" && live(s.status));

/** `store.asks.pending`: an ask still waiting for its person, and in time. Judged at the instant the page's clock
 *  stands at (`NG_NOW`): this runs in Node on the contract's routes, where the machine's clock is another one. */
export const askingNow = (b: ItemBundle): boolean => (b.asks ?? []).some((a) => a.state === "pending" && Date.parse(a.expires_at) > Date.parse(NG_NOW));

/** The facts `board.chat_state` and the escalate door read. */
function facts(b: ItemBundle) {
  const it = b.item;
  const records = recordsOf(b);
  const turnLive = escalations(b).some((s) => live(s.status));
  const waiting = records.find((r) => r.state === "waiting") ?? null;
  const refusal = capAsked(it) ? turnRefusal(b) : null;
  const walking = walkLive(b);
  // `open_doors`' escalate: the status admits it, started, no cap reached, nothing live, no message waiting.
  const doorOpen = !it.takeover && !it.archived_at && capAsked(it) && !refusal && !turnLive && !waiting && !walking;
  return { it, records, turnLive, waiting, refusal, walking, doorOpen };
}

/** `board.chat_state`: the first fact that holds, in the server's order. */
export function chatStateOf(b: ItemBundle): ChatState {
  const f = facts(b);
  if (f.it.takeover) return "taken_over";
  if (askingNow(b)) return "asking";
  if (f.turnLive) return "working";
  if (b.agent?.closing_at) return "closing";
  if (f.waiting) return "not_started";
  if (f.records.at(-1)?.state === "refused" && (f.doorOpen || f.refusal)) return "refused";
  if (!f.doorOpen) return "read_only";
  const last = escalations(b).at(-1)?.status;
  if (last && last in ENDED) return "failed";
  if (b.agent && !b.agent.closing_at) return "your_turn";
  return "closed";
}

/** Whether the escalate door takes a message now, by the same facts as the chat's state. */
export const escalateOpen = (b: ItemBundle) => facts(b).doorOpen;

/** `chat_view.read_only_why`. */
function readOnlyWhy(b: ItemBundle, cap: string | null, walking: boolean): string {
  const it = b.item;
  if (it.archived_at) return "The item is archived.";
  if (it.status === "completed" || it.status === "abandoned") return `The item is ${it.status === "completed" ? "done" : "cancelled"}.`;
  if (it.current_node_id == null) return "The item hasn't started.";
  if (cap != null) {
    if (it.stop?.kind === "budget") return "A spend cap stopped the item, and it still binds: raise it first.";
    return `A spend cap is reached: to talk to the agent, ${cap}.`;
  }
  if (it.status !== "needs_human" && it.status !== "paused") return "The item is running: talk to the agent when it stops or you pause it.";
  if (walking) return "Kraft is working on the item.";
  return "The item takes no message now.";
}

/** `chat_view.turns`: every escalation turn, oldest first, under the message it answered. A finished turn's answer is
 *  what its log's reader concludes (`b.answers`: the demo's motion writes one as each turn ends), else none. */
export function turnsOf(b: ItemBundle): ChatTurn[] {
  const sessions = new Map(escalations(b).map((s) => [s.id, s]));
  const asked = b.asks ?? [];
  const stopped = new Set(b.events.filter((e) => e.type === "worker_session_paused" && e.payload.stopped === "person").map((e) => e.payload.session_id));
  return b.events.filter((e) => e.type === "escalation_message").map((e) => {
    const p = e.payload as Record<string, any>;
    const s = sessions.get(p.session_id);
    const status = s?.status ?? null;
    return {
      session_id: p.session_id ?? null,
      thread: p.thread || 1,
      turn: p.turn || 1,
      auto: !!p.auto,
      message: p.message || "",
      at: e.created_at,
      node: s?.node_id ?? e.node_id ?? null,
      status,
      cost_usd: s?.cost_usd ?? null,
      answer: s && !live(status) ? (b.answers?.[s.id] ?? null) : null,
      // Claude Code's log is stream-json, which the chat reads as it is written.
      streams: s?.harness === "claude",
      stopped_by_you: stopped.has(p.session_id),
      // Only a turn the agent asked in has the key (`chat_view._asks_by_turn`).
      ...(asked.some((a) => a.session_id === p.session_id) ? { asks: asked.filter((a) => a.session_id === p.session_id).map(({ session_id: _s, ...a }) => a) } : {}),
    };
  });
}

/** `chat_view._CLOSES` and `_LEAVES`: what closes the conversation, and what makes it read as it stood. */
const CLOSES: Record<string, string> = { work_item_retried: "Closed: you retried the item" };
/** `chat_view._CLOSED` and `REOPENED_RULES`: the dividers an open agent's own closes and reopening draw. */
const CLOSED: Record<string, string> = {
  idle: `Closed: idle for ${Math.max(1, Math.round(IDLE_CLOSE_S / 60))} minutes`,
  restart: "Kraft restarted",
  watchdog: "Closed: the agent stopped responding",
  job: "Closed: a background job was left running",
  exit: "Closed: the agent exited",
};
const REOPENED_RULES = "Reopened under changed rules";
const LEAVES = new Set(["gate_approved", "work_item_resumed", "node_skipped", "scope_skipped", "work_item_completed", "work_item_cancelled", "work_item_abandoned"]);

/** `chat_view.dividers`: a retry after a turn closes the chat; the item leaving the escalate door after one makes it
 *  read-only from there, once until the next turn; a new thread starts. */
export function dividersOf(b: ItemBundle): ChatDivider[] {
  const out: ChatDivider[] = [];
  let turned = false;
  let thread: number | null = null;
  for (const e of b.events) {
    if (e.type === "escalation_message") {
      const now = Number(e.payload.thread || 1);
      if (thread !== null && now !== thread) out.push({ at: e.created_at, text: `Thread ${now}: a new conversation` });
      thread = now;
      turned = true;
    } else if (turned && e.type in CLOSES && !e.payload.escalated) {
      out.push({ at: e.created_at, text: CLOSES[e.type] });
      turned = false;
    } else if (e.type === "open_agent_closed") {
      const text = CLOSED[e.payload.reason as string];
      if (text) out.push({ at: e.created_at, text });
    } else if (e.type === "open_agent_reopened") {
      out.push({ at: e.created_at, text: REOPENED_RULES });
    } else if (turned && LEAVES.has(e.type)) {
      out.push({ at: e.created_at, text: "Read-only from here" });
      turned = false;
    }
  }
  return out;
}

/** The newest escalation thread, or none yet (`store.latest_escalation_thread`). */
export const latestThread = (b: ItemBundle): number | null => {
  const threads = escalations(b).map((s) => s.thread ?? 1);
  return threads.length ? Math.max(...threads) : null;
};

/** `escalate.chat_agent`: Claude Code, Kraft's default escalation agent; it keeps nothing open yet, and says why only
 *  where there is a reason beyond that. Only an ACP agent asks the person, so a bundle holding asks has one. */
const agentOf = (b: ItemBundle, inPlace: boolean | undefined): ItemChat["agent"] =>
  b.asks?.length
    ? { harness: "opencode-acp", label: "OpenCode (ACP)", acp: true, streams: false, remembers: true, stays_open: false, why_not_open: null }
    : { harness: "claude", label: "Claude Code", acp: false, streams: true, remembers: true, stays_open: false, why_not_open: inPlace ? "the item runs in place" : null };

/** `chat_view.payload`: the detail's `chat`. */
export function chatOf(b: ItemBundle): ItemChat {
  const it = b.item;
  const state = chatStateOf(b);
  const { records, waiting, refusal, walking } = facts(b);
  const turns = turnsOf(b);
  let why: string | null = state === "read_only" ? readOnlyWhy(b, refusal?.breach.where ?? null, walking) : null;
  let since: string | null = null;
  if (state === "working") {
    const s = escalations(b).filter((x) => live(x.status)).at(-1);
    since = s ? (s.started_at ?? s.created_at) : null;
  }
  if (state === "not_started" && waiting) {
    since = waiting.created_at;
    why = it.status === "queued" || it.status === "blocked" ? "waiting for the checkout" : "starting";
  }
  if (state === "taken_over") why = "A person has the item's session open.";
  if (state === "closing" && b.agent?.closing_at) why = Date.now() - Date.parse(b.agent.closing_at) > STOPPED_EXIT_S * 1000 ? STUCK_WHY : CLOSING_WHY;
  if (state === "failed" && turns.length && why == null) why = ENDED[turns.at(-1)!.status ?? ""] ?? ENDED.failed;
  const cap = it.budget_cap?.cap_usd != null ? { scope: "item" as const, cap_usd: it.budget_cap.cap_usd, spent_usd: it.budget_cap.spent_usd ?? 0 } : null;
  return {
    state,
    why,
    since,
    closes_at: b.agent && !b.agent.closing_at ? new Date(Date.parse(b.agent.last_turn_at ?? b.agent.created_at) + IDLE_CLOSE_S * 1000).toISOString() : null,
    closing_since: b.agent?.closing_at ?? null,
    closing_wait_s: b.agent?.closing_at ? STOPPED_EXIT_S : null,
    thread: latestThread(b) ?? 1,
    agent: agentOf(b, it.in_place),
    spend_warning: null,
    records: records.map((r) => ({ ...r })),
    turns,
    dividers: dividersOf(b),
    cap,
  };
}

import { usd } from "../../format";
import type { ChatRecord, ChatState, ItemChat, ChatTurn, LogLine } from "../../types";

/** What an agent's answer shows, read from its turn's log: its text and its actions, in order. */
export type Entry = { kind: "text"; text: string } | { kind: "actions"; lines: string[] };

type Block = { type?: string; name?: unknown; input?: unknown; text?: unknown };

/** The content blocks of a stream-json row, or null when its raw text is no JSON (another format, or a line the server cut). */
function blocks(l: LogLine): Block[] | null {
  try {
    const obj = JSON.parse(l.text);
    const content = obj?.message?.content;
    return Array.isArray(content) ? content.filter((b: unknown): b is Block => !!b && typeof b === "object") : null;
  } catch {
    return null;
  }
}

/** One action as a line: `Bash just test tests/search`, a skill call as `Skill <name>`. */
export function actionLine(l: LogLine): string {
  const use = blocks(l)?.find((b) => b.type === "tool_use");
  const input = (use?.input ?? {}) as Record<string, unknown>;
  if (use?.name === "Skill" && typeof input.skill === "string") return `Skill ${input.skill}`;
  const s = (l.summary ?? l.text).trim();
  // The server writes a tool as `Name(target)`.
  const m = /^([\w.:-]+)\((.*)\)$/s.exec(s);
  return m ? `${m[1]}${m[2] ? ` ${m[2]}` : ""}` : s;
}

/** The text an agent row says, whole when its raw line reads as JSON; null for a row that says nothing (thinking). */
function textOf(l: LogLine): string | null {
  const bs = blocks(l);
  if (bs) {
    const text = bs.filter((b) => b.type === "text" && typeof b.text === "string").map((b) => String(b.text)).join("\n").trim();
    return text || null;
  }
  const s = (l.summary ?? "").trim();
  return !s || /^thinking\b/.test(s) ? null : s;
}

/** A turn's log as its answer: the agent's text and runs of actions. Kraft's own lines, a sub-agent's lines, tool
 *  results and thinking are left out; only the agent's own words and what it did are the answer. */
export function entries(lines: LogLine[]): Entry[] {
  const out: Entry[] = [];
  for (const l of lines) {
    if (l.n < 0 || l.truncated || l.agent) continue;
    if (l.src === "tool") {
      if ((l.summary ?? "") === "tool result" || blocks(l)?.every((b) => b.type === "tool_result")) continue;
      const last = out.at(-1);
      if (last?.kind === "actions") last.lines.push(actionLine(l));
      else out.push({ kind: "actions", lines: [actionLine(l)] });
    } else if (l.src === "agent") {
      const text = textOf(l);
      if (!text) continue;
      const last = out.at(-1);
      if (last?.kind === "text") last.text = `${last.text}\n\n${text}`;
      else out.push({ kind: "text", text });
    }
  }
  return out;
}

/** A finished turn's answer: its actions from the log, then the final answer the server read whole. A log row's
 *  raw text is cut at 2000 characters, so a long message reads only by its first line there; with no final answer
 *  the log's own text stays. */
export function settled(parts: Entry[], answer: string | null): Entry[] {
  if (!answer) return parts;
  const actions = parts.flatMap((p) => (p.kind === "actions" ? p.lines : []));
  return [...(actions.length ? [{ kind: "actions" as const, lines: actions }] : []), { kind: "text", text: answer }];
}

/** A run of actions longer than this shows its last `SHOWN_OF_RUN` and a count of the rest, to open. */
export const COLLAPSE_AT = 4;
export const SHOWN_OF_RUN = 2;

/** The state as the header says it. */
export const STATE_WORD: Record<ChatState, string> = {
  taken_over: "taken over",
  read_only: "read-only",
  asking: "asking",
  working: "working",
  closing: "closing",
  not_started: "not started",
  refused: "refused",
  failed: "failed",
  your_turn: "your turn",
  closed: "closed",
};

/** Whether the chat takes a message at all: a takeover or a closed door has no composer. */
export const hasComposer = (state: ChatState) => state !== "taken_over" && state !== "read_only" && state !== "closing";
/** Whether Send works now: not while a turn runs, waits on an answer from the person, or a message waits to start
 *  (the draft is kept). */
export const sendsNow = (state: ChatState) => hasComposer(state) && state !== "working" && state !== "asking" && state !== "not_started";

/** What an idle open agent says of its own end: how long it has before it closes by itself. */
export function closesIn(closesAt: string | null | undefined, now: number): string | null {
  if (!closesAt) return null;
  const left = Date.parse(closesAt) - now;
  if (Number.isNaN(left)) return null;
  return left <= 0 ? "Closing soon" : `Closes in ${Math.max(1, Math.ceil(left / 60000))} min`;
}

export const CLOSING_WHY = "Closing the agent…";
export const STUCK_WHY = "Couldn't stop the agent: restart Kraft";

/** What a closing agent says: that it is closing, or once the close has outlasted the door's wait that only a
 * restart ends it. Worked out here from `closing_since` and `closing_wait_s`, as the page's clock keeps running
 * between fetches (`chat_view.closing_why` is the server's own reading at fetch time). */
export function closingLine(chat: { why?: string | null; closing_since?: string | null; closing_wait_s?: number | null }, now: number): string {
  const began = chat.closing_since ? Date.parse(chat.closing_since) : NaN;
  if (!Number.isNaN(began) && chat.closing_wait_s != null && now - began > chat.closing_wait_s * 1000) return STUCK_WHY;
  return chat.why ?? CLOSING_WHY;
}

/** A turn that has not ended. */
export const live = (t: ChatTurn) => t.status === "running" || t.status === "pending";

/** The cap that binds, in words: what it is, what is spent, and what is left or by how much it was passed. */
export function capLine(cap: NonNullable<ItemChat["cap"]>): string {
  const left = cap.cap_usd - cap.spent_usd;
  const whose = cap.scope === "node" ? "the node's" : "the item's";
  return `${usd(cap.spent_usd)} of ${whose} ${usd(cap.cap_usd)} cap · ${left >= 0 ? `${usd(left)} left` : `${usd(-left)} over`}`;
}

/** One place in the conversation: a divider line, a turn, or a message that did not start. */
export type Slot = { kind: "divider"; text: string } | { kind: "turn"; turn: ChatTurn } | { kind: "record"; record: ChatRecord };

/** The turns, the messages that did not start and the server's dividers in the order they happened. A divider comes
 *  before whatever shares its time. A thread's start gets a "thread N" line of our own, unless the server's dividers
 *  already say "Thread N: ..." (then that one stands, not a doubled line). */
export function timeline(chat: Pick<ItemChat, "turns" | "records" | "dividers">, records: ChatRecord[] = chat.records): Slot[] {
  const said = (chat.dividers ?? []).map((d) => d.text);
  const at = (s: string) => Date.parse(s);
  const items: { t: number; rank: number; slot: Slot }[] = [];
  (chat.dividers ?? []).forEach((d) => items.push({ t: at(d.at), rank: 0, slot: { kind: "divider", text: d.text } }));
  let thread: number | null = null;
  for (const turn of chat.turns) {
    if (turn.thread !== thread && !said.some((x) => new RegExp(`^thread ${turn.thread}\\b`, "i").test(x))) {
      items.push({ t: at(turn.at), rank: 0, slot: { kind: "divider", text: `thread ${turn.thread}` } });
    }
    thread = turn.thread;
    items.push({ t: at(turn.at), rank: 1, slot: { kind: "turn", turn } });
  }
  for (const record of records) items.push({ t: at(record.created_at), rank: 2, slot: { kind: "record", record } });
  // Array.sort is stable, so equal times keep the order pushed.
  return items.sort((x, y) => x.t - y.t || x.rank - y.rank).map((i) => i.slot);
}

/** The graph's floor beside the chat and the node pane, and the collapsed pane's rail. */
export const GRAPH_MIN = 360;
export const RAIL = 40;
/** What the chat column leaves the canvas at its widest: the graph's floor and the folded pane's rail beside it. */
export const CHAT_RESERVE = GRAPH_MIN + RAIL;

/** Where the chat column and the node pane sit over the item's canvas. Side by side while the graph keeps
 *  `GRAPH_MIN`; when they don't both fit, the node pane overlays the chat; under 1024 px (`overlay`) both overlay
 *  the graph, the node pane on top. `reserve` is what the graph keeps clear on its right, `cover` what an overlay
 *  covers there, `paneRight` how far from the right edge the node pane (or its rail) sits. */
export function columns(a: { canvas: number; overlay: boolean; chat: number | null; pane: number; paneOpen: boolean }) {
  const pane = a.paneOpen ? a.pane : RAIL;
  if (a.chat == null) return { reserve: a.overlay ? 0 : pane, cover: a.overlay && a.paneOpen ? a.pane : 0, paneRight: 0, paneOverChat: false };
  // The rail is narrow enough to stay beside the chat everywhere.
  const beside = !a.paneOpen || (!a.overlay && a.canvas - a.chat - a.pane >= GRAPH_MIN);
  if (a.overlay) return { reserve: 0, cover: Math.max(a.chat, a.paneOpen ? a.pane : 0) + (beside ? RAIL : 0), paneRight: beside ? a.chat : 0, paneOverChat: !beside };
  return { reserve: beside ? a.chat + pane : a.chat, cover: 0, paneRight: beside ? a.chat : 0, paneOverChat: !beside };
}

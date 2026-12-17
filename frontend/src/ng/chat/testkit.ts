import { vi } from "vitest";
import type { ChatAsk, ChatRecord, ChatTurn, ItemChat, LogLine } from "../../types";
import type { ChatActions } from "./Chat";

/** Test helpers for ng/chat: the server's `chat` payload, its turns and records, a log's rows, and the actions a
 *  host gives the chat. Not a test file itself. */
export const chat = (over: Partial<ItemChat> = {}): ItemChat => ({
  state: "closed",
  why: null,
  since: null,
  thread: 1,
  agent: { harness: "claude", label: "Claude Code", acp: false, streams: true, remembers: true, stays_open: false, why_not_open: "Kraft keeps no agent open yet." },
  spend_warning: null,
  records: [],
  turns: [],
  cap: null,
  ...over,
});

let n = 0;
export const turn = (over: Partial<ChatTurn> = {}): ChatTurn => ({
  session_id: `s${++n}`, thread: 1, turn: 1, auto: false, message: "Why did lint fail?", at: "2026-12-15T09:00:00Z",
  node: "verification", status: "done", cost_usd: null, answer: null, streams: false, ...over,
});

/** An ask the agent put to the person, pending for five minutes from `at` unless a test says otherwise. */
export const ask = (over: Partial<ChatAsk> = {}): ChatAsk => ({
  id: `a${++n}`, tools: ["Bash"], title: "Run a command", input: '{"command":"just test tests/search"}', sha: "sha-1", why: "Bash is not in verify's allowed tools",
  state: "pending", decided_by: null, reason: null, device: null, device_agent: null,
  created_at: "2026-12-15T09:00:00Z", expires_at: "2026-12-15T09:05:00Z", ...over,
});

export const record = (over: Partial<ChatRecord> = {}): ChatRecord => ({
  id: 7, thread: 1, text: "Look at the cache.", state: "refused", reason: "The item's $10.00 cap is spent.", new_thread: false, created_at: "2026-12-15T09:00:00Z", breach: null, ...over,
});

/** A log row as `?format=jsonl` serves it; `content`, when given, is its stream-json message content. */
export const row = (src: LogLine["src"], summary: string, content?: unknown[], over: Partial<LogLine> = {}): LogLine => ({
  n: ++n, t: null, src, summary, text: content ? JSON.stringify({ type: "assistant", message: { content } }) : summary, ...over,
});
export const said = (text: string) => row("agent", text.split("\n")[0], [{ type: "text", text }]);
export const ran = (name: string, input: Record<string, unknown>, summary: string) => row("tool", summary, [{ type: "tool_use", name, input }]);

/** The actions, each answering ok unless a test says otherwise. */
export const actions = (over: Partial<ChatActions> = {}): ChatActions & { [K in keyof ChatActions]-?: ReturnType<typeof vi.fn> } =>
  ({
    send: vi.fn(async () => ({ ok: true, body: {} })),
    stop: vi.fn(async () => ({ ok: true, body: {} })),
    dismiss: vi.fn(async () => ({ ok: true, body: {} })),
    raise: vi.fn(async () => ({ ok: true, body: {} })),
    answer: vi.fn(async () => ({ ok: true, body: {} })),
    reload: vi.fn(),
    ...over,
  }) as never;

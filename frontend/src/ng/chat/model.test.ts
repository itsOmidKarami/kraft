import { describe, expect, it } from "vitest";
import { actionLine, capLine, CHAT_RESERVE, columns, entries, GRAPH_MIN, RAIL, settled, timeline } from "./model";
import { chat, ran, record, row, said, turn } from "./testkit";

describe("a turn's log as its answer", () => {
  it.each([
    ["a command", ran("Bash", { command: "just test tests/search" }, "Bash(just test tests/search)"), "Bash just test tests/search"],
    ["a skill, which the server's summary leaves bare", ran("Skill", { skill: "systematic-debugging" }, "Skill()"), "Skill systematic-debugging"],
    ["a tool with no argument", ran("TodoWrite", {}, "TodoWrite()"), "TodoWrite"],
    ["a row in another format, by its summary", row("tool", "edit src/cache.py"), "edit src/cache.py"],
  ])("names %s as one line", (_n, l, want) => expect(actionLine(l)).toBe(want));

  it("keeps the agent's text whole and its actions in runs, leaving out what is not the answer", () => {
    const lines = [
      row("sys", "init claude-opus"),
      row("agent", "thinking", [{ type: "thinking", thinking: "hmm" }]),
      said("Looking at the test.\nIt waits for a sweep."),
      ran("Bash", { command: "ls" }, "Bash(ls)"),
      row("tool", "tool result", [{ type: "tool_result", content: "x" }]),
      ran("Read", { file_path: "a.py" }, "Read(a.py)"),
      row("agent", "↳ Explore: One package", [{ type: "text", text: "One package" }], { agent: "fa1" }),
      said("Done."),
      row("sys", "… 40 earlier lines", undefined, { n: -1, truncated: { lines: 40, bytes: 9 } }),
    ];
    expect(entries(lines)).toEqual([
      { kind: "text", text: "Looking at the test.\nIt waits for a sweep." },
      { kind: "actions", lines: ["Bash ls", "Read a.py"] },
      { kind: "text", text: "Done." },
    ]);
  });

  it("reads a text row the server cut short by its summary", () => {
    expect(entries([row("agent", "The first line only")])).toEqual([{ kind: "text", text: "The first line only" }]);
  });
});

describe("a finished turn's answer", () => {
  const read = [{ kind: "text" as const, text: "Looking." }, { kind: "actions" as const, lines: ["Bash ls"] }, { kind: "text" as const, text: "The first line only" }, { kind: "actions" as const, lines: ["Read a.py"] }];
  it.each([
    ["its actions, then the final answer read whole", "The first line only\nand the rest of it.", [{ kind: "actions", lines: ["Bash ls", "Read a.py"] }, { kind: "text", text: "The first line only\nand the rest of it." }]],
    ["the log as read, with no final answer", null, read],
  ])("is %s", (_n, answer, want) => expect(settled(read, answer)).toEqual(want));
});

describe("the conversation in time order", () => {
  const t1 = turn({ session_id: "t1", at: "2026-12-15T09:00:00Z" });
  const t2 = turn({ session_id: "t2", thread: 2, at: "2026-12-15T11:00:00Z" });
  const refused = record({ id: 3, created_at: "2026-12-15T10:00:00Z" });
  const shape = (c: Parameters<typeof timeline>[0]) => timeline(c).map((x) => (x.kind === "divider" ? x.text : x.kind === "turn" ? x.turn.session_id : `r${x.record.id}`));
  it.each([
    ["turns, records and the server's dividers by their times", chat({ turns: [t1, t2], records: [refused], dividers: [{ at: "2026-12-15T09:30:00Z", text: "Read-only from here" }, { at: "2026-12-15T11:00:00Z", text: "Thread 2: a new conversation" }] }), ["thread 1", "t1", "Read-only from here", "r3", "Thread 2: a new conversation", "t2"]],
    ["a thread's start of our own, where the server sends none", chat({ turns: [t1, t2] }), ["thread 1", "t1", "thread 2", "t2"]],
    ["no doubled line where the server says the thread started", chat({ turns: [t1, t2], dividers: [{ at: "2026-12-15T11:00:00Z", text: "Thread 2: a new conversation" }] }), ["thread 1", "t1", "Thread 2: a new conversation", "t2"]],
  ])("puts %s", (_n, c, want) => expect(shape(c)).toEqual(want));
});

describe("the binding cap", () => {
  it.each([
    ["what is left", { scope: "item" as const, cap_usd: 10, spent_usd: 4.1 }, "$4.10 of the item's $10.00 cap · $5.90 left"],
    ["the overshoot", { scope: "node" as const, cap_usd: 2, spent_usd: 2.5 }, "$2.50 of the node's $2.00 cap · $0.500 over"],
  ])("says %s", (_n, cap, want) => expect(capLine(cap)).toBe(want));
});

describe("the chat column and the node pane over the canvas", () => {
  const wide = { canvas: 1400, overlay: false, pane: 380, paneOpen: true };
  it.each([
    ["no chat: the pane alone", { ...wide, chat: null }, { reserve: 380, cover: 0, paneRight: 0, paneOverChat: false }],
    ["both fit: side by side, the graph keeps the rest", { ...wide, chat: 380 }, { reserve: 760, cover: 0, paneRight: 380, paneOverChat: false }],
    ["the graph would drop under its floor: the pane overlays the chat", { ...wide, canvas: 380 + 380 + GRAPH_MIN - 1, chat: 380 }, { reserve: 380, cover: 0, paneRight: 0, paneOverChat: true }],
    ["exactly the floor still fits", { ...wide, canvas: 380 + 380 + GRAPH_MIN, chat: 380 }, { reserve: 760, cover: 0, paneRight: 380, paneOverChat: false }],
    ["a collapsed pane's rail sits beside the chat", { ...wide, canvas: 800, paneOpen: false, chat: 380 }, { reserve: 380 + RAIL, cover: 0, paneRight: 380, paneOverChat: false }],
    ["the chat at its widest beside the rail: the graph keeps its floor", { ...wide, paneOpen: false, chat: 1400 - CHAT_RESERVE }, { reserve: 1400 - GRAPH_MIN, cover: 0, paneRight: 1400 - GRAPH_MIN - RAIL, paneOverChat: false }],
    ["under 1024 both overlay the graph, the pane on top", { canvas: 900, overlay: true, pane: 380, paneOpen: true, chat: 380 }, { reserve: 0, cover: 380, paneRight: 0, paneOverChat: true }],
  ])("%s", (_n, a, want) => expect(columns(a)).toEqual(want));
});

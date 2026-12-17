import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ItemChat } from "../../types";
import { stubFetch } from "../item/testkit";
import { Chat } from "./Chat";
import { actions, ask, chat, ran, record, said, turn } from "./testkit";

afterEach(() => { vi.unstubAllGlobals(); sessionStorage.clear(); });
const logUrl = (s: string) => `/work-items/w1/sessions/${s}/log`;
const show = (c: ItemChat, a = actions(), heldBy?: string) => ({ a, ...render(<Chat chat={c} act={a} logUrl={logUrl} heldBy={heldBy} />) });
const box = () => screen.queryByLabelText("Message to the agent") as HTMLTextAreaElement | null;
const conversation = () => screen.getByRole("log", { name: "Conversation" });

describe("before the first message", () => {
  it.each([
    ["which agent, that each message starts it again, and that it reads the whole item", chat(), ["Claude Code answers here.", "Each message starts the agent again.", "It reads the whole item"], ["Each message starts the agent again:"]],
    ["why an agent that could stay open does not", chat({ agent: { ...chat().agent, harness: "codex-acp", label: "Codex", acp: true, why_not_open: "the item runs in place" } }), ["Each message starts the agent again: the item runs in place."], []],
    ["an agent kept open", chat({ agent: { ...chat().agent, stays_open: true, why_not_open: null } }), ["It stays open between messages."], ["Each message starts"]],
    ["the spend warning, up front", chat({ spend_warning: "Pi reports no spend: the $10 item cap refuses every message." }), ["Pi reports no spend"], []],
  ])("says %s", (_n, c, has, hasNot) => {
    show(c);
    for (const t of has) expect(conversation()).toHaveTextContent(t);
    for (const t of hasNot) expect(conversation()).not.toHaveTextContent(t);
  });

  it("says, in the header, when the agent doesn't remember", () => {
    show(chat({ agent: { ...chat().agent, label: "Gemini", remembers: false } }));
    expect(screen.getByText("Doesn't remember earlier messages: each must stand alone.")).toBeInTheDocument();
  });
});

describe("the chat's states", () => {
  it.each([
    ["taken_over", chat({ state: "taken_over" }), "Omid holds its session.", false, false],
    ["read_only", chat({ state: "read_only", why: "the item was retried" }), "Read-only: the item was retried", false, false],
    ["asking", chat({ state: "asking", turns: [turn({ status: "running", asks: [ask({ expires_at: new Date(Date.now() + 200_000).toISOString() })] })] }), "The agent asks to use Bash", true, false],
    ["working", chat({ state: "working", since: new Date().toISOString(), turns: [turn({ status: "running" })] }), "working", true, false],
    ["not_started", chat({ state: "not_started", why: "waiting for a free slot", records: [record({ state: "waiting", reason: null })] }), "waiting for a free slot", true, false],
    ["refused", chat({ state: "refused", records: [record()] }), "The item's $10.00 cap is spent.", true, true],
    ["failed", chat({ state: "failed", why: "a job was left running", turns: [turn({ status: "failed" })] }), "Failed: a job was left running", true, true],
    ["closed", chat({ turns: [turn()] }), "Why did lint fail?", true, true],
    ["closing", chat({ state: "closing", why: "Closing the agent…", turns: [turn()] }), "Closing the agent…", false, false],
    ["your_turn", chat({ state: "your_turn", closes_at: new Date(Date.now() + 12 * 60_000 - 1000).toISOString(), turns: [turn()] }), "Closes in 12 min", true, true],
  ] as const)("%s: shows its line, and the composer only where a message can go, Send only when it can go now", async (_s, c, line, composer, sends) => {
    show(c, actions(), "Omid holds its session.");
    expect(screen.getByRole("region", { name: "Agent chat" })).toHaveTextContent(line);
    expect(!!box()).toBe(composer);
    if (!composer) return;
    await userEvent.type(box()!, "Next step?");
    expect(screen.getByRole("button", { name: "Send" })).toHaveProperty("disabled", !sends);
    expect(screen.getByRole("button", { name: "Send in a new thread" })).toHaveProperty("disabled", !sends);
  });

  it("a close that outlasts the door's wait reads as stuck with no new fetch", () => {
    vi.useFakeTimers();
    try {
      const closing_since = new Date(Date.now() - 14_000).toISOString();
      show(chat({ state: "closing", why: "Closing the agent…", closing_since, closing_wait_s: 15, turns: [turn()] }));
      expect(screen.getByRole("region", { name: "Agent chat" })).toHaveTextContent("Closing the agent…");
      act(() => { vi.advanceTimersByTime(2000); });
      expect(screen.getByRole("region", { name: "Agent chat" })).toHaveTextContent("Couldn't stop the agent: restart Kraft");
    } finally {
      vi.useRealTimers();
    }
  });

  it.each([
    ["the laptop's column shows the key that sends", false, true],
    ["the phone's screen has no key to teach and shows none", true, false],
  ])("%s", (_n, pinned, hint) => {
    render(<Chat chat={chat()} act={actions()} logUrl={logUrl} pinned={pinned} />);
    expect(!!screen.queryByText(/↵ sends/)).toBe(hint);
  });

  it("keeps the draft while a turn runs, and sends it once the turn ends", async () => {
    const a = actions();
    const { rerender } = show(chat({ state: "working", turns: [turn({ status: "running" })] }), a);
    await userEvent.type(box()!, "Then check the cache.");
    await userEvent.keyboard("{Meta>}{Enter}{/Meta}");
    expect(a.send).not.toHaveBeenCalled();
    rerender(<Chat chat={chat({ turns: [turn()] })} act={a} logUrl={logUrl} />);
    expect(box()).toHaveValue("Then check the cache.");
    await userEvent.click(screen.getByRole("button", { name: "Send in a new thread" }));
    expect(a.send).toHaveBeenCalledWith("Then check the cache.", true);
    await waitFor(() => expect(box()).toHaveValue(""));
  });

  it("sends on ⌘↵, a plain ↵ keeping its newline", async () => {
    const a = actions();
    show(chat(), a);
    await userEvent.type(box()!, "Look at{Enter}the lint step");
    expect(a.send).not.toHaveBeenCalled();
    await userEvent.keyboard("{Meta>}{Enter}{/Meta}");
    expect(a.send).toHaveBeenCalledWith("Look at\nthe lint step", false);
  });

  it.each([
    ["a running turn", [turn({ status: "running" })]],
    ["a turn whose row has not shown yet", []],
  ])("stops %s from under it", async (_n, turns) => {
    const a = actions();
    show(chat({ state: "working", since: new Date(Date.now() - 41_000).toISOString(), turns }), a);
    const working = conversation().querySelector(".chat-working")!;
    expect(working).toHaveTextContent(/working · 4\ds/);
    // Read out as "working" alone: the clock is hidden, and the log is the one live region, none nested in it.
    expect(working.querySelector("[aria-hidden=true]")).toHaveTextContent(/· 4\ds/);
    expect(conversation().querySelectorAll("[role=status], [aria-live]")).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(a.stop).toHaveBeenCalled();
  });

  it.each([
    ["no turn row yet", []],
    ["a turn row that does not read as live yet", [turn({ status: "done" })]],
  ])("offers Stop while the state says a turn runs, with %s", async (_n, turns) => {
    const a = actions();
    show(chat({ state: "working", turns }), a);
    // Under the turn it ends, when there is one.
    const where = turns.length ? screen.getByRole("article", { name: "Turn 1" }) : conversation();
    await userEvent.click(within(where).getByRole("button", { name: "Stop" }));
    expect(a.stop).toHaveBeenCalled();
  });

  it("withdraws a message that has not started: its text comes back ahead of what was typed since", async () => {
    const a = actions({ stop: vi.fn(async () => ({ ok: true as const, body: { withdrawn: { id: 7, text: "Look at the cache." } } })) });
    show(chat({ state: "not_started", why: "waiting for the checkout", records: [record({ state: "waiting", reason: null })] }), a);
    const waiting = screen.getByRole("article", { name: "Your message, not started" });
    await userEvent.type(box()!, "And the docs.");
    await userEvent.click(within(waiting).getByRole("button", { name: "Stop" }));
    await waitFor(() => expect(box()).toHaveValue("Look at the cache.\n\nAnd the docs."));
  });

  it.each([
    ["no earlier record", []],
    ["an earlier record with the same words", [record({ id: 3, created_at: "2026-12-15T08:00:00Z" })]],
  ])("lets go of a refused draft once its record shows, and keeps it until then, with %s", async (_n, earlier) => {
    const a = actions({ send: vi.fn(async () => ({ ok: false as const, error: "The item's $10.00 cap is spent." })) });
    const { rerender } = show(chat({ records: earlier }), a);
    await userEvent.type(box()!, "Look at the cache.");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("cap is spent");
    rerender(<Chat chat={chat({ state: "refused", records: earlier })} act={a} logUrl={logUrl} />);
    expect(box()).toHaveValue("Look at the cache.");
    rerender(<Chat chat={chat({ state: "refused", records: [...earlier, record()] })} act={a} logUrl={logUrl} />);
    await waitFor(() => expect(box()).toHaveValue(""));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it.each([
    ["is back when the chat opens again on the same item", "w1", "Then check the cache."],
    ["is not shown on another item", "w2", ""],
  ])("a draft left when the chat closed %s", async (_n, again, want) => {
    const a = actions();
    const first = render(<Chat chat={chat()} act={a} logUrl={logUrl} itemId="w1" />);
    fireEvent.change(box()!, { target: { value: "Then check the cache." } });
    first.unmount();
    render(<Chat chat={chat()} act={a} logUrl={logUrl} itemId={again} />);
    expect(box()).toHaveValue(want);
  });

  it("forgets a draft once it is sent, even when the chat closed while the send was on its way", async () => {
    let answer: (v: { ok: true; body: unknown }) => void = () => {};
    const a = actions({ send: vi.fn(() => new Promise<{ ok: true; body: unknown }>((r) => (answer = r))) });
    const first = render(<Chat chat={chat()} act={a} logUrl={logUrl} itemId="w1" />);
    fireEvent.change(box()!, { target: { value: "Look at the cache." } });
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    first.unmount();
    await act(async () => answer({ ok: true, body: {} }));
    render(<Chat chat={chat()} act={a} logUrl={logUrl} itemId="w1" />);
    expect(box()).toHaveValue("");
  });

  it("keeps what was typed while a send was on its way", async () => {
    let answer: (v: { ok: true; body: unknown }) => void = () => {};
    const a = actions({ send: vi.fn(() => new Promise<{ ok: true; body: unknown }>((r) => (answer = r))) });
    show(chat(), a);
    await userEvent.type(box()!, "Look at the cache.");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    await userEvent.type(box()!, " And the docs.");
    await act(async () => answer({ ok: true, body: {} }));
    expect(box()).toHaveValue("Look at the cache. And the docs.");
  });
});

describe("a message that did not start", () => {
  it.each([
    ["Send again sends its text again, in its own thread choice", "Send again", (a: ReturnType<typeof actions>) => expect(a.send).toHaveBeenCalledWith("Look at the cache.", true), ""],
    ["Edit drops it and puts its text in the composer", "Edit", (a: ReturnType<typeof actions>) => expect(a.dismiss).toHaveBeenCalledWith(7), "Look at the cache."],
    ["Dismiss drops it", "Dismiss", (a: ReturnType<typeof actions>) => expect(a.dismiss).toHaveBeenCalledWith(7), ""],
  ])("%s", async (_n, button, called, draft) => {
    const a = actions();
    show(chat({ state: "refused", records: [record({ state: "returned", reason: "Not sent: you retried the item", new_thread: true })] }), a);
    const r = screen.getByRole("article", { name: "Your message, not sent" });
    expect(r).toHaveTextContent("Not sent: you retried the item");
    await userEvent.click(within(r).getByRole("button", { name: button }));
    called(a);
    await waitFor(() => expect(a.reload).toHaveBeenCalled());
    expect(box()).toHaveValue(draft);
  });

  it.each([
    ["refused", true],
    ["closed", true],
    ["working", false],
    ["not_started", false],
    ["read_only", false],
    ["taken_over", false],
  ] as const)("in a %s chat: Send again and Edit only where a message can go now, Dismiss always", (state, sends) => {
    show(chat({ state, turns: state === "working" ? [turn({ status: "running" })] : [], records: [record({ state: "returned", created_at: "2026-12-15T08:00:00Z" })] }));
    const r = screen.getByRole("article", { name: "Your message, not sent" });
    expect(within(r).queryByRole("button", { name: "Send again" }) !== null).toBe(sends);
    expect(within(r).queryByRole("button", { name: "Edit" }) !== null).toBe(sends);
    expect(within(r).getByRole("button", { name: "Dismiss" })).toBeInTheDocument();
  });

  it("raises the cap a refusal names, where it has a raise door", async () => {
    const a = actions();
    show(chat({ state: "refused", cap: { scope: "item", cap_usd: 10, spent_usd: 10.2 }, records: [record({ breach: { scope: "work_item", raisable: true, where: null } })] }), a);
    const r = screen.getByRole("article", { name: "Your message, refused" });
    await userEvent.click(within(r).getByRole("button", { name: "Raise cap" }));
    const amount = within(r).getByLabelText("New cap in USD");
    await userEvent.clear(amount);
    await userEvent.type(amount, "25");
    await userEvent.click(within(r).getByRole("button", { name: "Raise" }));
    expect(a.raise).toHaveBeenCalledWith(7, 25);
  });

  it.each([
    ["is not offered the cap it was refused at: the field starts empty", "", false],
    ["is refused an amount at what is spent", "10", false],
    ["is refused an amount below what is spent", "9", false],
    ["takes an amount above what is spent", "10.5", true],
  ])("a raise %s", async (_n, typed, enabled) => {
    show(chat({ state: "refused", cap: { scope: "item", cap_usd: 10, spent_usd: 10 }, records: [record({ breach: { scope: "work_item", raisable: true, where: null, spent_usd: 10, cap_usd: 10 } })] }));
    const r = screen.getByRole("article", { name: "Your message, refused" });
    await userEvent.click(within(r).getByRole("button", { name: "Raise cap" }));
    const amount = within(r).getByLabelText("New cap in USD");
    expect(amount).toHaveValue(null);
    if (typed) await userEvent.type(amount, typed);
    expect(within(r).getByRole("button", { name: "Raise" })).toHaveProperty("disabled", !enabled);
  });

  it("offers only Remove the cap where earlier launches reported no cost, and sends no amount", async () => {
    const a = actions();
    show(chat({ state: "refused", records: [record({ breach: { scope: "usd", raisable: true, where: null, unknown_launches: 2 } })] }), a);
    const r = screen.getByRole("article", { name: "Your message, refused" });
    expect(r).toHaveTextContent("2 earlier launches reported no cost, so only removing the cap lets the message through.");
    expect(within(r).queryByRole("button", { name: "Raise cap" })).toBeNull();
    expect(within(r).queryByLabelText("New cap in USD")).toBeNull();
    await userEvent.click(within(r).getByRole("button", { name: "Remove the cap" }));
    expect(a.raise).toHaveBeenCalledWith(7, null);
  });

  it.each([
    ["a daily cap", "daily", "Change budget.daily_usd in Settings › Policy, or wait for local midnight."],
    ["an agent whose cost is not countable under a dollar cap", "uncountable", "Remove the dollar cap in Settings › Policy to talk to this agent."],
    ["today's cost, unknown under a daily cap", "unknown_today", "Wait for local midnight, or lift budget.daily_usd."],
  ] as const)("says where to change %s, which has no raise door, and offers no Raise cap", (_n, scope, where) => {
    show(chat({ state: "refused", records: [record({ breach: { scope, raisable: false, where } })] }));
    const r = screen.getByRole("article", { name: "Your message, refused" });
    expect(r).toHaveTextContent(where);
    expect(within(r).queryByRole("button", { name: "Raise cap" })).toBeNull();
  });
});

describe("the conversation", () => {
  it("marks Kraft's automatic turns as Kraft's, and the person's as theirs", () => {
    show(chat({ turns: [turn({ auto: true, message: "Stopped at verify. Find out why." }), turn({ turn: 2, message: "Make it a setting." })] }));
    expect(screen.getByRole("article", { name: "Turn 1" })).toHaveTextContent("Kraft · automatic");
    expect(screen.getByRole("article", { name: "Turn 2" })).toHaveTextContent(/^You/);
    expect(screen.getByRole("article", { name: "Turn 2" })).not.toHaveTextContent("Kraft · automatic");
  });

  it("shows the agent's text as plain text, never as markup", () => {
    const { container } = show(chat({ turns: [turn({ answer: "<b>bold</b> and **not bold** <img src=x>" })] }));
    expect(screen.getByText("<b>bold</b> and **not bold** <img src=x>")).toBeInTheDocument();
    expect(container.querySelector("b, img, strong")).toBeNull();
  });

  it("puts a divider between threads, the cost under each turn and the binding cap once", () => {
    show(chat({ thread: 2, cap: { scope: "node", cap_usd: 2, spent_usd: 1.5 }, turns: [turn({ cost_usd: 0.41 }), turn({ thread: 2, status: "capped_out", cost_usd: 1.09 })] }));
    expect(screen.getAllByRole("separator").map((s) => s.textContent)).toEqual(["thread 1", "thread 2"]);
    expect(screen.getAllByRole("article", { name: "Turn 1" })[0]).toHaveTextContent("$0.410");
    expect(screen.getAllByRole("article", { name: "Turn 1" })[1]).toHaveTextContent("capped out · $1.09");
    expect(screen.getByText("$1.50 of the node's $2.00 cap · $0.500 left")).toBeInTheDocument();
  });

  it.each([
    ["stopped by the person: Stop's own words, not the status", turn({ status: "failed", stopped_by_you: true }), "Stopped by you", "failed"],
    ["failed on its own: the status word", turn({ status: "failed" }), "failed", "Stopped by you"],
    ["refused before it launched, with no session row: didn't start", turn({ status: null }), "didn't start", "null"],
  ])("labels a turn %s", (_n, t, shown, absent) => {
    show(chat({ turns: [t] }));
    const el = screen.getByRole("article", { name: "Turn 1" });
    expect(el).toHaveTextContent(shown);
    expect(el).not.toHaveTextContent(absent);
  });

  it("draws the server's dividers where they happened, with no second line for a thread it names", () => {
    show(chat({ thread: 2, turns: [turn({ at: "2026-12-15T09:00:00Z" }), turn({ thread: 2, at: "2026-12-15T11:00:00Z" })], records: [record({ state: "returned", created_at: "2026-12-15T10:00:00Z" })],
      dividers: [{ at: "2026-12-15T09:30:00Z", text: "Closed: you retried the item" }, { at: "2026-12-15T11:00:00Z", text: "Thread 2: a new conversation" }] }));
    expect(screen.getAllByRole("separator").map((s) => s.textContent)).toEqual(["thread 1", "Closed: you retried the item", "Thread 2: a new conversation"]);
    const order = [...conversation().querySelectorAll("[role=separator], article")].map((e) => e.getAttribute("aria-label") ?? e.textContent);
    expect(order).toEqual(["thread 1", "Turn 1", "Closed: you retried the item", "Your message, not sent", "Thread 2: a new conversation", "Turn 1"]);
  });

  it("streams a turn's text and one-line actions from its log, a long run of actions collapsed", async () => {
    const cmds = ["a", "b", "c", "d", "e"].map((x) => ran("Bash", { command: `ls ${x}` }, `Bash(ls ${x})`));
    const calls = stubFetch({ "GET /work-items/w1/sessions/s9/log": [200, { lines: [ran("Skill", { skill: "systematic-debugging" }, "Skill()"), said("Found it."), ...cmds], subagents: [] }] });
    show(chat({ state: "working", turns: [turn({ session_id: "s9", streams: true, status: "running" })] }));
    expect(await screen.findByText("▸ Skill systematic-debugging")).toBeInTheDocument();
    expect(screen.getByText("Found it.")).toBeInTheDocument();
    expect(screen.getAllByText(/^▸ Bash/).map((l) => l.textContent)).toEqual(["▸ Bash ls d", "▸ Bash ls e"]);
    await userEvent.click(screen.getByRole("button", { name: "▸ 3 more actions" }));
    expect(screen.getAllByText(/^▸ Bash/)).toHaveLength(5);
    expect(calls.find((c) => c.path === "/work-items/w1/sessions/s9/log")?.query.get("format")).toBe("jsonl");
  });

  it("shows a finished streamed turn's actions, then its final answer whole", async () => {
    stubFetch({ "GET /work-items/w1/sessions/s8/log": [200, { lines: [said("The sweep runs every 60 s"), ran("Bash", { command: "ls" }, "Bash(ls)")], subagents: [] }] });
    show(chat({ turns: [turn({ session_id: "s8", streams: true, answer: "The sweep runs every 60 s,\npast the test's 30 s timeout." })] }));
    expect(await screen.findByText("▸ Bash ls")).toBeInTheDocument();
    expect(screen.getByText(/past the test's 30 s timeout\./)).toBeInTheDocument();
    expect(screen.queryByText("The sweep runs every 60 s")).toBeNull();
  });

  it("reads the log of only the newest finished turn; an older one shows its answer, and its log once opened", async () => {
    const logs = ["s21", "s22", "s23"].map((id) => `/work-items/w1/sessions/${id}/log`);
    const calls = stubFetch(Object.fromEntries(logs.map((l) => [`GET ${l}`, [200, { lines: [ran("Bash", { command: "ls" }, "Bash(ls)")], subagents: [] }]])));
    const three = ["s21", "s22", "s23"].map((id, i) => turn({ session_id: id, turn: i + 1, streams: true, answer: `Answer ${i + 1}.` }));
    const { rerender, a } = show(chat({ turns: three }));
    const reads = () => calls.filter((c) => logs.includes(c.path)).map((c) => c.path);
    await within(screen.getByRole("article", { name: "Turn 3" })).findByText("▸ Bash ls");
    expect(reads()).toEqual([logs[2]]);
    const first = screen.getByRole("article", { name: "Turn 1" });
    expect(first).toHaveTextContent("Answer 1.");
    await userEvent.click(within(first).getByRole("button", { name: "▸ Show what it did" }));
    expect(await within(first).findByText("▸ Bash ls")).toBeInTheDocument();
    expect(reads()).toEqual([logs[2], logs[0]]);
    // A newer turn that ends leaves the one read as the newest with its actions shown.
    rerender(<Chat chat={chat({ turns: [...three, turn({ session_id: "s24", turn: 4 })] })} act={a} logUrl={logUrl} />);
    expect(within(screen.getByRole("article", { name: "Turn 3" })).getByText("▸ Bash ls")).toBeInTheDocument();
  });

  const done = turn({ session_id: "s32", streams: true, answer: "Done." });
  it.each([
    ["an older turn stopped before its final answer reads its log too: its words are only there",
      [turn({ session_id: "s31", streams: true, status: "failed", stopped_by_you: true, answer: null }), { ...done, turn: 2 }], ["s31", "s32"]],
    ["a later turn refused before it launched has no log, and leaves the read to the turn before it",
      [done, turn({ session_id: null, turn: 2, streams: true, status: null, answer: null })], ["s32"]],
    ["a later turn with a status but no session is no newest turn either: it has no log to read",
      [done, turn({ session_id: null, turn: 2, streams: true, status: "failed", answer: null })], ["s32"]],
  ])("of finished streamed turns, %s", async (_n, turns, want) => {
    const calls = stubFetch({ "GET /work-items/w1/sessions/s31/log": [200, { lines: [said("It was the cache.")], subagents: [] }] });
    show(chat({ turns }));
    await waitFor(() => expect(calls.filter((c) => c.path.includes("/sessions/")).map((c) => c.path.split("/")[4]).sort()).toEqual(want));
    if (want.includes("s31")) expect(await screen.findByText("It was the cache.")).toBeInTheDocument();
  });

  it("shows working, then the final answer, for an agent that does not stream", () => {
    const { rerender, a } = show(chat({ state: "working", turns: [turn({ status: "running", answer: null })] }));
    expect(conversation()).toHaveTextContent("working");
    rerender(<Chat chat={chat({ turns: [turn({ answer: "The sweep runs every 60 s." })] })} act={a} logUrl={logUrl} />);
    expect(screen.getByText("The sweep runs every 60 s.")).toBeInTheDocument();
    expect(screen.queryByText(/working/)).toBeNull();
  });

  it("follows new output only at the bottom; scrolled up, it offers a pill that goes there", async () => {
    const a = actions();
    const { rerender } = show(chat({ turns: [turn()] }), a);
    const el = conversation();
    Object.defineProperty(el, "scrollHeight", { configurable: true, value: 1000 });
    Object.defineProperty(el, "clientHeight", { configurable: true, value: 300 });
    el.scrollTop = 700;
    fireEvent.scroll(el);
    rerender(<Chat chat={chat({ turns: [turn(), turn({ turn: 2 })] })} act={a} logUrl={logUrl} />);
    expect(screen.queryByRole("button", { name: "New output ↓" })).toBeNull();
    expect(el.scrollTop).toBe(1000);
    el.scrollTop = 100;
    fireEvent.scroll(el);
    rerender(<Chat chat={chat({ turns: [turn(), turn({ turn: 2 }), turn({ turn: 3 })] })} act={a} logUrl={logUrl} />);
    expect(el.scrollTop).toBe(100);
    // In the log's own box (sticky at its bottom), never over the composer.
    await userEvent.click(within(el).getByRole("button", { name: "New output ↓" }));
    expect(el.scrollTop).toBe(1000);
    expect(screen.queryByRole("button", { name: "New output ↓" })).toBeNull();
    act(() => undefined);
  });
});

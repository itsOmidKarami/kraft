import { describe, expect, it } from "vitest";
import { buildScenario, type Scenario } from "../e2e/contract/mocks/fixtures";
import { chatOf } from "../e2e/contract/mocks/chat";
import { listRow, transitions } from "../e2e/contract/mocks/transitions";

/** The mock's chat (chat.ts): what `GET /work-items/{id}`'s `chat` and a board row's `chat_state` say, built from the
 *  bundle as `kraft.chat_view` builds them, and what the chat's doors (transitions.ts) do to it. */

const AT = "2026-12-15T10:00:00.000Z";
const fresh = () => {
  const S = buildScenario("default");
  return { S, T: transitions(S, { now: () => AT }) };
};
/** An item-page scenario's id, or a board row's by its bead. */
const idOf = (S: Scenario, at: string) => (at.startsWith("kraft-") ? S.ngBoard.find((id) => S.bundles[id].item.bead_id === at)! : S.ng[at]);

describe("the chat's state, in the server's order", () => {
  it.each([
    ["a running item: read-only, and why", "running", "read_only", "The item is running: talk to the agent when it stops or you pause it."],
    ["a finished item", "done", "read_only", "The item is done."],
    ["an item that never started", "kraft-f5d3", "read_only", "The item hasn't started."],
    ["a spend cap that stopped it and still binds", "kraft-58e2", "read_only", "A spend cap stopped the item, and it still binds: raise it first."],
    ["a person's takeover", "kraft-9e14", "taken_over", "A person has the item's session open."],
    ["a turn running", "escalated", "working", null],
    ["a stop the door takes, its last turn done", "failed", "closed", null],
  ])("%s", (_name, at, state, why) => {
    const { S } = fresh();
    const b = S.bundles[idOf(S, at)];
    expect(chatOf(b)).toMatchObject({ state, why });
    expect(listRow(b).chat_state).toBe(state);
  });
});

describe("the chat's doors", () => {
  it("a message starts its turn at once: the answer names the message, no record stays, and the chat reads working", () => {
    const { S, T } = fresh();
    const id = S.ng.failed;
    const b = S.bundles[id];
    const r = T.escalate(id, "  why does the forge refuse the token?  ");
    expect(r).toMatchObject({ status: 200, body: { id, status: "escalating", message_id: expect.any(Number) } });
    const sid = b.sessions.at(-1).id;
    expect(chatOf(b)).toMatchObject({ state: "working", since: AT, records: [] });
    expect(chatOf(b).turns.at(-1)).toEqual({
      session_id: sid, thread: 1, turn: 2, auto: false, message: "why does the forge refuse the token?", at: AT,
      node: "draft_merge_request", status: "running", cost_usd: null, answer: null, streams: true, stopped_by_you: false,
    });
  });

  it("a spend cap still reached refuses the message and keeps it; a raise from it lets the next one through, retrying nothing", () => {
    const { S, T } = fresh();
    const id = idOf(S, "kraft-58e2");
    const b = S.bundles[id];
    expect(T.escalate(id, "help").status).toBe(409);
    const [record] = chatOf(b).records;
    expect(record).toMatchObject({ text: "help", state: "refused", new_thread: false, breach: { scope: "work_item", spent_usd: 5, cap_usd: 5, raisable: true } });
    expect(record.reason).toMatch(/^budget cap reached: .* To send it, raise this item's own cap/);
    expect(chatOf(b).state).toBe("refused");
    expect(T.raiseBudget(id, 5, record.id)).toMatchObject({ status: 422 });
    const events = b.events.length;
    expect(T.raiseBudget(id, 8, record.id)).toEqual({ status: 200, body: { id, budget_usd: 8, message_id: record.id } });
    expect([b.item.status, b.events.slice(events).map((e) => e.type)]).toEqual(["needs_human", ["budget_raised"]]);
    // The refused message stays until the next one replaces it.
    expect(chatOf(b).state).toBe("refused");
    expect(T.escalate(id, "help").status).toBe(200);
    expect(chatOf(b)).toMatchObject({ state: "working", records: [] });
  });

  const DAILY = { scope: "daily" as const, spent_usd: 50, cap_usd: 50, raisable: false, where: "raise budget.daily_usd on Settings › Policy, or wait for local midnight" };
  it.each([
    ["a message that never was", null, 404, "no message 7 on work item ID"],
    ["a cap it has no raise door for", DAILY, 409, `message 7 was not refused by a cap this raises: ${DAILY.where}`],
  ])("a raise from a message refuses %s", (_name, breach, status, detail) => {
    const { S, T } = fresh();
    const id = idOf(S, "kraft-58e2");
    if (breach) S.bundles[id].chat = [{ id: 7, thread: 1, text: "help", state: "refused", reason: "budget cap reached", new_thread: false, created_at: AT, breach }];
    expect(T.raiseBudget(id, 80, 7)).toEqual({ status, body: { detail: detail.replace("ID", id) } });
  });

  it("dismiss removes a refused message, and only one that exists", () => {
    const { S, T } = fresh();
    const id = idOf(S, "kraft-58e2");
    const b = S.bundles[id];
    T.escalate(id, "help");
    const mid = chatOf(b).records[0].id;
    expect(T.dismissMessage(id, mid)).toEqual({ status: 200, body: { id, dismissed: mid } });
    expect(chatOf(b)).toMatchObject({ state: "read_only", records: [] });
    expect(T.dismissMessage(id, mid)).toEqual({ status: 404, body: { detail: `no message ${mid} on work item ${id}` } });
  });

  it("Stop ends a turn as the person's; with none running it withdraws the message waiting to start, which holds the door till then", () => {
    const { S, T } = fresh();
    const id = S.ng.failed;
    const b = S.bundles[id];
    T.escalate(id, "look");
    T.stopEscalation(id);
    expect(chatOf(b).turns.at(-1)).toMatchObject({ status: "paused", stopped_by_you: true });
    expect(chatOf(b).turns.at(0)).toMatchObject({ auto: true, stopped_by_you: false });
    b.chat = [{ id: 50, thread: 1, text: "and the token?", state: "waiting", reason: null, new_thread: false, created_at: AT, breach: null }];
    expect(chatOf(b)).toMatchObject({ state: "not_started", why: "starting", since: AT });
    expect(T.escalate(id, "again")).toEqual({ status: 409, body: { detail: "a message is already waiting to start: stop it to withdraw it, then send again" } });
    expect(T.dismissMessage(id, 50)).toEqual({ status: 409, body: { detail: "the message is waiting to start: stop it to withdraw it" } });
    expect(T.stopEscalation(id)).toEqual({ status: 200, body: { id, withdrawn: { id: 50, text: "and the token?" } } });
    expect(chatOf(b)).toMatchObject({ state: "closed", records: [] });
  });

  it("draws a thread's start, and a retry after a turn closes the chat", () => {
    const { S, T } = fresh();
    const id = S.ng.failed;
    const b = S.bundles[id];
    T.escalate(id, "look");
    T.stopEscalation(id);
    T.escalate(id, "start over", true);
    T.stopEscalation(id);
    T.retry(id);
    expect(chatOf(b).dividers).toEqual([{ at: AT, text: "Thread 2: a new conversation" }, { at: AT, text: "Closed: you retried the item" }]);
    expect(chatOf(b)).toMatchObject({ thread: 2, state: "read_only" });
  });
});

describe("an ask in the mock", () => {
  const asked = () => {
    const { S, T } = fresh();
    const id = S.ng.failed;
    const b = S.bundles[id];
    T.escalate(id, "run the tests KRAFT_ASK");
    const [ask] = b.asks!;
    return { S, T, id, b, ask };
  };

  it("a message holding KRAFT_ASK makes its turn ask: the chat asks, the turn carries the ask, the item needs you", () => {
    const { b, ask, id } = asked();
    expect(chatOf(b)).toMatchObject({ state: "asking" });
    expect(chatOf(b).turns.at(-1)!.asks).toEqual([expect.objectContaining({ id: ask.id, tools: ["Bash"], state: "pending", sha: ask.sha })]);
    expect(chatOf(b).turns.at(-1)!.asks![0]).not.toHaveProperty("session_id");
    expect(listRow(b)).toMatchObject({ chat_state: "asking", display_status: "needs_you" });
    expect(b.events.at(-1)).toMatchObject({ type: "agent_asking", payload: { ask_id: ask.id } });
    expect(id).toBe(b.item.id);
  });

  it("the first answer wins, bound to the arguments shown; a later one is a 409 naming the state", () => {
    const { T, id, b, ask } = asked();
    expect(T.answerAsk(id, ask.id, { allow: true, device: "dev-1", sha: "not-it" })).toMatchObject({ status: 409 });
    expect(chatOf(b).state).toBe("asking");
    expect(T.answerAsk(id, ask.id, { allow: true, device: "dev-1", sha: ask.sha })).toEqual({ status: 200, body: { id: ask.id, state: "allowed" } });
    expect(chatOf(b)).toMatchObject({ state: "working" });
    expect(chatOf(b).turns.at(-1)!.asks![0]).toMatchObject({ state: "allowed", decided_by: "person", device: "dev-1" });
    expect(T.answerAsk(id, ask.id, { allow: false, device: "dev-2", sha: ask.sha })).toEqual({ status: 409, body: { detail: "this ask is allowed" } });
    expect(T.answerAsk(id, "nope", { allow: true, device: "d", sha: "x" }).status).toBe(404);
  });

  it("Stop ends a pending ask with its turn, naming the Stop", () => {
    const { T, id, b } = asked();
    T.stopEscalation(id);
    expect(chatOf(b).state).not.toBe("asking");
    expect(chatOf(b).turns.at(-1)!.asks![0]).toMatchObject({ state: "expired", decided_by: "stop" });
  });

  it.each([
    ["a retry", (T: any, id: string) => T.retry(id)],
    ["a cancel", (T: any, id: string) => T.end(id, "cancel", "done with it")],
    ["the turn's own exit", (T: any, id: string, b: any) => T.sessionExited(id, b.sessions.at(-1).id)],
  ])("%s ends a pending ask with its turn, as the server's exit does: the chat stops asking and the item needs no one for it", (_n, end) => {
    const { T, id, b } = asked();
    end(T, id, b);
    expect(chatOf(b).state).not.toBe("asking");
    expect(chatOf(b).turns.at(-1)!.asks![0]).toMatchObject({ state: "expired", decided_by: "turn" });
    expect(listRow(b).display_status).not.toBe("needs_you");
  });
});

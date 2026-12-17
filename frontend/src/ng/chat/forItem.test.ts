import { afterEach, describe, expect, it, vi } from "vitest";
import { stubFetch } from "../item/testkit";
import { deviceId } from "./device";
import { itemChatActions } from "./forItem";
import { ask } from "./testkit";

afterEach(() => vi.unstubAllGlobals());

describe("the chat's calls on a work item", () => {
  const act = itemChatActions("w1", () => {});
  it.each([
    ["a message, in the thread", () => act.send("Look.", false), "POST /work-items/w1/escalate", { message: "Look.", new_thread: false }],
    ["a message, in a new thread", () => act.send("Look.", true), "POST /work-items/w1/escalate", { message: "Look.", new_thread: true }],
    ["Stop, or withdraw", () => act.stop(), "POST /work-items/w1/escalate/stop", {}],
    ["dismiss", () => act.dismiss(7), "DELETE /work-items/w1/chat/messages/7", {}],
    ["raise the cap a message names, with no retry", () => act.raise!(7, 25), "POST /work-items/w1/budget/raise", { message_id: 7, budget_usd: 25 }],
  ])("sends %s", async (_n, call, route, body) => {
    const calls = stubFetch({ [route]: [200, {}] });
    expect(await call()).toMatchObject({ ok: true });
    expect(calls.map((c) => ({ route: `${c.method} ${c.path}`, body: c.body }))).toEqual([{ route, body }]);
  });

  it("answers an ask by its id, with this browser's id and the digest the card showed", async () => {
    const calls = stubFetch({ "POST /work-items/w1/asks/a9/answer": [200, {}] });
    expect(await act.answer(ask({ id: "a9", sha: "digest-9" }), true)).toMatchObject({ ok: true });
    expect(calls.map((c) => c.body)).toEqual([{ allow: true, device: deviceId(), sha: "digest-9" }]);
  });
});

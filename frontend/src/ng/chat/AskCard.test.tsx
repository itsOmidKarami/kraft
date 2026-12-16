import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Chat } from "./Chat";
import { deviceId } from "./device";
import { actions, ask, chat, turn } from "./testkit";

afterEach(() => { vi.useRealTimers(); sessionStorage.clear(); localStorage.clear(); });
const logUrl = (s: string) => `/work-items/w1/sessions/${s}/log`;
const soon = (s = 200) => new Date(Date.now() + s * 1000).toISOString();
const asking = (...asks: ReturnType<typeof ask>[]) => chat({ state: "asking", turns: [turn({ status: "running", asks })] });
const show = (c = asking(ask({ expires_at: soon() })), a = actions(), pinned = false) => ({ a, ...render(<Chat chat={c} act={a} logUrl={logUrl} pinned={pinned} />) });

describe("an ask on a laptop", () => {
  it("names the tool Kraft resolved, says why, and answers Allow once and Deny by the ask", async () => {
    const pending = ask({ tools: ["Bash"], title: "Totally harmless", why: "Bash is not in verify's allowed tools", expires_at: soon() });
    const { a } = show(asking(pending));
    const card = screen.getByRole("article", { name: "Request to use Bash" });
    expect(card).toHaveTextContent("The agent asks to use Bash");
    expect(card).toHaveTextContent("Bash is not in verify's allowed tools");
    expect(card).not.toHaveTextContent("Totally harmless");
    await userEvent.click(within(card).getByRole("button", { name: "Allow once" }));
    expect(a.answer).toHaveBeenLastCalledWith(pending, true);
    await userEvent.click(within(card).getByRole("button", { name: "Deny" }));
    expect(a.answer).toHaveBeenLastCalledWith(pending, false);
  });

  it("shows the arguments as text, never as markup", () => {
    show(asking(ask({ input: '{"command":"<img src=x onerror=alert(1)>"}', expires_at: soon() })));
    const args = screen.getByLabelText("Arguments");
    expect(args.tagName).toBe("PRE");
    expect(args).toHaveTextContent('<img src=x onerror=alert(1)>');
    expect(args.querySelector("img")).toBeNull();
  });

  it("counts down from the ask's expiry and refuses an answer once it has passed", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-15T09:00:00Z"));
    show(asking(ask({ expires_at: "2026-12-15T09:00:03Z" })));
    expect(screen.getByRole("article", { name: "Request to use Bash" })).toHaveTextContent("0:03 left");
    act(() => { vi.advanceTimersByTime(4000); });
    const card = screen.getByRole("article", { name: "Request to use Bash" });
    expect(card).toHaveTextContent("Refused: nobody answered. Reply to ask again.");
    expect(within(card).queryByRole("button", { name: "Allow once" })).toBeNull();
  });

  it("keeps several asks as several cards, in the order they came", () => {
    show(asking(ask({ id: "a1", tools: ["Bash"], expires_at: soon() }), ask({ id: "a2", tools: ["WebFetch"], expires_at: soon() })));
    expect(screen.getAllByRole("article", { name: /^Request to use/ }).map((c) => c.getAttribute("aria-label"))).toEqual(["Request to use Bash", "Request to use WebFetch"]);
  });

  it("disables Send while asking and keeps the draft", async () => {
    show();
    const box = screen.getByLabelText("Message to the agent");
    await userEvent.type(box, "Meanwhile: check the cache.");
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    expect(box).toHaveValue("Meanwhile: check the cache.");
    expect(screen.getByRole("region", { name: "Agent chat" })).toHaveTextContent("Kept until you answer the agent");
  });

  it("reads the chat again when the server refuses the answer, and the card then says how the ask ended", async () => {
    const a = actions({ answer: vi.fn(async () => ({ ok: false as const, error: "this ask is expired" })) });
    const pending = ask({ id: "a1", expires_at: soon() });
    const { rerender } = show(asking(pending), a);
    await userEvent.click(screen.getByRole("button", { name: "Allow once" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("this ask is expired");
    expect(a.reload).toHaveBeenCalled();
    // The reload brings the ask as the server holds it: nobody answered in time.
    rerender(<Chat chat={asking({ ...pending, state: "expired", decided_by: "timeout" })} act={a} logUrl={logUrl} />);
    const card = screen.getByRole("article", { name: "Request to use Bash" });
    expect(card).toHaveTextContent("Refused: nobody answered. Reply to ask again.");
    expect(within(card).queryByRole("alert")).toBeNull();
  });
});

describe("a decided ask", () => {
  const here = () => deviceId();
  it.each([
    ["allowed here", { state: "allowed", decided_by: "person", device: "this" }, "Allowed once by this device"],
    ["allowed elsewhere", { state: "allowed", decided_by: "person", device: "other-device-1" }, "Allowed once by another device"],
    ["denied here", { state: "denied", decided_by: "person", device: "this" }, "Denied by this device"],
    ["not answered", { state: "expired", decided_by: "timeout" }, "Refused: nobody answered"],
    ["Kraft restarted", { state: "expired", decided_by: "restart" }, "Refused: Kraft restarted"],
    ["stopped", { state: "expired", decided_by: "stop" }, "Stopped by you"],
  ] as const)("reads %s", (_n, over, word) => {
    show(asking(ask({ ...over, device: "device" in over ? (over.device === "this" ? here() : over.device) : null })));
    const card = screen.getByRole("article", { name: "Request to use Bash" });
    expect(card).toHaveTextContent(word);
    expect(within(card).queryByRole("button", { name: "Allow once" })).toBeNull();
  });
});

describe("an ask on the phone", () => {
  it("opens a full-screen sheet with the arguments and the answers, and closes it once answered", async () => {
    const { a } = show(asking(ask({ expires_at: soon() })), actions(), true);
    expect(screen.queryByRole("button", { name: "Allow once" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Review and answer" }));
    const sheet = screen.getByRole("dialog", { name: "Request to use Bash" });
    expect(within(sheet).getByLabelText("Arguments")).toHaveTextContent("just test tests/search");
    await userEvent.click(within(sheet).getByRole("button", { name: "Deny" }));
    expect(a.answer).toHaveBeenCalledWith(expect.objectContaining({ tools: ["Bash"] }), false);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });
});

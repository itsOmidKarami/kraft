import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useStore } from "../../store";
import { item } from "../../testFixtures";
import { Toaster as PhoneToaster } from "../phone/nav/Toaster";
import { showToast, Toaster } from "../ui/Toast";
import { MAX_TOASTS, TOAST_MS } from "../ui/toastModel";
import { chat } from "./testkit";

beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }));
afterEach(() => { vi.useRealTimers(); useStore.setState({ workItems: {} }); });

const rows = (...r: Partial<ReturnType<typeof item>>[]) => useStore.setState({ workItems: Object.fromEntries(r.map((x) => [x.id!, item(x)])) });
const Where = () => <p data-testid="where">{useLocation().pathname + useLocation().search}</p>;
const mount = (el: React.ReactNode, at = "/") => render(<MemoryRouter initialEntries={[at]}>{el}<Where /></MemoryRouter>);

describe.each([["desktop", <Toaster key="d" />], ["phone", <PhoneToaster key="p" />]] as const)("the ask toast on the %s", (_n, toaster) => {
  it("stays for an item whose chat is asking, however long, and opens its chat", async () => {
    rows({ id: "w1", title: "Fix the cache", chat_state: "asking" });
    mount(toaster);
    expect(screen.getByText(/The agent is asking you · Fix the cache/)).toBeInTheDocument();
    act(() => void vi.advanceTimersByTime(TOAST_MS * 20));
    expect(screen.getByText(/The agent is asking you/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Open the chat" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/work-items/w1?chat=1");
    // The chat is open now: the card is in front of the person, so the toast steps aside.
    expect(screen.queryByText(/The agent is asking you/)).toBeNull();
  });

  it("goes when the chat's state moves on, and shows nothing for another state", () => {
    rows({ id: "w1", chat_state: "asking" }, { id: "w2", chat_state: "working" });
    mount(toaster);
    expect(screen.getAllByText(/The agent is asking you/)).toHaveLength(1);
    act(() => useStore.setState({ workItems: { w1: item({ id: "w1", chat_state: "asking", chat: chat({ state: "working" }) }) } }));
    expect(screen.queryByText(/The agent is asking you/)).toBeNull();
  });

  it.each([
    ["the chat's own address", "/work-items/w1?chat=1", false],
    ["the Thread tab that opens it", "/work-items/w1/nodes/verify?tab=thread", false],
    ["the item without its chat", "/work-items/w1", true],
    ["another item's chat", "/work-items/w2?chat=1", true],
  ])("keeps out of the way of an open chat: on %s it shows %s", (_n, at, shown) => {
    rows({ id: "w1", chat_state: "asking" });
    mount(toaster, at);
    expect(screen.queryByText(/The agent is asking you/) !== null).toBe(shown);
  });

  it("is not crowded out by the toasts that are", () => {
    rows({ id: "w1", chat_state: "asking" });
    mount(toaster);
    for (let i = 0; i <= MAX_TOASTS + 1; i++) act(() => showToast(`done ${i}`));
    expect(screen.getByText(/The agent is asking you/)).toBeInTheDocument();
  });
});

it("shows nothing where there is no router to open the chat in", () => {
  rows({ id: "w1", chat_state: "asking" });
  render(<Toaster />);
  expect(screen.queryByText(/The agent is asking you/)).toBeNull();
});

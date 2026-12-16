import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useStore } from "../../store";
import { ItemPage } from "./ItemPage";
import { useMoment } from "./moment";
import { frame, stubFetch, timelineOf } from "./testkit";
import { usePaneMemory } from "./Workspace";

// The item load answers at once for whichever id the page asks for, so a change of id re-renders `ItemPage` with the new
// item and never passes through "loading" (which would unmount everything under it by itself). What clears the moment
// then is the page's own `key` and the workspace's cleanup, which is what these rows pin.
vi.mock("./useItem", async (orig) => {
  const real = await orig<typeof import("./useItem")>();
  const { detail } = await import("./testkit");
  const made = new Map<string, ReturnType<typeof detail>>();
  return {
    ...real,
    useItem: (id: string) => {
      if (!made.has(id)) made.set(id, detail({ id, title: `Item ${id}`, display_status: "running", current_node_id: "plan" }));
      return { state: "ready" as const, item: made.get(id)!, version: "1", reload: async () => {} };
    },
  };
});

const at = (min: number) => new Date(2026, 9, 24, 0, min).toISOString();
const timeline = timelineOf([frame(1, at(0)), frame(2, at(30))]);
beforeEach(() => {
  usePaneMemory.setState({ pane: { open: true, userCollapsed: false } });
  useStore.setState({ eventsByItem: {} });
  stubFetch({ "GET /work-items/w1/timeline": [200, timeline], "GET /work-items/w2/timeline": [200, timeline] });
});
afterEach(() => { vi.unstubAllGlobals(); useMoment.getState().clear(); });

const mount = () =>
  render(
    <MemoryRouter initialEntries={["/work-items/w1"]}>
      <Routes><Route path="/work-items/:id" element={<><ItemPage /><Link to="/work-items/w2">next</Link></>} /></Routes>
    </MemoryRouter>,
  );
const lookBack = async () => {
  const bar = await screen.findByRole("slider", { name: "Time bar" });
  bar.focus();
  await userEvent.keyboard("{Home}");
  expect(await screen.findByRole("button", { name: "Back to now" })).toBeInTheDocument();
};

describe("ItemPage, the moment between items", () => {
  it("starts the next item at now: a moment set on item A is not carried to item B, with no load between them", async () => {
    mount();
    await lookBack();
    expect(useMoment.getState().id).toBe("w1");
    await userEvent.click(screen.getByText("next"));
    expect(await screen.findByRole("heading", { name: "Item w2" })).toBeInTheDocument();
    expect(await screen.findByRole("slider", { name: "Time bar" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Back to now" })).toBeNull();
    expect(screen.queryByText(/looking at the past/)).toBeNull();
    expect(useMoment.getState().id).toBeNull();
  });

  it("clears the page's moment when the page goes away", async () => {
    const { unmount } = mount();
    await lookBack();
    unmount();
    expect(useMoment.getState()).toMatchObject({ id: null, item: null });
  });
});

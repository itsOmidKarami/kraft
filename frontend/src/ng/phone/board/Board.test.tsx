import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../../../api";
import { useStore } from "../../../store";
import type { DisplayStatus, WorkItem } from "../../../types";
import { groupOf, groupsOf } from "../../board/model";
import { resetBoardPrefs } from "../../board/prefs";
import { acceptWrites, detail, stubFetch } from "../../item/testkit";
import { Board } from "./Board";
import { useNeedsCount } from "../nav/needsCount";

/** The writes these pages send; any other write is refused. */
const WRITES = acceptWrites("POST /work-items/p5/resume");

const item = (id: string, display_status: DisplayStatus, over: Partial<WorkItem> = {}): WorkItem =>
  detail({ id, title: `Item ${id}`, display_status, bead_id: `kraft-${id}`, updated_at: `2026-09-13T0${id.slice(-1)}:00:00Z`, ...over });
const gate = (id: string, over: Partial<WorkItem> = {}) =>
  item(id, "needs_you", { current_node_id: "plan_approval", pending_gate: "plan_approval", stop: { kind: "gate", node: "plan_approval", resume_at: null, reason: null }, ...over });

const put = (...list: WorkItem[]) => {
  useStore.setState({ workItems: Object.fromEntries(list.map((i) => [i.id, i])), connection: "open" } as never);
  vi.spyOn(api, "listWorkItems").mockResolvedValue({ items: list, cursor: 1 });
};
function Where() {
  const l = useLocation();
  return <output aria-label="where">{l.pathname + l.search}{JSON.stringify((l.state as object) ?? null)}</output>;
}
const mount = (path = "/") =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/" element={<><Board /><Where /></>} />
        <Route path="*" element={<Where />} />
      </Routes>
    </MemoryRouter>,
  );
const where = () => screen.getByLabelText("where").textContent;

beforeEach(() => {
  resetBoardPrefs();
  vi.spyOn(api, "getRepos").mockResolvedValue({ repos: [{ path: "/r" } as never] });
  vi.spyOn(api, "getTheme").mockResolvedValue({ board: { group_by: "status", show_done: 2, open_in: "peek" } } as never);
  put();
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("the phone board, against a server older than its interface (R10c-01)", () => {
  it("says over the board to restart when /health has a version but no installed", async () => {
    vi.spyOn(api, "getHealth").mockResolvedValue({ status: "ok", version: "1.4.0" } as never);
    put(item("r1", "running"));
    mount();
    expect(await screen.findByRole("alert")).toHaveTextContent("This server is older than its web interface");
  });

  // R11b-08: an update or a rollback under an open tab said nothing on the phone; the desktop's sidebar did.
  it.each([
    ["an update", "2.0.1", "Kraft v2.0.1 installed: restart to finish the update."],
    ["a rollback", "1.4.0", "Kraft v1.4.0 installed, older than this server: see About."],
  ])("says what %s installed under it needs, as the sidebar does", async (_what, installed, line) => {
    vi.spyOn(api, "getHealth").mockResolvedValue({ status: "ok", version: "2.0.0", installed } as never);
    put(item("r1", "running"));
    mount();
    expect(await screen.findByText(line)).toHaveAttribute("role", "status");
  });

  it("says nothing when the server reports what is installed", async () => {
    vi.spyOn(api, "getHealth").mockResolvedValue({ status: "ok", version: "2.0.0", installed: "2.0.0" } as never);
    put(item("r1", "running"));
    mount();
    await screen.findByText("Item r1");
    await waitFor(() => expect(api.getHealth).toHaveBeenCalled());
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("the phone board, with Kraft's own chains drifted", () => {
  it("says how many lines, and Hide stores the signature and removes the line", async () => {
    localStorage.clear();
    vi.spyOn(api, "getHealth").mockResolvedValue({ status: "ok", kraft_default: { signature: "abc", count: 2 } } as never);
    vi.spyOn(api, "getKraftDefault").mockResolvedValue({ lines: ["one", "two"], signature: "abc" });
    put(item("r1", "running"));
    mount();
    expect(await screen.findByText("Kraft's own chains need attention")).toBeInTheDocument();
    expect(screen.getByText(/2 item\(s\)/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Hide until it changes" }));
    expect(localStorage.getItem("kraft.kraftDefault.hidden")).toBe("abc");
    expect(screen.queryByText("Kraft's own chains need attention")).toBeNull();
  });
});

describe("the phone board (B)", () => {
  it("files items in the desktop's four groups, in its order, and the groups equal groupsOf", async () => {
    const list = [item("r1", "running"), gate("g2"), item("d3", "done"), item("p4", "paused", { current_node_id: null }), item("p5", "paused"), item("f6", "failed")];
    put(...list);
    mount();
    await act(async () => {});
    const heads = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    const want = groupsOf(list, { filter: { q: "", repo: "", chain: "", gate: "", stop: "" }, group: "status", sort: "attention", doneCap: 2 }).filter((g) => g.total).map((g) => `${g.label}${g.total}`);
    expect(heads).toEqual(want);
    // Paused mid-chain and failed are under Needs you, a paused item with no node is Not started (R54).
    const needs = screen.getByRole("region", { name: "Needs you" });
    expect(within(needs).getByText("Item p5")).toBeInTheDocument();
    expect(within(needs).getByText("Item f6")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Not started" })).getByText("Item p4")).toBeInTheDocument();
  });

  it("tells a failed card's reason from the other stops by --bad and an icon, as the desktop row does", async () => {
    put(item("f1", "failed"), gate("g2"));
    mount();
    await act(async () => {});
    const tails = [...document.querySelectorAll<HTMLElement>("[data-row] .ph-card-tail")];
    const failed = document.querySelector('[data-row="f1"] .ph-card-tail')!;
    const gated = document.querySelector('[data-row="g2"] .ph-card-tail')!;
    expect(tails).toHaveLength(2);
    expect(failed).toHaveClass("ph-is-failed");
    expect(failed.querySelector("svg")).not.toBeNull();
    expect(gated).not.toHaveClass("ph-is-failed");
  });

  it("says on its card that an in-place item runs in your checkout, and a worktree item nothing of the kind", async () => {
    put({ ...item("p1", "running"), in_place: true }, item("w2", "running"));
    mount();
    await act(async () => {});
    expect(document.querySelector('[data-row="p1"] .ph-card-meta')).toHaveTextContent("in your checkout");
    expect(document.querySelector('[data-row="w2"] .ph-card-meta')).not.toHaveTextContent("in your checkout");
  });

  it("wraps a card's long tail after its path's slashes, never mid-folder, the words whole", async () => {
    const reason = "would overwrite local.cfg and $5.00 in /Volumes/Work/clients/acme-corporation/monorepo";
    put(item("c1", "needs_you", { stop: { kind: "checkout", node: "verification", resume_at: null, reason } }));
    mount();
    await act(async () => {});
    const tail = document.querySelector('[data-row="c1"] .ph-card-tail')!;
    expect(tail.innerHTML).toContain("/<wbr>Work/<wbr>clients/<wbr>acme-corporation/<wbr>");
    expect(tail.innerHTML).toContain("would overwrite local.cfg and $5.00 in /");
    expect(tail).toHaveTextContent(reason);
  });

  it("a paused card's tail is neutral: ph-is-hot (amber) is only for a stop that needs a human", async () => {
    put(item("p1", "paused"), gate("g2"));
    mount();
    await act(async () => {});
    expect(document.querySelector('[data-row="p1"] .ph-card-tail')).not.toHaveClass("ph-is-hot");
    expect(document.querySelector('[data-row="g2"] .ph-card-tail')).toHaveClass("ph-is-hot");
  });

  it("counts the chips from the same rule as the tab badge, and the chip is in the URL", async () => {
    const list = [gate("g1"), item("f2", "failed"), item("r3", "running"), item("d4", "done")];
    put(...list);
    let badge = -1;
    function Probe() { badge = useNeedsCount(); return null; }
    render(<Probe />);
    mount();
    await act(async () => {});
    const needsChip = screen.getByRole("button", { name: /^Needs you/ });
    expect(needsChip).toHaveTextContent(String(badge));
    expect(badge).toBe(list.filter((i) => groupOf(i) === "needs").length);
    await userEvent.click(needsChip);
    expect(where()).toContain("/?f=needs");
    expect(screen.queryByText("Item r3")).toBeNull();
    expect(screen.getByText("Item g1")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /^All\d+$/ }));
    expect(where()).not.toContain("f=");
  });

  it("says one line with Clear when the chosen chip holds nothing, and Clear shows the board again", async () => {
    put(item("r3", "running"));
    mount("/?f=done");
    await act(async () => {});
    expect(screen.getByText("Nothing matches this filter.")).toBeInTheDocument();
    expect(screen.queryByRole("region")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(where()).not.toContain("f=");
    expect(screen.getByText("Item r3")).toBeInTheDocument();
  });

  it("filters by chain, gate and stop reason from their sheets, in the URL", async () => {
    put(
      gate("g1"),
      item("m1", "needs_you", { chain_template: "docs_only", stop: { kind: "mr_closed", node: "merge_request", resume_at: null, reason: null } }),
      item("r3", "running"),
    );
    mount();
    await act(async () => {});
    await userEvent.click(screen.getByRole("button", { name: /^Chain/ }));
    await userEvent.click(screen.getByRole("radio", { name: /docs_only/ }));
    expect(where()).toContain("chain=docs_only");
    expect(screen.getByText("Item m1")).toBeInTheDocument();
    expect(screen.queryByText("Item g1")).toBeNull();
    expect(screen.getByRole("button", { name: /^Needs you/ })).toHaveTextContent("1");

    await userEvent.click(screen.getByRole("button", { name: /Chain · docs_only/ }));
    await userEvent.click(screen.getByRole("radio", { name: /All chains/ }));
    await userEvent.click(screen.getByRole("button", { name: /^Gate/ }));
    await userEvent.click(screen.getByRole("radio", { name: /approve plan/ }));
    expect(where()).toContain("gate=plan_approval");
    expect(screen.getByText("Item g1")).toBeInTheDocument();
    expect(screen.queryByText("Item r3")).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: /Gate · approve plan/ }));
    await userEvent.click(screen.getByRole("radio", { name: /All gates/ }));
    await userEvent.click(screen.getByRole("button", { name: /^Stop reason/ }));
    await userEvent.click(screen.getByRole("radio", { name: /MR closed/ }));
    expect(where()).toContain("stop=mr_closed");
    expect(screen.queryByText("Item g1")).toBeNull();
  });

  it("says so when a link's gate has nothing waiting, and Clear drops the gate and the stop", async () => {
    put(item("r3", "running"));
    mount("/?gate=spec_approval&stop=budget");
    await act(async () => {});
    expect(screen.getByText("Nothing matches this filter.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Gate · spec approval/ })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(where()).not.toContain("gate=");
    expect(where()).not.toContain("stop=");
    expect(screen.getByText("Item r3")).toBeInTheDocument();
  });

  it("has a Not started chip, so the four chips add up to All", async () => {
    put(gate("g1"), item("r2", "running"), item("n3", "paused", { current_node_id: null }), item("n4", "paused", { current_node_id: null }), item("d5", "done"));
    mount();
    await act(async () => {});
    const chips = screen.getAllByRole("button", { name: /^(Needs you|Running|Not started|Done)\d+$/ }).map((b) => b.textContent);
    expect(chips).toEqual(["Needs you1", "Running1", "Not started2", "Done1"]);
    expect(screen.getByRole("button", { name: /^All\d+$/ })).toHaveTextContent("All5");
    await userEvent.click(screen.getByRole("button", { name: /^Not started/ }));
    expect(where()).toContain("/?f=not_started");
    expect(screen.getByText("Item n3")).toBeInTheDocument();
    expect(screen.queryByText("Item r2")).toBeNull();
  });

  it("opens an item on a tap of the card", async () => {
    put(item("r1", "running"));
    mount();
    await userEvent.click(await screen.findByText("Item r1"));
    expect(where()).toContain("/work-items/r1");
  });

  it("lists a parent's slices on its card, opens each as its own item, and keeps a slice off the board as a card", async () => {
    const children = [
      { id: "c1", title: "Item p1 · slice 1: Cache reads", slice_key: 1, status: "needs_human", display_status: "needs_you" as const, current_node_id: "verification", cost_usd: 0.4 },
      { id: "c2", title: "Item p1 · slice 2: Cache writes", slice_key: 2, status: "completed", display_status: "archived" as const, current_node_id: "verification", cost_usd: 0.2 },
    ];
    // A live `work_item_created` can leave the child itself in the store: it is no card of its own.
    put(item("p1", "running", { children, slices: { done: 1, needs_you: 1, paused: 0, running: 0, queued: 0, dropped: 0, total: 2 } }), item("c1", "needs_you", { parent_id: "p1", slice_key: 1 }));
    mount();
    const slices = await screen.findByRole("list", { name: "Slices of Item p1 that need you" });
    expect(screen.queryByText("Item c1")).toBeNull();
    // Only the slice that needs you, by its own name, not its parent's again; the archived one is in the summary alone.
    expect(within(slices).getAllByRole("button").map((b) => b.getAttribute("aria-label"))).toEqual(["slice 1: Cache reads, needs you · verification"]);
    await userEvent.click(within(slices).getByRole("button", { name: /Cache reads/ }));
    expect(where()).toContain("/work-items/c1");
  });

  it("caps Done at show_done with a Show all row", async () => {
    put(item("d1", "done"), item("d2", "done"), item("d3", "done"));
    mount();
    await screen.findByText("Item d3");
    expect(screen.queryByText("Item d1")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Show all 3" }));
    expect(screen.getByText("Item d1")).toBeInTheDocument();
  });

  it("filters by repo through the sheet and keeps Back on the board", async () => {
    put(item("a1", "running", { repo: "/code/alpha" }), item("b2", "running", { repo: "/code/beta" }));
    mount();
    await screen.findByText("Item a1");
    await userEvent.click(screen.getByRole("button", { name: /All repos/ }));
    const sheet = screen.getByRole("dialog", { name: "Repo" });
    expect(within(sheet).getByRole("radio", { name: /All repos/, checked: true })).toBeInTheDocument();
    await userEvent.click(within(sheet).getByRole("radio", { name: /beta/ }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(where()).toContain("repo=%2Fcode%2Fbeta");
    expect(screen.queryByText("Item a1")).toBeNull();
    expect(screen.getByText("Item b2")).toBeInTheDocument();
  });

  it("says why it is empty: no items, a filter with no match, no repo connected", async () => {
    mount();
    expect(await screen.findByText("Nothing here. Tap + to file one.")).toBeInTheDocument();
    vi.spyOn(api, "getRepos").mockResolvedValue({ repos: [] });
    mount();
    // `kraft repo connect` connects one; `kraft admin init` never does, and
    // More › Repos on a phone cannot connect a path either.
    expect(await screen.findByText(/No repository is connected/)).toHaveTextContent(
      "No repository is connected. Run kraft repo connect in a repo on the machine, or connect one from a computer.",
    );
    expect(screen.queryByRole("link", { name: "More › Repos" })).toBeNull();
  });

  it("keeps the rows when the list read fails, and records why", async () => {
    put(item("r1", "running"));
    vi.spyOn(api, "listWorkItems").mockRejectedValue(new Error("down"));
    mount();
    await waitFor(() => expect(useStore.getState().loadError).toBe("down"));
    expect(screen.getByText("Item r1")).toBeInTheDocument();
  });

  it("does not call an empty list nothing while the read failed", async () => {
    put();
    vi.spyOn(api, "listWorkItems").mockRejectedValue(new Error("down"));
    mount();
    await waitFor(() => expect(useStore.getState().loadError).toBe("down"));
    expect(screen.queryByText("Nothing here. Tap + to file one.")).toBeNull();
  });
});

describe("a card's inline actions (B.4)", () => {
  it("gate stop: one Review button opens the gate's review and sends nothing", async () => {
    put(gate("g1"));
    const calls = stubFetch();
    mount();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Request changes…" })).toBeNull();
    const review = await screen.findByRole("button", { name: "Review" });
    // Outlined, as on the desktop row: the filled button is for retry and resume.
    expect(review).toHaveClass("btn-secondary");
    expect(review).not.toHaveClass("btn-primary");
    await userEvent.click(review);
    await waitFor(() => expect(where()).toContain("/work-items/g1/review?gate=plan_approval"));
    expect(calls.filter((c) => c.method === "POST")).toEqual([]);
  });

  it("cap, budget, question, failed and paused each get their one button", async () => {
    put(
      item("c1", "needs_you", { stop: { kind: "cap", node: "verification", resume_at: null, reason: null, raisable: true } }),
      item("b2", "needs_you", { stop: { kind: "budget", node: "verification", resume_at: null, reason: null } }),
      item("q3", "needs_you", { stop: { kind: "question", node: "verification", resume_at: null, reason: "needs_context: allow it?" } }),
      item("f4", "failed", { stop: { kind: "failed", node: "verification", resume_at: null, reason: null } }),
      item("p5", "paused"),
      item("r6", "running"),
    );
    const calls = stubFetch();
    mount();
    await screen.findByText("Item c1");
    const card = (id: string) => within(document.querySelector(`[data-row="${id}"]`) as HTMLElement);
    // The desktop row's words for the same stops (PH-10); the item screen decides whether it can raise them.
    expect(card("c1").getByRole("button", { name: "Raise cap" })).toBeInTheDocument();
    expect(card("b2").getByRole("button", { name: "Raise budget" })).toBeInTheDocument();
    expect(card("q3").getByRole("button", { name: "Answer…" })).toBeInTheDocument();
    expect(card("f4").getByRole("button", { name: "Retry…" })).toBeInTheDocument();
    // Filled or outlined as the desktop row draws the same action: only a gate is outlined.
    const filled = (id: string, name: string) => card(id).getByRole("button", { name }).classList.contains("btn-primary");
    expect([filled("c1", "Raise cap"), filled("b2", "Raise budget"), filled("q3", "Answer…"), filled("f4", "Retry…"), filled("p5", "Resume")]).toEqual([true, true, true, true, true]);
    // A running card has its tap target and nothing inline.
    expect(card("r6").getAllByRole("button")).toHaveLength(1);

    await userEvent.click(card("b2").getByRole("button", { name: "Raise budget" }));
    expect(where()).toContain("/work-items/b2?raise=1");
    // The board reads /health for the restart banner (R10c-01) and /agents/* for the role-request line; Raise budget itself sends nothing.
    expect(calls.filter((c) => c.path !== "/health" && !c.path.startsWith("/agents/"))).toEqual([]);
  });

  it("paused mid-chain: Resume calls act.resume", async () => {
    put(item("p5", "paused"));
    const calls = stubFetch(WRITES);
    mount();
    await userEvent.click(await screen.findByRole("button", { name: "Resume" }));
    await waitFor(() => expect(calls.at(-1)).toEqual({ method: "POST", path: "/work-items/p5/resume", body: { steer: null } }));
  });

  it("disables the buttons while offline", async () => {
    put(gate("g1"));
    stubFetch();
    vi.spyOn(api, "listWorkItems").mockRejectedValue(new Error("down"));
    mount();
    expect(await screen.findByRole("button", { name: "Review" })).toBeDisabled();
  });
});

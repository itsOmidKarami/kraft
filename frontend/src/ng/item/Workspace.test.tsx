import { useEffect } from "react";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";
import type { WorkerSession } from "../../types";
import { layout } from "../graph/layout";
import { canvasWidth, chatting, detail, FROZEN, fresh, frame, holdFetch, SLICED, span, stubFetch, timelineOf, V1 } from "./testkit";
import { chat, record, turn } from "../chat/testkit";
import { resetHarnessOptions } from "../templates/panes/useHarnessOptions";
import { WENT_ON } from "./panes/past";
import { THREAD_LEFT_OUT } from "./panes/Thread";
import { askChat, openBudgetEditor, usePaneMemory, Workspace } from "./Workspace";

beforeEach(() => {
  trail.length = 0;
  stubFetch();
  usePaneMemory.setState({ pane: { open: true, userCollapsed: false } });
});
afterEach(() => vi.unstubAllGlobals());

let nav: ReturnType<typeof useNavigate>;
// Each distinct address the page showed, in order: a navigation that replaced, or that did nothing, leaves one entry.
const trail: string[] = [];
function Where() {
  const loc = useLocation();
  nav = useNavigate();
  useEffect(() => { const here = loc.pathname + loc.search; if (trail.at(-1) !== here) trail.push(here); }, [loc]);
  return <output data-testid="where">{loc.pathname + loc.search}</output>;
}
const mount = (path = "/work-items/w1", over: Parameters<typeof detail>[0] = {}) =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        {["/work-items/:id", "/work-items/:id/nodes/:node"].map((p) => (
          <Route key={p} path={p} element={<><Workspace item={detail(over)} version="1" reload={() => {}} /><Where /></>} />
        ))}
      </Routes>
    </MemoryRouter>,
  );
const where = () => screen.getByTestId("where").textContent;

describe("Workspace", () => {
  it("clicking a gate's reviewer selects the reviewer's task pane, not the gate", async () => {
    const materialized_chain = JSON.stringify({ chain: { nodes: [{ id: "plan_approval", kind: "gate", auto_review: { id: "auto_review", kind: "agent" } }] } });
    mount("/work-items/w1/nodes/plan_approval", { materialized_chain });
    await userEvent.click(screen.getByRole("button", { name: /auto_review.*reviewer task/ }));
    expect(where()).toBe("/work-items/w1/nodes/plan_approval?sel=plan_approval.auto_review");
    expect(screen.getByRole("complementary", { name: "auto_review pane" })).toBeInTheDocument();
  });

  it("opens a gate on the round the URL names, with its note, and 'latest ↩' goes back to the newest", async () => {
    const round = (n: number, over = {}) => ({ n, requested_at: "t", ended_at: "t", outcome: "approved", by: "assistant", note: null, sent_to: null, verdict: null, reopened: false, reviewer: null, review: null, threads: { total: 0, open: 0, by_label: { must_fix: 0, question: 0, nit: 0 } }, first_threads: [], ...over });
    const gate_rounds = { plan_approval: [round(1, { outcome: "rejected", note: "Cover the invalidation story", sent_to: "plan" }), round(2)] };
    mount("/work-items/w1/nodes/plan_approval?pass=1", { gate_rounds } as never);
    expect(document.querySelector(".gateview-said")).toHaveTextContent("Cover the invalidation story");
    await userEvent.click(screen.getByRole("button", { name: "latest ↩" }));
    expect(where()).toBe("/work-items/w1/nodes/plan_approval");
    expect(document.querySelector(".gateview-said")).toBeNull();
  });

  // The canvas previews a round's note; the drawer holds it whole, and gives focus back to the button that opened it.
  it("opens a round's whole note in the document drawer from Read the note, and returns focus to the button", async () => {
    const note = "Cover the `invalidation` story.\n\nAlso say what a **blob_sha** change does mid-query.";
    const round = (n: number, over = {}) => ({ n, requested_at: "2026-09-13T09:00:00Z", ended_at: "2026-09-13T09:05:00Z", outcome: "approved", by: "assistant", note: null, sent_to: null, verdict: null, reopened: false, reviewer: null, review: null, threads: { total: 0, open: 0, by_label: { must_fix: 0, question: 0, nit: 0 } }, first_threads: [], ...over });
    const calls = stubFetch();
    mount("/work-items/w1/nodes/plan_approval?pass=1", { gate_rounds: { plan_approval: [round(1, { outcome: "rejected", note, sent_to: "plan" }), round(2)] } } as never);
    const preview = document.querySelector(".gateview-said")!;
    expect(preview).toHaveTextContent("invalidation");
    expect(preview).not.toHaveTextContent("blob_sha");
    const before = calls.length;
    const button = screen.getByRole("button", { name: "Read the note" });
    // A press that leaves focus where it was (Safari does not focus a pressed button): the drawer is told where to return it.
    fireEvent.click(button);
    expect(button).not.toHaveFocus();
    const drawer = await screen.findByRole("dialog", { name: "plan_approval · round 1 note" });
    expect(drawer).toHaveTextContent(/changes requested · assistant · .+/);
    expect(within(drawer).getByText("blob_sha").tagName).toBe("STRONG");
    expect(within(drawer).getByText("invalidation").tagName).toBe("CODE");
    expect(calls.length).toBe(before);
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: "plan_approval · round 1 note" })).toBeNull();
    expect(button).toHaveFocus();
  });

  describe("a gate pane's rounds", () => {
    const round = (n: number, over = {}) => ({ n, requested_at: "t", ended_at: "t", outcome: "approved", by: "assistant", note: null, sent_to: null, verdict: null, reopened: false, reviewer: null, review: null, threads: { total: 0, open: 0, by_label: { must_fix: 0, question: 0, nit: 0 } }, first_threads: [], ...over });
    const waiting = {
      pending_gate: "plan_approval", current_node_id: "plan_approval", display_status: "needs_you", gate_artifact: ".x/plan.md",
      gate_rounds: { plan_approval: [round(1, { outcome: "rejected", note: "redo it", sent_to: "plan" }), round(2, { outcome: "pending", by: null, ended_at: null })] },
    };

    it.each([
      ["the current, waiting round has it", "/work-items/w1/nodes/plan_approval", true],
      ["a past round has no decision footer", "/work-items/w1/nodes/plan_approval?pass=1", false],
    ])("%s", (_name, path, footer) => {
      mount(path, waiting as never);
      const pane = screen.getByRole("complementary", { name: "plan_approval pane" });
      expect(within(pane).queryByRole("button", { name: "Approve" }) !== null).toBe(footer);
      expect(within(pane).queryByRole("button", { name: "Request changes…" }) !== null).toBe(footer);
    });

    it("a gate the newest round of which a person sent back, and which isn't waiting, says so in the pane's subtitle", () => {
      const sentBack = { current_node_id: "plan", gate_rounds: { plan_approval: [round(1, { outcome: "rejected", by: "human", note: "redo it", sent_to: "plan" })] } };
      mount("/work-items/w1/nodes/plan_approval", sentBack as never);
      expect(within(screen.getByRole("complementary", { name: "plan_approval pane" })).getByText("gate node · changes requested · you")).toBeInTheDocument();
    });

    it("a History click from the chain overview opens the gate on that round", async () => {
      mount("/work-items/w1?sel=plan_approval", waiting as never);
      await userEvent.click(within(screen.getByRole("complementary", { name: "plan_approval pane" })).getByRole("button", { name: /^Round 1/ }));
      expect(where()).toBe("/work-items/w1/nodes/plan_approval?pass=1");
    });
  });

  it("opens on the chain's pane, and a node click selects it in the URL", async () => {
    mount();
    expect(screen.getByRole("complementary", { name: "default pane" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "plan, node, done" }));
    expect(where()).toBe("/work-items/w1?sel=plan");
    expect(screen.getByRole("complementary", { name: "plan pane" })).toBeInTheDocument();
  });

  it("opens a never-started item's chain readable, at no less than 95%", () => {
    render(<MemoryRouter initialEntries={["/work-items/w1"]}><Workspace item={fresh()} version="1" reload={() => {}} /></MemoryRouter>);
    // jsdom has no layout, so a plain fit would floor at 30%.
    expect((document.querySelector(".canvas-world") as HTMLElement).style.transform).toContain("scale(0.95)");
  });

  // jsdom has no layout (a 0px view), so every chain is "too wide": the camera must then stand on the node that matters.
  it.each([
    ["running", { display_status: "running", current_node_id: "verification" }, "verification"],
    ["failed", { display_status: "failed", current_node_id: "verification" }, "verification"],
    ["done", { display_status: "done", current_node_id: null }, "summary"],
  ] as const)("opens a %s item's long chain at no less than 95%%, centred on the node it stands on or the last one", (_, over, id) => {
    const nodes = ["spec", "plan", "implementation", "verification", "work_brief", "local_review", "merge_request", "summary"].map((n) => ({ id: n, tasks: [], gate_after: null }));
    render(<MemoryRouter initialEntries={["/work-items/w1"]}><Workspace item={detail({ ...over, chain_definition: { template_id: "default", nodes } } as never)} version="1" reload={() => {}} /></MemoryRouter>);
    const world = document.querySelector(".canvas-world") as HTMLElement;
    const [, tx, s] = /translate\((-?[\d.]+)px.*scale\(([\d.]+)\)/.exec(world.style.transform)!;
    expect(Number(s)).toBe(0.95);
    // The view is 0px wide: the node's centre goes to x = 0, unless that would pull the chain's end past its right edge.
    const cx = layout(nodes.map((n) => ({ id: n.id, kind: "exec" as const }))).items.find((it) => it.node.id === id)!.cx;
    const W = Number(world.style.width.replace("px", ""));
    expect(Number(tx)).toBeCloseTo(Math.max(-W * 0.95 - 12, -cx * 0.95));
  });

  it("names the chain of an item filed with no chain by the chain it runs (Kraft-9d8b2.52)", () => {
    mount("/work-items/w1", { chain_template: null } as never);
    expect(screen.getByRole("complementary", { name: "default pane" })).toBeInTheDocument();
  });

  it("restores the selection and tab from a shared URL", () => {
    mount("/work-items/w1?tab=config");
    expect(screen.getByRole("tab", { name: "Config" })).toHaveAttribute("aria-selected", "true");
  });

  it("opens the document a shared ?doc= names, with the search that found it, and closing it drops both", async () => {
    stubFetch({ "GET /documents/d1": [200, { id: "d1", title: "Review notes", path: "/r/n.md", content: "# Review notes\n\nThe cache has **no size bound**." }] });
    mount("/work-items/w1?doc=d1&q=bound");
    expect(await screen.findByText("no size bound")).toBeInTheDocument();
    // The count lands after the highlight pass, a tick after the text: under load it was not there yet.
    await waitFor(() => expect(screen.getByRole("group", { name: "Search matches" })).toHaveTextContent("bound1 of 1"));
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(where()).toBe("/work-items/w1");
  });

  it("walks Escape from anywhere on the page: a document first, then the pane, then the node view back to the chain (WI-1)", async () => {
    stubFetch({ "GET /documents/d1": [200, { id: "d1", title: "Review notes", path: "/r/n.md", content: "notes" }] });
    mount("/work-items/w1/nodes/verification?sel=verification&doc=d1");
    await screen.findByText("notes");
    (document.activeElement as HTMLElement | null)?.blur();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("complementary", { name: "verification pane" })).toBeInTheDocument();
    document.body.focus();
    await userEvent.keyboard("{Escape}");
    expect(screen.getByRole("complementary", { name: "verification pane, collapsed" })).toBeInTheDocument();
    expect(where()).toMatch(/^\/work-items\/w1\/nodes\/verification/);
    await userEvent.keyboard("{Escape}");
    expect(where()).toMatch(/^\/work-items\/w1(\?|$)/);
  });

  it("leaves Escape to a text field on the page", async () => {
    mount();
    const box = document.createElement("input");
    document.body.append(box);
    box.focus();
    await userEvent.keyboard("{Escape}");
    expect(screen.getByRole("complementary", { name: "default pane" })).toBeInTheDocument();
    box.remove();
  });

  it("keeps a collapse the person chose while they pick other nodes, and the rail expands it", async () => {
    mount();
    await userEvent.click(screen.getByRole("button", { name: "Collapse pane" }));
    await userEvent.click(screen.getByRole("button", { name: "verification, node, running" }));
    expect(where()).toBe("/work-items/w1?sel=verification");
    expect(screen.getByRole("complementary", { name: "verification pane, collapsed" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Expand pane" }));
    expect(screen.getByRole("complementary", { name: "verification pane" })).toBeInTheDocument();
  });

  it("keeps the collapse when the page is left for another item and comes back (within the session)", async () => {
    const first = mount();
    await userEvent.click(screen.getByRole("button", { name: "Collapse pane" }));
    first.unmount();
    mount("/work-items/w1?sel=plan");
    expect(screen.getByRole("complementary", { name: "plan pane, collapsed" })).toBeInTheDocument();
  });

  it("opens the pane when Item settings sends it to the chain's Config", async () => {
    mount();
    await userEvent.click(screen.getByRole("button", { name: "Collapse pane" }));
    const { act } = await import("@testing-library/react");
    act(() => nav("/work-items/w1?tab=config"));
    const pane = screen.getByRole("complementary", { name: "default pane" });
    expect(within(pane).getByRole("tab", { name: "Config" })).toHaveAttribute("aria-selected", "true");
  });

  it("opens the node view by Focus, pushing the URL, and the strip's ← chain comes back", async () => {
    mount("/work-items/w1?sel=verification");
    await userEvent.click(screen.getByRole("button", { name: /Focus/ }));
    expect(where()).toBe("/work-items/w1/nodes/verification");
    expect(screen.getByRole("group", { name: "verification" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "code_review, agent task, not started" }).closest("button")!);
    expect(where()).toBe("/work-items/w1/nodes/verification?sel=verification.review.code_review");
    await userEvent.click(screen.getByRole("button", { name: "Back to the chain" }));
    expect(where()).toBe("/work-items/w1");
  });

  it("opens the node view when a step or task is picked from a node's pane on the chain, and ← chain comes back", async () => {
    mount("/work-items/w1?sel=verification");
    const pane = () => screen.getByRole("complementary", { name: /pane$/ });
    await userEvent.click(within(pane()).getByRole("button", { name: /review/ }));
    expect(where()).toBe("/work-items/w1/nodes/verification?sel=verification.review");
    expect(screen.getByRole("group", { name: "verification" })).toBeInTheDocument();
    await userEvent.click(within(pane()).getByRole("button", { name: /code_review/ }));
    expect(where()).toBe("/work-items/w1/nodes/verification?sel=verification.review.code_review");
    await userEvent.click(screen.getByRole("button", { name: "Back to the chain" }));
    expect(where()).toBe("/work-items/w1");
  });

  it("pushes one entry for a step picked on the chain, and replaces it for picks inside the node view", async () => {
    const { act } = await import("@testing-library/react");
    mount("/work-items/w1?sel=verification");
    const pane = () => screen.getByRole("complementary", { name: /pane$/ });
    await userEvent.click(within(pane()).getByRole("button", { name: /review/ }));
    await userEvent.click(within(pane()).getByRole("button", { name: /code_review/ }));
    expect(where()).toBe("/work-items/w1/nodes/verification?sel=verification.review.code_review");
    act(() => nav(-1));
    expect(where()).toBe("/work-items/w1?sel=verification");
  });

  describe("the sub-agent filter of a task's log", () => {
    const sub = { src: "agent", agent_label: "Explore codebase", agent_type: "Explore" };
    const lines = [
      { n: 1, t: null, src: "agent", text: "x", summary: "main says hi" },
      { n: 2, t: null, text: "x", summary: "↳ Explore codebase: Grep(foo)", agent: "a1", ...sub },
      { n: 3, t: null, src: "agent", text: "x", summary: "↳ Review diff: Read(a.py)", agent: "a2", agent_label: "Review diff" },
    ];
    const TASK = "/work-items/w1?sel=verification.review.code_review&tab=log";
    const ran = { worker_sessions: [{ id: "s1", work_item_id: "w1", node_id: "verification", hook_point: "verification.review.code_review", status: "done", attempt: 1, thread: 1, round: 0, created_at: "2026-09-13T09:00:00Z", started_at: "2026-09-13T09:00:00Z", exited_at: "2026-09-13T09:01:00Z", model: "claude-sonnet-4-5" } as unknown as WorkerSession] };
    const serve = () => stubFetch({ "GET /work-items/w1/sessions/s1/log": [200, { session_id: "s1", status: "done", lines }] });

    it("puts the sub-agent picked in the Log menu in the URL", async () => {
      serve();
      mount(TASK, ran);
      await userEvent.click(await screen.findByRole("button", { name: "agent: All" }));
      await userEvent.click(screen.getByRole("menuitemradio", { name: /Explore codebase/ }));
      expect(where()).toBe("/work-items/w1?sel=verification.review.code_review&tab=log&agent=a1");
      expect(screen.queryByText(/main says hi/)).toBeNull();
      await userEvent.click(screen.getByRole("button", { name: "agent: Explore codebase" }));
      await userEvent.click(screen.getByRole("menuitemradio", { name: "All" }));
      expect(where()).not.toContain("agent=");
      expect(screen.getByText(/main says hi/)).toBeInTheDocument();
    });

    it("opens a shared ?agent= with the log filtered to it", async () => {
      serve();
      mount(`${TASK}&agent=a1`, ran);
      expect(await screen.findByText(/Grep\(foo\)/)).toBeInTheDocument();
      expect(screen.queryByText(/main says hi/)).toBeNull();
      expect(screen.queryByText(/Review diff/)).toBeNull();
      expect(screen.getByRole("button", { name: "agent: Explore codebase" })).toBeInTheDocument();
    });
  });

  it("opens a node inside a group on its own view: its task on the canvas, its group in the crumbs, its next node", async () => {
    mount("/work-items/w1/nodes/slices.implementation", { chain_definition: { template_id: "default", nodes: SLICED }, current_node_id: "slices.implementation" });
    expect(screen.getByRole("group", { name: "slices.implementation" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^work, / })).toBeInTheDocument();
    const pane = screen.getByRole("complementary", { name: "slices.implementation pane" });
    expect(within(pane).getByRole("button", { name: "slices.verification" })).toBeInTheDocument();
    await userEvent.click(within(pane).getByRole("button", { name: "slices" }));
    expect(where()).toBe("/work-items/w1/nodes/slices.implementation?sel=slices");
  });

  it("draws a slice group's view: a body node's box selects it, a slice's opens its child item", async () => {
    const group = { id: "slices", phase: "slices" as const, groundwork: [1], slices: [{ key: 1, title: "Client", tasks: [2] }, { key: 2, title: "Docs", tasks: [3] }], joined: 0 };
    const children = [1, 2].map((k) => ({ id: `c${k}`, title: `t${k}`, slice_key: k, status: "active", display_status: "running", current_node_id: "verification", cost_usd: 0 }));
    mount("/work-items/w1/nodes/slices", { chain_definition: { template_id: "default", nodes: SLICED }, current_node_id: "slices", display_status: "waiting", group, children });
    const canvas = within(screen.getByRole("group", { name: "slices" }));
    expect(canvas.getAllByRole("button", { name: /, (node|slice|join), / }).map((b) => b.getAttribute("aria-label"))).toEqual(["implementation, node, done", "verification, node, done", "slice 1, slice, running", "slice 2, slice, running", "join, join, not started"]);
    expect(within(screen.getByRole("complementary", { name: "slices pane" })).getByRole("button", { name: /Docs/ })).toBeInTheDocument();
    await userEvent.click(canvas.getByRole("button", { name: /^implementation, node/ }));
    expect(where()).toBe("/work-items/w1/nodes/slices?sel=slices.implementation");
    await userEvent.dblClick(canvas.getByRole("button", { name: /^slice 2, slice/ }));
    expect(where()).toBe("/work-items/c2");
  });

  it("goes back to the chain's pane from a node's crumb", async () => {
    mount("/work-items/w1?sel=plan");
    await userEvent.click(within(screen.getByRole("complementary", { name: "plan pane" })).getByRole("button", { name: "default" }));
    expect(where()).toBe("/work-items/w1");
  });
});

// R11a-05's request to open the budget editor is this item's, and taken at once: one the
// item page never took does not open the editor on a later visit (#504 review).
describe("the chat column", () => {
  const talked = chatting({ turns: [turn()] });
  // `canvasWidth`'s stub, undone after every test, a failed one's too.
  let undo = () => {};
  afterEach(() => { undo(); undo = () => {}; });
  const chatShown = () => screen.queryByRole("region", { name: "Agent chat" });
  it.each([
    ["?chat=1", "/work-items/w1?chat=1"],
    ["a board peek's thread link", "/work-items/w1/nodes/verification?tab=thread"],
    ["the escalation's Thread tab, linked", "/work-items/w1/nodes/verification?sel=verification.escalation.escalation&tab=thread"],
  ])("opens from %s", (_n, path) => {
    mount(path, talked);
    expect(chatShown()).toBeInTheDocument();
  });

  it("stays open while the person picks nodes, folds and unfolds the pane and presses Esc", async () => {
    undo = canvasWidth(1000);
    mount("/work-items/w1", talked);
    await userEvent.click(screen.getByRole("button", { name: "Agent" }));
    await userEvent.click(screen.getByRole("button", { name: /^plan, node/ }));
    expect(where()).toBe("/work-items/w1?sel=plan&chat=1");
    // The pick unfolds the pane the chat's opening folded: over the chat, where the two don't fit.
    expect(screen.getByRole("complementary", { name: "plan pane" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Collapse pane" }));
    await userEvent.click(screen.getByRole("button", { name: "Expand pane" }));
    await userEvent.keyboard("{Escape}");
    expect(where()).toContain("chat=1");
    expect(chatShown()).toBeInTheDocument();
  });

  it("offers an Agent entry once the item has a thread, and closing the chat brings it back", async () => {
    const { container } = mount("/work-items/w1", talked);
    // Room for the conversation only while it is open (item.css: a 560 px floor, the page scrolling instead).
    const roomy = () => container.querySelector(".item-canvas")!.classList.contains("is-chatting");
    expect(chatShown()).toBeNull();
    expect(roomy()).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Agent" }));
    expect(where()).toBe("/work-items/w1?chat=1");
    expect(chatShown()).toBeInTheDocument();
    expect(roomy()).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: "Close the chat" }));
    expect(where()).toBe("/work-items/w1");
    expect(screen.getByRole("button", { name: "Agent" })).toBeInTheDocument();
    expect(roomy()).toBe(false);
  });

  it.each([
    ["before the first message: none", chatting(), false],
    ["after a first message that was refused, with no turn: one", chatting({ state: "refused", records: [record()] }), true],
  ])("Agent entry %s", (_n, over, shown) => {
    mount("/work-items/w1", over);
    expect(screen.queryByRole("button", { name: "Agent" }) !== null).toBe(shown);
  });

  it("opens from the escalation task's Thread tab", async () => {
    const esc = { id: "e1", node_id: "verification", hook_point: "verification.escalation", status: "done", attempt: 1, thread: 1, created_at: "2026-09-13T09:00:00Z", started_at: "2026-09-13T09:00:00Z" } as unknown as WorkerSession;
    undo = canvasWidth(1000);
    mount("/work-items/w1/nodes/verification?sel=verification.escalation.escalation&tab=log", { ...talked, worker_sessions: [esc] });
    expect(chatShown()).toBeNull();
    await userEvent.click(screen.getByRole("tab", { name: "Thread" }));
    expect(chatShown()).toBeInTheDocument();
    // At 1000 px the chat (380) and the pane (380) leave the graph under 360: the pane folds to its rail.
    expect(screen.getByRole("complementary", { name: /pane, collapsed$/ })).toBeInTheDocument();
  });

  // Both 380 px wide by default, the chat and the pane fit beside the graph's 360 from 1120 px.
  describe("opening it gives it the room, measured", () => {
    const folded = () => screen.queryByRole("complementary", { name: /pane, collapsed$/ }) !== null;
    it("lets the chat widen until the graph keeps 360 px beside the pane's rail", () => {
      undo = canvasWidth(1400);
      mount("/work-items/w1?chat=1", talked);
      expect(screen.getByRole("separator", { name: "Resize the chat" })).toHaveAttribute("aria-valuemax", String(1400 - 360 - 40));
    });

    it.each([
      ["folds the pane where the two don't fit", 1000, true],
      ["keeps the pane open where both fit", 1400, false],
    ])("from the URL on load: %s", (_n, w, folds) => {
      undo = canvasWidth(w);
      mount("/work-items/w1?sel=plan&chat=1", talked);
      expect(chatShown()).toBeInTheDocument();
      expect(folded()).toBe(folds);
    });

    const esc = { id: "e1", node_id: "verification", hook_point: "verification.escalation", status: "done", attempt: 1, thread: 1, created_at: "2026-09-13T09:00:00Z", started_at: "2026-09-13T09:00:00Z" } as unknown as WorkerSession;
    it.each([
      ["a stop's Talk to the agent", "/work-items/w1?sel=plan&chat=1", async () => act(() => askChat())],
      ["the escalation's Thread tab", "/work-items/w1/nodes/verification?sel=verification.escalation.escalation&tab=log&chat=1", () => userEvent.click(screen.getByRole("tab", { name: "Thread" }))],
    ])("folds the pane picked open over it again on %s, though the chat was already open", async (_n, path, reopen) => {
      undo = canvasWidth(1000);
      mount(path, { ...talked, worker_sessions: [esc] });
      expect(folded()).toBe(true);
      await userEvent.click(screen.getByRole("button", { name: "Expand pane" }));
      expect(folded()).toBe(false);
      await reopen();
      expect(chatShown()).toBeInTheDocument();
      expect(folded()).toBe(true);
    });
  });
});

describe("a request to open the budget editor", () => {
  it.each([
    ["this item's, just made, opens it", "w1", 0, true],
    ["another item's does not", "w2", 0, false],
    ["one never taken, 30 s old, does not", "w1", 30_000, false],
  ])("%s", async (_name, id, age, opens) => {
    stubFetch();
    openBudgetEditor(id, Date.now() - age);
    mount("/work-items/w1?tab=config");
    await act(async () => {});
    expect(screen.queryByRole("textbox", { name: "Budget in dollars" }) !== null).toBe(opens);
  });
});

// R11b-04: a node waiting on CI or the provider, and one stopped at its cap, were called "running".
describe("a node the run stands on but does not run", () => {
  const stop = (kind: string, more = {}) => ({ kind, node: "verification", task: null, resume_at: null, reason: null, ...more }) as never;
  it.each([
    ["waiting on CI", { status: "waiting", display_status: "waiting", stop: stop("wait") }, /^exec node · waiting on CI/],
    ["rate limited", { status: "rate_limited", display_status: "waiting", stop: stop("rate_limit") }, /^exec node · waiting · rate limit/],
    ["stopped at its budget cap", { status: "needs_human", display_status: "needs_you", stop: stop("budget", { scope: "work_item" }) }, /^exec node · stopped at the cap$/],
  ] as const)("%s says so in the pane", (_name, over, sub) => {
    stubFetch();
    mount("/work-items/w1?sel=verification", over as never);
    expect(within(screen.getByRole("complementary", { name: "verification pane" })).getByText(sub)).toBeInTheDocument();
  });
});

// R10a-06: a running node read "running 0s" for up to 30 s, the clock ticking every 30 s.
describe("the item page's clock", () => {
  const running = { id: "s1", node_id: "verification", hook_point: "verification.review.code_review", status: "running", attempt: 1, round: 0, thread: 1, created_at: "2026-09-13T09:59:57Z", started_at: "2026-09-13T09:59:57Z", exited_at: null, model: "m", tokens_in: 1, tokens_out: 1, cost_usd: 0, wall_ms: null } as unknown as WorkerSession;
  afterEach(() => vi.useRealTimers());

  it("counts a running node's time every second", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] });
    vi.setSystemTime(Date.parse("2026-09-13T10:00:00Z"));
    render(
      <MemoryRouter initialEntries={["/work-items/w1/nodes/verification"]}>
        <Routes><Route path="/work-items/:id/nodes/:node" element={<Workspace item={detail({ worker_sessions: [running] })} version="1" reload={() => {}} />} /></Routes>
      </MemoryRouter>,
    );
    const pane = screen.getByRole("complementary", { name: "verification pane" });
    expect(within(pane).getByText(/exec node · running 3s/)).toBeInTheDocument();
    await act(async () => void vi.advanceTimersByTime(5_000));
    expect(within(pane).getByText(/exec node · running 8s/)).toBeInTheDocument();
  });
});

describe("the time bar", () => {
  const at = (min: number) => new Date(2026, 9, 24, 0, min).toISOString();
  const frames = [frame(1, at(0), { display_status: "running", current_node_id: "plan" }), frame(2, at(30), { type: "paused", display_status: "paused", status: "paused", current_node_id: "plan" }), frame(3, at(90), { current_node_id: "verification", display_status: "running" })];
  const timeline = timelineOf(frames, { visits: [{ node_id: "plan", number: 1, of: 1, send_back: false, open: false, ...span(at(0), at(30), 1, 2), segments: [{ kind: "working", ...span(at(0), at(30), 1, 2) }], marks: [], idle: [] }, { node_id: "verification", number: 1, of: 1, send_back: false, open: true, ...span(at(90), null, 3, null), segments: [{ kind: "working", ...span(at(90), null, 3, null) }], marks: [], idle: [] }] });
  const route = { "GET /work-items/w1/timeline": [200, timeline] as [number, unknown] };
  beforeEach(() => { stubFetch(route); });

  it("draws the bar under the canvas in the chain view and in a node view", async () => {
    mount("/work-items/w1");
    expect(await screen.findByRole("slider", { name: "Time bar" })).toBeInTheDocument();
    cleanup();
    mount("/work-items/w1/nodes/verification");
    // Something only the node view renders (the strip's way back to the chain), and the bar beside it.
    await screen.findByRole("button", { name: /chain/ });
    expect(await screen.findByRole("slider", { name: "Time bar" })).toBeInTheDocument();
  });

  it("writes the moment into the address when the bar settles and Back to now takes it out", async () => {
    mount("/work-items/w1");
    const bar = await screen.findByRole("slider", { name: "Time bar" });
    bar.focus();
    await userEvent.keyboard("{Home}");
    expect(where()).toBe("/work-items/w1?at=1");
    await userEvent.keyboard("{ArrowRight}");
    expect(where()).toBe("/work-items/w1?at=2");
    // Replace: Back has nothing earlier in this history to go to.
    await act(async () => { await nav(-1); });
    expect(where()).toBe("/work-items/w1?at=2");
    await userEvent.click(screen.getByRole("button", { name: "Back to now" }));
    expect(where()).toBe("/work-items/w1");
  });

  it("opens a shared ?at= on that moment and the browser Back to a link without it returns to now", async () => {
    mount("/work-items/w1?at=2");
    expect(await screen.findByRole("button", { name: "Back to now" })).toBeInTheDocument();
    expect(screen.getByRole("slider", { name: "Time bar" })).toHaveAttribute("aria-valuenow", "2");
    await act(async () => { await nav("/work-items/w1"); });
    await waitFor(() => expect(screen.queryByRole("button", { name: "Back to now" })).toBeNull());
  });

  it("reads an ?at= on the newest event as now and takes it out of the address", async () => {
    mount("/work-items/w1?at=3");
    await screen.findByRole("slider", { name: "Time bar" });
    await waitFor(() => expect(where()).toBe("/work-items/w1"));
    expect(screen.queryByRole("button", { name: "Back to now" })).toBeNull();
  });

  it("keeps the moment when a node is clicked and when Escape walks back", async () => {
    mount("/work-items/w1?at=2&sel=plan");
    await screen.findByRole("button", { name: "Back to now" });
    await userEvent.click(screen.getByRole("button", { name: /^verification, node/ }));
    expect(where()).toContain("at=2");
    await userEvent.keyboard("{Escape}");
    expect(where()).toContain("at=2");
    expect(screen.getByRole("button", { name: "Back to now" })).toBeInTheDocument();
  });

  it("shows Loading… until an ?at= link's timeline is read and then opens the node as it was", async () => {
    // `retired` is in the moment's chain and not in today's: a read against today's chain would drop it.
    const then = timelineOf([frame(1, at(0), { current_node_id: "plan", chain: { template_id: "default", nodes: [...V1, { ...V1[0], id: "retired" }] } }), frame(2, at(90))], { visits: [] });
    const held = holdFetch(/\/work-items\/w1\/timeline$/);
    mount("/work-items/w1/nodes/retired?at=1");
    expect(await screen.findByText("Loading…")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Chain" })).toBeNull();
    await waitFor(() => expect(held).toHaveLength(1));
    await act(async () => { held[0](then); });
    expect(await screen.findByRole("group", { name: "retired" })).toBeInTheDocument();
    expect(where()).toBe("/work-items/w1/nodes/retired?at=1");
    expect(screen.queryByText(/did not exist/)).toBeNull();
  });

  it("a drag that ends at now takes the moment out of the address once", async () => {
    const own = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "clientWidth") ?? Object.getOwnPropertyDescriptor(Element.prototype, "clientWidth")!;
    const spy = vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(function (this: HTMLElement) { return this.classList.contains("timebar-track") ? 600 : (own.get!.call(this) as number); });
    onTestFinished(() => spy.mockRestore());
    // An ended item: its bar ends at its last event, so the right end is the newest frame.
    mount("/work-items/w1?at=2", { display_status: "done" });
    const bar = await screen.findByRole("slider", { name: "Time bar" });
    await screen.findByRole("button", { name: "Back to now" });
    bar.getBoundingClientRect = () => ({ left: 0, top: 0, width: 600, height: 20, right: 600, bottom: 20, x: 0, y: 0, toJSON() {} });
    const before = trail.length;
    fireEvent.pointerDown(bar, { clientX: 600, pointerId: 1 });
    fireEvent.pointerUp(bar, { clientX: 600, pointerId: 1 });
    await waitFor(() => expect(where()).toBe("/work-items/w1"));
    expect(trail.slice(before)).toEqual(["/work-items/w1"]);
  });

  it("keeps the last key's moment when several keys come at once", async () => {
    // jsdom batches the router's updates, so this does not reproduce the lag itself (`echoOf`'s rows in follow.test.ts pin the
    // rule); it guards the wiring: the bar and the address end on the same, last moment.
    mount("/work-items/w1");
    (await screen.findByRole("slider", { name: "Time bar" })).focus();
    await userEvent.keyboard("{Home}{ArrowRight}");
    expect(where()).toBe("/work-items/w1?at=2");
    expect(screen.getByRole("slider", { name: "Time bar" })).toHaveAttribute("aria-valuenow", "2");
  });

  it("moving the bar draws the item as it stood: the node it was on and its status; Back to now returns", async () => {
    // Frame 1 is paused on `plan`; today the item runs `verification`: only the frame's own status draws "paused".
    stubFetch({ "GET /work-items/w1/timeline": [200, timelineOf([frame(1, at(0), { display_status: "paused", status: "paused", current_node_id: "plan" }), frame(2, at(90), { current_node_id: "verification", display_status: "running" })], { visits: timeline.visits })] });
    mount("/work-items/w1", { current_node_id: "verification", display_status: "running" });
    const bar = await screen.findByRole("slider", { name: "Time bar" });
    const drawn = () => screen.getAllByRole("button", { name: /^(plan|verification), node/ }).map((b) => b.getAttribute("aria-label")).join(" | ");
    const now = drawn();
    bar.focus();
    await userEvent.keyboard("{Home}");
    expect(screen.getByRole("button", { name: "Back to now" })).toBeInTheDocument();
    // The same bar element: moving it did not remount the canvas (the slider is read again, not kept stale).
    expect(screen.getByRole("slider", { name: "Time bar" })).toBe(bar);
    expect(bar).toHaveAttribute("aria-valuenow", "1");
    // At frame 1 the item stood on `plan` and `verification` had not started. The node it stood on, and the status the frame had (paused), not today's running: the title's two claims.
    expect(now).toBe("plan, node, done | verification, node, running");
    expect(drawn()).toBe("plan, node, paused | verification, node, not started");
    await userEvent.click(screen.getByRole("button", { name: "Back to now" }));
    expect(screen.queryByRole("button", { name: "Back to now" })).toBeNull();
    expect(bar).toHaveAttribute("aria-valuenow", "2");
    expect(drawn()).toBe(now);
  });

  describe("in a node view", () => {
    const frames = [
      frame(1, at(0), { current_node_id: "plan", active_node_id: "plan" }),
      frame(2, at(30), { type: "gate_requested", current_node_id: "plan_approval", active_node_id: "plan_approval", display_status: "needs_you", pending_gate: "plan_approval" }),
      frame(3, at(90), { current_node_id: "verification", active_node_id: "verification" }),
      frame(4, at(150), { current_node_id: "merge_request", active_node_id: "merge_request" }),
    ];
    const v = (node_id: string, a: number, b: number | null, sa: number, sb: number | null) => ({ node_id, number: 1, of: 1, send_back: false, open: b == null, ...span(at(a), b == null ? null : at(b), sa, sb), segments: [{ kind: "working" as const, ...span(at(a), b == null ? null : at(b), sa, sb) }], marks: [], idle: [] });
    const tl = timelineOf(frames, { visits: [v("plan", 0, 30, 1, 2), v("plan_approval", 30, 90, 2, 3), v("verification", 90, 150, 3, 4), v("merge_request", 150, null, 4, null)], quiet: [] });
    beforeEach(() => { stubFetch({ "GET /work-items/w1/timeline": [200, tl] }); });
    const slider = () => screen.getByRole("slider", { name: "Time bar" });
    // Past one animation frame, so a focus hand-off that fires late has fired.
    const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 50)); });
    const widths = () => {
      const own = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "clientWidth") ?? Object.getOwnPropertyDescriptor(Element.prototype, "clientWidth")!;
      const spy = vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(function (this: HTMLElement) { return this.classList.contains("timebar-track") ? 600 : (own.get!.call(this) as number); });
      onTestFinished(() => spy.mockRestore());
    };

    it.each([
      ["a node that ran", "{Home}", "/work-items/w1/nodes/plan?at=1"],
      ["a gate waiting for you: the gate's own view", "{Home}{ArrowRight}", "/work-items/w1/nodes/plan_approval?at=2"],
      ["the next node", "{Home}{ArrowRight}{ArrowRight}", "/work-items/w1/nodes/verification?at=3"],
    ])("moving the bar to %s switches the focused node and replaces history", async (_id, keys, want) => {
      mount("/work-items/w1/nodes/verification", { current_node_id: "merge_request" });
      (await screen.findByRole("slider", { name: "Time bar" })).focus();
      await userEvent.keyboard(keys);
      expect(where()).toBe(want);
      await act(async () => { await nav(-1); });
      expect(where()).toBe(want);
    });

    it("keeps focus on the slider across keys that cross a node and says which node it followed", async () => {
      mount("/work-items/w1/nodes/verification", { current_node_id: "merge_request" });
      (await screen.findByRole("slider", { name: "Time bar" })).focus();
      for (const key of ["{Home}", "{ArrowRight}", "{ArrowRight}"]) {
        await userEvent.keyboard(key);
        await flush();
        // The next arrow must reach the bar, not the canvas the page just swapped.
        expect(document.activeElement).toBe(slider());
      }
      expect(where()).toBe("/work-items/w1/nodes/verification?at=3");
      expect(screen.getByText("Showing verification")).toHaveAttribute("role", "status");
    });

    it("does not follow on each pixel of a drag and only when the pointer is released", async () => {
      widths();
      // An ended item: its bar ends at its last event, so the 150 minutes of frames span the 600 px. A running one ends at now
      // (days later) and would squeeze them to a few pixels, where clientX 10-40 lands in merge_request.
      mount("/work-items/w1/nodes/verification", { display_status: "done", current_node_id: "merge_request" });
      const bar = await screen.findByRole("slider", { name: "Time bar" });
      await within(bar).findByText("plan");
      bar.getBoundingClientRect = () => ({ left: 0, top: 0, width: 600, height: 20, right: 600, bottom: 20, x: 0, y: 0, toJSON() {} });
      fireEvent.pointerDown(bar, { clientX: 10, pointerId: 1 });
      fireEvent.pointerMove(bar, { clientX: 40, pointerId: 1, buttons: 1 });
      expect(where()).toBe("/work-items/w1/nodes/verification");
      fireEvent.pointerUp(bar, { clientX: 40, pointerId: 1 });
      expect(where()).toMatch(/^\/work-items\/w1\/nodes\/plan\?at=\d+$/);
    });

    it("stays on the last node through a stretch where nothing ran", async () => {
      stubFetch({ "GET /work-items/w1/timeline": [200, { ...tl, frames: [...frames.slice(0, 2), frame(3, at(95), { type: "paused", status: "paused", display_status: "paused", current_node_id: "plan_approval" }), frames[3]], visits: [v("plan", 0, 30, 1, 2), v("plan_approval", 30, 90, 2, 3)], quiet: [{ kind: "paused", ...span(at(90), at(150), 3, 4), seconds: 3600 }] }] });
      mount("/work-items/w1/nodes/plan", { current_node_id: "merge_request" });
      (await screen.findByRole("slider", { name: "Time bar" })).focus();
      await userEvent.keyboard("{Home}{ArrowRight}{ArrowRight}");
      expect(where()).toBe("/work-items/w1/nodes/plan_approval?at=3");
    });

    it("opens the node a click picked at the same moment and the next move follows the active node again", async () => {
      mount("/work-items/w1/nodes/plan?at=1", { current_node_id: "merge_request" });
      await screen.findByRole("button", { name: "Back to now" });
      // A real click on the strip above the canvas: `dispatch` pushes the node and must keep the moment.
      await userEvent.click(within(screen.getByRole("group", { name: "Chain" })).getByRole("button", { name: /^verification,/ }));
      expect(where()).toBe("/work-items/w1/nodes/verification?at=1");
      slider().focus();
      await userEvent.keyboard("{ArrowRight}");
      expect(where()).toBe("/work-items/w1/nodes/plan_approval?at=2");
    });

    it("lands Back to now on the node active now", async () => {
      mount("/work-items/w1/nodes/plan?at=1", { current_node_id: "merge_request" });
      await userEvent.click(await screen.findByRole("button", { name: "Back to now" }));
      expect(where()).toBe("/work-items/w1/nodes/merge_request");
    });

    it("lands Back to now on the node the item is on and not the one its held timeline ended on", async () => {
      // The bar keeps the timeline it had when the person first moved it: here it ends on verification (frame 3), while the
      // item itself has moved on to merge_request.
      stubFetch({ "GET /work-items/w1/timeline": [200, timelineOf(frames.slice(0, 3), { visits: [v("plan", 0, 30, 1, 2), v("plan_approval", 30, 90, 2, 3), v("verification", 90, null, 3, null)], quiet: [] })] });
      mount("/work-items/w1/nodes/plan?at=1", { current_node_id: "merge_request" });
      await userEvent.click(await screen.findByRole("button", { name: "Back to now" }));
      expect(where()).toBe("/work-items/w1/nodes/merge_request");
    });

    it("opens the chain view with a note when ?at= names a node the chain did not have then", async () => {
      stubFetch({ "GET /work-items/w1/timeline": [200, timelineOf([frame(1, at(0), { current_node_id: "plan", chain: { template_id: "default", nodes: V1.slice(0, 2) } }), frame(2, at(90))], { visits: [v("plan", 0, null, 1, null)] })] });
      mount("/work-items/w1/nodes/verification?at=1");
      expect(await screen.findByText("verification did not exist at this moment, so this is the chain.")).toBeInTheDocument();
      expect(screen.queryByRole("group", { name: "Chain" })).toBeNull();
    });

    it("drops the pinned attempt when the bar moves and shows the moment's own", async () => {
      stubFetch({ "GET /work-items/w1/timeline": [200, timelineOf([frame(1, at(0), { current_node_id: "plan" }), frame(2, at(10), { current_node_id: "plan" }), frame(3, at(20), { current_node_id: "plan" })], { visits: [v("plan", 0, null, 1, null)] })] });
      mount("/work-items/w1/nodes/plan?at=1&attempt=1", { current_node_id: "plan" });
      await screen.findByRole("button", { name: "Back to now" });
      slider().focus();
      await userEvent.keyboard("{ArrowRight}");
      expect(where()).toBe("/work-items/w1/nodes/plan?at=2");
    });

    it("does not pin an attempt a link names onto the moment: the moment's newest attempt shows", async () => {
      const run = (id: string, attempt: number) => ({ id, work_item_id: "w1", node_id: "plan", hook_point: "plan.write.plan", status: "done", attempt, thread: 1, round: 0, pass: 1, created_at: at(attempt), started_at: at(attempt), wall_ms: 1000 });
      const both = [run("a1", 1), run("a2", 2)] as never;
      stubFetch({ "GET /work-items/w1/timeline": [200, timelineOf([frame(1, at(0), { current_node_id: "plan" }), frame(2, at(10), { current_node_id: "plan", worker_sessions: both }), frame(3, at(20), { current_node_id: "verification" })], { visits: [v("plan", 0, 20, 1, 3)] })] });
      mount("/work-items/w1/nodes/plan?sel=plan.write.plan&at=2&attempt=1", { current_node_id: "verification", worker_sessions: both });
      await screen.findByRole("button", { name: "Back to now" });
      // The link pinned attempt 1; at a past moment the frame has two and the pane is on the newest, as the pickers are.
      expect(await screen.findByText(/attempt 2 of 2/)).toBeInTheDocument();
      expect(screen.queryByText(/attempt 1 of 2/)).toBeNull();
    });

    it("keeps an attempt picked by hand at the moment and drops it when the bar moves on", async () => {
      const run = (id: string, attempt: number) => ({ id, work_item_id: "w1", node_id: "plan", hook_point: "plan.write.plan", status: "done", attempt, thread: 1, round: 0, pass: 1, created_at: at(attempt), started_at: at(attempt), wall_ms: 1000 });
      const both = [run("a1", 1), run("a2", 2)] as never;
      stubFetch({ "GET /work-items/w1/timeline": [200, timelineOf([frame(1, at(0), { current_node_id: "plan" }), frame(2, at(10), { current_node_id: "plan", worker_sessions: both }), frame(3, at(20), { current_node_id: "plan", worker_sessions: both }), frame(4, at(30), { current_node_id: "verification" })], { visits: [v("plan", 0, 30, 1, 4)] })] });
      mount("/work-items/w1/nodes/plan?sel=plan.write.plan&at=2", { current_node_id: "verification", worker_sessions: both });
      await userEvent.click(await screen.findByRole("button", { name: /^attempt 2 of 2/ }));
      await userEvent.click(screen.getByRole("menuitemradio", { name: /^Attempt 1/ }));
      // The pick is the person's, made at this moment: it stands, and the address names it.
      expect(await screen.findByRole("button", { name: /^attempt 1 of 2/ })).toBeInTheDocument();
      expect(where()).toContain("attempt=1");
      // Another moment has its own newest attempt.
      slider().focus();
      await userEvent.keyboard("{ArrowRight}");
      expect(await screen.findByRole("button", { name: /^attempt 2 of 2/ })).toBeInTheDocument();
    });

    describe("the pickers", () => {
      const looped = { template_id: "default", nodes: V1.map((n) => (n.id === "verification" ? { ...n, fix_loop: "verification.fix_loop" } : n)) };
      const pass = (n: number) => Array.from({ length: n }, (_, i) => ({ pass: i + 1, ...(i ? { reason: "reject" as const, gate: "plan_approval" } : {}) }));
      const sess = (id: string, round: number, min: number, pass_: number) => ({ id, work_item_id: "w1", node_id: "verification", hook_point: "verification.checks.lint", status: "done", attempt: 1, thread: 1, round, pass: pass_, created_at: at(min), started_at: at(min), wall_ms: 60_000 });
      const pf = [
        frame(1, at(0), { chain: looped as never, current_node_id: "verification", active_node_id: "verification", worker_sessions: [sess("a", 0, 1, 1)] as never }),
        frame(2, at(40), { chain: looped as never, current_node_id: "verification", active_node_id: "verification", node_passes: { verification: pass(2) }, worker_sessions: [sess("b", 0, 41, 2)] as never }),
        frame(3, at(80), { chain: looped as never, current_node_id: "verification", active_node_id: "verification", node_passes: { verification: pass(2) }, worker_sessions: [sess("c", 1, 81, 2)] as never }),
        frame(4, at(120), { chain: looped as never, current_node_id: "merge_request", active_node_id: "merge_request", node_passes: { verification: pass(2) } }),
      ];
      const mk = (session_id: string, hook_point: string, round: number, a: number, b: number, sa: number, sb: number) => ({ session_id, node_id: "verification", hook_point, round, attempt: 1, status: "done", ...span(at(a), at(b), sa, sb) });
      const ptl = timelineOf(pf, { visits: [{ node_id: "verification", number: 1, of: 1, send_back: false, open: false, ...span(at(0), at(120), 1, 4), segments: [{ kind: "working", ...span(at(0), at(120), 1, 4) }], marks: [mk("a", "verification.checks.lint", 0, 1, 2, 1, 1), mk("b", "verification.checks.lint", 0, 41, 42, 2, 2), mk("r", "verification.fix_loop.repair", 1, 60, 70, 3, 3), mk("c", "verification.checks.lint", 1, 81, 82, 3, 3)], idle: [] }, { node_id: "merge_request", number: 1, of: 1, send_back: false, open: true, ...span(at(120), null, 4, null), segments: [], marks: [], idle: [] }] });
      const today = { current_node_id: "merge_request", node_passes: { verification: pass(2) } as never };
      // `mount` returns before the timeline is read: the picks only move the bar once the page is looking, so wait for it first.
      const looking = () => screen.findByRole("button", { name: "Back to now" });
      beforeEach(() => { stubFetch({ "GET /work-items/w1/timeline": [200, ptl] }); });

      it("shows the pass and round of the moment and ignores the URL's and hides latest ↩", async () => {
        mount("/work-items/w1/nodes/verification?at=3&pass=1&round=1", today);
        await looking();
        expect(await screen.findByRole("button", { name: /^pass 2 of 2/ })).toBeInTheDocument();
        expect(screen.queryByRole("button", { name: "latest ↩" })).toBeNull();
      });
      it("moves the bar to the start of the pass a hand picks and rewrites the address in one replace", async () => {
        mount("/work-items/w1/nodes/verification?at=3", today);
        await looking();
        await userEvent.click(await screen.findByRole("button", { name: /^pass 2 of 2/ }));
        await userEvent.click(screen.getByRole("menuitemradio", { name: /^Pass 1/ }));
        expect(where()).toBe("/work-items/w1/nodes/verification?at=1");
        expect(slider()).toHaveAttribute("aria-valuenow", "1");
        await act(async () => { await nav(-1); });
        expect(where()).toBe("/work-items/w1/nodes/verification?at=1");
      });
      it("moves the bar to the start of the round a hand picks", async () => {
        mount("/work-items/w1/nodes/verification?at=3", today);
        await looking();
        await userEvent.click(await screen.findByRole("button", { name: /^round 2/ }));
        await userEvent.click(screen.getByRole("menuitemradio", { name: /^Round 1/ }));
        // Round 1 of pass 2 starts with the pass: frame 2, and the address carries the pass above the first.
        expect(where()).toBe("/work-items/w1/nodes/verification?pass=2&at=2");
      });
      it("leaves the bar where it is when the newest row of the round picker is clicked", async () => {
        mount("/work-items/w1/nodes/verification?at=3", today);
        await looking();
        await userEvent.click(await screen.findByRole("button", { name: /^round 2/ }));
        await userEvent.click(screen.getByRole("menuitemradio", { name: /^Round 2/ }));
        expect(where()).toBe("/work-items/w1/nodes/verification?at=3");
        expect(slider()).toHaveAttribute("aria-valuenow", "3");
      });
      it("leaves the bar where it is when a run the timeline never started is picked", async () => {
        // The frames list two passes, and the timeline holds no visit of the node: there is no first frame of pass 1 to go to.
        stubFetch({ "GET /work-items/w1/timeline": [200, timelineOf(pf, { visits: [] })] });
        // A handler that finds no run must stop there: an error thrown in it reaches the window.
        const thrown: string[] = [];
        const onError = (e: ErrorEvent) => { thrown.push(e.message); e.preventDefault(); };
        window.addEventListener("error", onError);
        onTestFinished(() => window.removeEventListener("error", onError));
        mount("/work-items/w1/nodes/verification?at=3", today);
        await looking();
        await userEvent.click(await screen.findByRole("button", { name: /^pass 2 of 2/ }));
        await userEvent.click(screen.getByRole("menuitemradio", { name: /^Pass 1/ }));
        expect(thrown).toEqual([]);
        expect(where()).toBe("/work-items/w1/nodes/verification?at=3");
        expect(slider()).toHaveAttribute("aria-valuenow", "3");
      });
      describe("a gate's rounds", () => {
        const done = (n: number, outcome: string, over = {}) => ({ n, requested_at: at(n * 10), ended_at: outcome === "pending" ? null : at(n * 10 + 5), outcome, by: "human", note: null, sent_to: null, verdict: null, reopened: false, reviewer: null, review: null, threads: { total: 0, open: 0, by_label: { must_fix: 0, question: 0, nit: 0 } }, first_threads: [], ...over });
        const gf = [
          frame(1, at(0), { current_node_id: "plan_approval", pending_gate: "plan_approval", gate_rounds: { plan_approval: [done(1, "pending")] } as never }),
          frame(2, at(15), { current_node_id: "plan_approval", pending_gate: "plan_approval", gate_rounds: { plan_approval: [done(1, "rejected", { sent_to: "plan" }), done(2, "pending")] } as never }),
          frame(3, at(40), { current_node_id: "merge_request" }),
        ];
        const gtoday = { current_node_id: "merge_request", gate_rounds: { plan_approval: [done(1, "rejected", { sent_to: "plan" }), done(2, "approved")] } as never };
        beforeEach(() => { stubFetch({ "GET /work-items/w1/timeline": [200, timelineOf(gf, { visits: [v("plan_approval", 0, 40, 1, 3)] })], "GET /work-items/w1/threads": [200, []] }); });
        it("moves the bar to the first frame that lists the round picked", async () => {
          mount("/work-items/w1/nodes/plan_approval?at=2", gtoday);
          await looking();
          await userEvent.click(await screen.findByRole("button", { name: /^round 2/ }));
          await userEvent.click(screen.getByRole("menuitemradio", { name: /^Round 1/ }));
          expect(slider()).toHaveAttribute("aria-valuenow", "1");
          expect(where()).toBe("/work-items/w1/nodes/plan_approval?at=1");
        });
        it("leaves the bar where it is when the newest row is clicked", async () => {
          mount("/work-items/w1/nodes/plan_approval?at=2", gtoday);
          await looking();
          await userEvent.click(await screen.findByRole("button", { name: /^round 2/ }));
          await userEvent.click(screen.getByRole("menuitemradio", { name: /^Round 2/ }));
          expect(where()).toBe("/work-items/w1/nodes/plan_approval?at=2");
          expect(slider()).toHaveAttribute("aria-valuenow", "2");
        });
      });
      it("leaves the bar where it is when the newest row of a picker is clicked", async () => {
        mount("/work-items/w1/nodes/verification?at=3", today);
        await looking();
        await userEvent.click(await screen.findByRole("button", { name: /^pass 2 of 2/ }));
        await userEvent.click(screen.getByRole("menuitemradio", { name: /^Pass 2/ }));
        expect(where()).toBe("/work-items/w1/nodes/verification?at=3");
        expect(slider()).toHaveAttribute("aria-valuenow", "3");
      });
    });

    it("does not leave a moment the address once showed to be mistaken for an echo when only the node changed", async () => {
      widths();
      mount("/work-items/w1/nodes/plan?at=1", { display_status: "done", current_node_id: "merge_request" });
      const bar = await screen.findByRole("slider", { name: "Time bar" });
      await screen.findByRole("button", { name: "Back to now" });
      bar.getBoundingClientRect = () => ({ left: 0, top: 0, width: 600, height: 20, right: 600, bottom: 20, x: 0, y: 0, toJSON() {} });
      // Another node, opened at the same moment; releasing the bar on the same frame swaps the node back and leaves `at` as it is.
      await userEvent.click(within(screen.getByRole("group", { name: "Chain" })).getByRole("button", { name: /^verification,/ }));
      fireEvent.pointerDown(bar, { clientX: 2, pointerId: 1 });
      fireEvent.pointerUp(bar, { clientX: 2, pointerId: 1 });
      await waitFor(() => expect(where()).toBe("/work-items/w1/nodes/plan?at=1"));
      await act(async () => { await nav("/work-items/w1/nodes/plan?at=2"); });
      await waitFor(() => expect(slider()).toHaveAttribute("aria-valuenow", "2"));
      // A later Back to the link with `at=1` is the person's, not an echo of what the bar wrote: the moment returns to it.
      await act(async () => { await nav("/work-items/w1/nodes/plan?at=1"); });
      await waitFor(() => expect(slider()).toHaveAttribute("aria-valuenow", "1"));
    });

    it.each(["{End}", "{ArrowRight}"])("leaves a node view the person opened alone when %s is pressed at the present", async (key) => {
      // On a node the item is not on, with a pass picked by hand: going "back to now" at the present would jump to the active node.
      mount("/work-items/w1/nodes/plan?pass=2", { current_node_id: "merge_request" });
      (await screen.findByRole("slider", { name: "Time bar" })).focus();
      const before = trail.length;
      await userEvent.keyboard(key);
      await flush();
      expect(where()).toBe("/work-items/w1/nodes/plan?pass=2");
      expect(trail.slice(before)).toEqual([]);
      expect(screen.queryByRole("button", { name: "Back to now" })).toBeNull();
    });

    it("says a node again when the bar follows it a second time after the person went to another by hand", async () => {
      mount("/work-items/w1/nodes/verification", { current_node_id: "merge_request" });
      (await screen.findByRole("slider", { name: "Time bar" })).focus();
      await userEvent.keyboard("{Home}");
      expect(screen.getByText("Showing plan")).toHaveAttribute("role", "status");
      // The person opens another node themselves: what was said of the bar's move is over.
      await userEvent.click(within(screen.getByRole("group", { name: "Chain" })).getByRole("button", { name: /^verification,/ }));
      expect(screen.queryByText("Showing plan")).toBeNull();
      slider().focus();
      await userEvent.keyboard("{Home}");
      expect(screen.getByText("Showing plan")).toBeInTheDocument();
    });

    it("keeps the body node of a slice group the person is on while the bar moves inside the group", async () => {
      const sf = [frame(1, at(0), { chain: { template_id: "default", nodes: SLICED }, current_node_id: "slices.implementation" }), frame(2, at(10), { chain: { template_id: "default", nodes: SLICED }, current_node_id: "slices.implementation" }), frame(3, at(20), { chain: { template_id: "default", nodes: SLICED }, current_node_id: "local_review" })];
      stubFetch({ "GET /work-items/w1/timeline": [200, timelineOf(sf, { visits: [v("slices.implementation", 0, 20, 1, 3)] })] });
      mount("/work-items/w1/nodes/slices.implementation?at=1", { chain_definition: { template_id: "default", nodes: SLICED }, current_node_id: "local_review" });
      await screen.findByRole("button", { name: "Back to now" });
      slider().focus();
      await userEvent.keyboard("{ArrowRight}");
      expect(where()).toBe("/work-items/w1/nodes/slices.implementation?at=2");
    });

    it("keeps the body node of a slice group the person is on when Back to now lands inside the same group", async () => {
      const sf = [frame(1, at(0), { chain: { template_id: "default", nodes: SLICED }, current_node_id: "slices.implementation" }), frame(2, at(10), { chain: { template_id: "default", nodes: SLICED }, current_node_id: "slices.verification" })];
      stubFetch({ "GET /work-items/w1/timeline": [200, timelineOf(sf, { visits: [v("slices.implementation", 0, null, 1, null)] })] });
      mount("/work-items/w1/nodes/slices.implementation?at=1", { chain_definition: { template_id: "default", nodes: SLICED }, current_node_id: "slices.verification" });
      await userEvent.click(await screen.findByRole("button", { name: "Back to now" }));
      expect(where()).toBe("/work-items/w1/nodes/slices.implementation");
    });

    it("opens the chain and not a node today's chain has lost when Back to now is pressed", async () => {
      const gone = { template_id: "default", nodes: [...V1, { ...V1[0], id: "retired" }] };
      stubFetch({ "GET /work-items/w1/timeline": [200, timelineOf([frame(1, at(0), { chain: gone as never, current_node_id: "retired" }), frame(2, at(90), { current_node_id: null })], { visits: [] })] });
      mount("/work-items/w1/nodes/retired?at=1", { current_node_id: null });
      await userEvent.click(await screen.findByRole("button", { name: "Back to now" }));
      expect(where()).toBe("/work-items/w1");
    });

    it("keeps the moment of the last move when Escape comes before the page has drawn it", async () => {
      mount("/work-items/w1/nodes/plan?at=1", { current_node_id: "merge_request" });
      await screen.findByRole("button", { name: "Back to now" });
      // One batch: the bar's key writes `at=2` and Escape reads where the page is, not the render before the key.
      await act(async () => {
        fireEvent.keyDown(slider(), { key: "ArrowRight" });
        fireEvent.keyDown(window, { key: "Escape" });
      });
      expect(where()).toContain("at=2");
    });

    it("dims the other nodes' blocks on the bar and marks the shown node's", async () => {
      mount("/work-items/w1/nodes/verification", { current_node_id: "merge_request" });
      await screen.findByRole("slider", { name: "Time bar" });
      const blocks = (cls: string) => [...document.querySelectorAll(`.tb-seg.${cls}`)].map((b) => b.getAttribute("data-node"));
      expect(blocks("is-focus")).toEqual(["verification"]);
      expect(blocks("is-dim").sort()).toEqual(["merge_request", "plan", "plan_approval"]);
    });

    describe("the focus", () => {
      const aim = async () => {
        widths();
        mount("/work-items/w1/nodes/verification", { display_status: "done", current_node_id: "merge_request" });
        const bar = await screen.findByRole("slider", { name: "Time bar" });
        bar.getBoundingClientRect = () => ({ left: 0, top: 0, width: 600, height: 20, right: 600, bottom: 20, x: 0, y: 0, toJSON() {} });
        return bar;
      };
      it("stays off the canvas when a drag released on the bar moves the node and the focus is not on the bar", async () => {
        const bar = await aim();
        fireEvent.pointerDown(bar, { clientX: 10, pointerId: 1 });
        (document.activeElement as HTMLElement | null)?.blur();
        fireEvent.pointerUp(bar, { clientX: 10, pointerId: 1 });
        await waitFor(() => expect(where()).toMatch(/^\/work-items\/w1\/nodes\/plan\?at=\d+$/));
        await flush();
        expect(document.activeElement).toBe(document.body);
      });
      it("hands the focus to the canvas when the person opens a node themselves and not once the bar has it", async () => {
        mount("/work-items/w1/nodes/verification", { current_node_id: "merge_request" });
        await screen.findByRole("slider", { name: "Time bar" });
        fireEvent.click(within(screen.getByRole("group", { name: "Chain" })).getByRole("button", { name: /^plan,/ }));
        // The bar takes the focus before the canvas's hand-off fires.
        slider().focus();
        await flush();
        expect(document.activeElement).toBe(slider());
        cleanup();
        mount("/work-items/w1/nodes/verification", { current_node_id: "merge_request" });
        await screen.findByRole("slider", { name: "Time bar" });
        fireEvent.click(within(screen.getByRole("group", { name: "Chain" })).getByRole("button", { name: /^plan,/ }));
        await flush();
        expect(document.activeElement).not.toBe(slider());
        expect(document.activeElement).not.toBe(document.body);
      });
    });
  });

  it("takes the chat out at a past moment: no column, no composer, no Agent button", async () => {
    const restore = canvasWidth(1400);
    mount("/work-items/w1?chat=1", { chat: chat({ turns: [turn()] }) });
    const bar = await screen.findByRole("slider", { name: "Time bar" });
    expect(screen.getByRole("textbox")).toBeInTheDocument();
    bar.focus();
    await userEvent.keyboard("{Home}");
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("button", { name: /^Agent$/ })).toBeNull();
    restore();
  });

  describe("the side pane's tabs at a past moment", () => {
    const run = (status: string, over = {}) => ({ id: "s1", work_item_id: "w1", node_id: "plan", hook_point: "plan.write.plan", status, attempt: 1, thread: 1, round: 0, pass: 1, created_at: at(1), started_at: at(1), wall_ms: status === "done" ? 60_000 : null, head_sha: "abcdef0123456789", ...over });
    const frames2 = [
      frame(1, at(0), { current_node_id: "plan", worker_sessions: [run("running")] as never }),
      frame(2, at(60), { current_node_id: "verification", worker_sessions: [run("done")] as never }),
    ];
    const tl2 = timelineOf(frames2, { visits: [{ node_id: "plan", number: 1, of: 1, send_back: false, open: false, ...span(at(0), at(60), 1, 2), segments: [{ kind: "working", ...span(at(0), at(60), 1, 2) }], marks: [], idle: [] }] });
    const log = { lines: [{ n: 1, t: "0:03", src: "agent", text: "read the spec", summary: "read the spec" }] };
    const live = { worker_sessions: [run("done")] as never };

    it("keeps Input and Output and Log at a past moment on the attempt the frame had with a line that it carried on", async () => {
      stubFetch({ "GET /work-items/w1/timeline": [200, tl2], "GET /work-items/w1/sessions/s1/log": [200, log] });
      mount("/work-items/w1/nodes/plan?sel=plan.write.plan&tab=log", live);
      await screen.findByText("read the spec");
      (await screen.findByRole("slider", { name: "Time bar" })).focus();
      await userEvent.keyboard("{Home}");
      expect(screen.getByRole("tab", { name: "Log" })).toHaveAttribute("aria-selected", "true");
      expect(await screen.findByText("read the spec")).toBeInTheDocument();
      expect(screen.getByText(WENT_ON)).toBeInTheDocument();
      await userEvent.click(screen.getByRole("tab", { name: "Output" }));
      expect(screen.getByText(/Still running/)).toBeInTheDocument();
      expect(screen.getByText(WENT_ON)).toBeInTheDocument();
    });
    it("says the attempt carried on when it was paused then and resumed later and not when it had finished", async () => {
      // Paused in the frame, done today: neither running nor pending in the frame, yet it did more after this moment.
      const paused = [frame(1, at(0), { current_node_id: "plan", worker_sessions: [run("paused")] as never }), frame(2, at(60), { current_node_id: "verification", worker_sessions: [run("done")] as never })];
      stubFetch({ "GET /work-items/w1/timeline": [200, timelineOf(paused, { visits: [] })], "GET /work-items/w1/sessions/s1/log": [200, log] });
      mount("/work-items/w1/nodes/plan?sel=plan.write.plan&tab=log&at=1", live);
      expect(await screen.findByText(WENT_ON)).toBeInTheDocument();
      cleanup();
      // Done in the frame and done today: nothing came after.
      stubFetch({ "GET /work-items/w1/timeline": [200, timelineOf([frame(1, at(0), { current_node_id: "verification", worker_sessions: [run("done")] as never }), frame(2, at(60))], { visits: [] })], "GET /work-items/w1/sessions/s1/log": [200, log] });
      mount("/work-items/w1/nodes/plan?sel=plan.write.plan&tab=log&at=1", live);
      await screen.findByText("read the spec");
      expect(screen.queryByText(WENT_ON)).toBeNull();
    });
    it.each(["running", "pending"])("says the attempt carried on when it was %s in the frame and is the same today", async (status) => {
      // The same status then and now says nothing of what happened between: an attempt open in the frame did more after it.
      const open = [frame(1, at(0), { current_node_id: "plan", worker_sessions: [run(status)] as never }), frame(2, at(60), { current_node_id: "verification", worker_sessions: [run(status)] as never })];
      stubFetch({ "GET /work-items/w1/timeline": [200, timelineOf(open, { visits: [] })], "GET /work-items/w1/sessions/s1/log": [200, log] });
      mount("/work-items/w1/nodes/plan?sel=plan.write.plan&tab=log&at=1", { worker_sessions: [run(status)] as never });
      expect(await screen.findByText(WENT_ON)).toBeInTheDocument();
    });
    it("says Loading… and reads no log while the bar is being dragged and then loads when it settles", async () => {
      const calls = stubFetch({ "GET /work-items/w1/timeline": [200, tl2], "GET /work-items/w1/sessions/s1/log": [200, log] });
      const own = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "clientWidth") ?? Object.getOwnPropertyDescriptor(Element.prototype, "clientWidth")!;
      const spy = vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(function (this: HTMLElement) { return this.classList.contains("timebar-track") ? 600 : (own.get!.call(this) as number); });
      onTestFinished(() => spy.mockRestore());
      mount("/work-items/w1/nodes/plan?sel=plan.write.plan&tab=log", live);
      await screen.findByText("read the spec");
      const bar = await screen.findByRole("slider", { name: "Time bar" });
      bar.getBoundingClientRect = () => ({ left: 0, top: 0, width: 600, height: 20, right: 600, bottom: 20, x: 0, y: 0, toJSON() {} });
      const reads = () => calls.filter((c) => c.path.endsWith("/log")).length;
      const before = reads();
      fireEvent.pointerDown(bar, { clientX: 5, pointerId: 1 });
      expect(screen.getByText("Loading…")).toBeInTheDocument();
      expect(screen.queryByText("read the spec")).toBeNull();
      expect(reads()).toBe(before);
      fireEvent.pointerUp(bar, { clientX: 5, pointerId: 1 });
      expect(await screen.findByText("read the spec")).toBeInTheDocument();
    });
    it("does not poll the log of an attempt that was running at that moment", async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      onTestFinished(() => { vi.useRealTimers(); });
      const calls = stubFetch({ "GET /work-items/w1/timeline": [200, tl2], "GET /work-items/w1/sessions/s1/log": [200, log] });
      mount("/work-items/w1/nodes/plan?sel=plan.write.plan&tab=log&at=1", live);
      await screen.findByText("read the spec");
      const n = calls.filter((c) => c.path.endsWith("/log")).length;
      await act(async () => { vi.advanceTimersByTime(10_000); });
      expect(calls.filter((c) => c.path.endsWith("/log")).length).toBe(n);
    });
    it("shows the task's own pane and none of today's sub-agents at a past moment", async () => {
      // A sub-agent of the session today (the stub the sub-agent rows in TaskPane.test.tsx use): at a past moment `?agent=` finds
      // none, so the task's pane stands and no sub-agent log is read.
      const calls = stubFetch({ "GET /work-items/w1/timeline": [200, tl2], "GET /work-items/w1/sessions/s1/log": [200, log], "GET /work-items/w1/sessions/s1/subagents": [200, { session_id: "s1", status: "done", subagents: [{ id: "a1", description: "Find the loader", type: "Explore", status: "done" }] }] });
      mount("/work-items/w1/nodes/plan?sel=plan.write.plan&agent=a1&at=1", { worker_sessions: [run("done", { harness: "claude-code" })] as never });
      await screen.findByRole("button", { name: "Back to now" });
      expect(screen.queryByText("Find the loader")).toBeNull();
      expect(screen.queryByText(/^sub-agent/)).toBeNull();
      expect(calls.filter((c) => /subagents/.test(c.path) && c.path.endsWith("/a1"))).toEqual([]);
    });
  });

  describe("Thread and a gate at a past moment", () => {
    const esc = (status: string) => ({ id: "e1", work_item_id: "w1", node_id: "verification", hook_point: "verification.escalation", status, attempt: 1, thread: 1, round: 0, pass: 1, created_at: at(10), started_at: at(10), wall_ms: status === "done" ? 60_000 : null });
    const ef = [
      frame(1, at(20), { current_node_id: "verification", worker_sessions: [esc("running")] as never }),
      frame(2, at(60), { current_node_id: "verification", worker_sessions: [esc("done")] as never }),
      frame(3, at(120), { current_node_id: "verification" }),
    ];
    const etl = timelineOf(ef, { visits: [] });
    const chatOf = chat({ turns: [turn({ session_id: "e1", thread: 1, turn: 1, message: "Why did lint fail?", at: at(10), answer: "A stale import." }), turn({ session_id: "e2", thread: 1, turn: 2, message: "And the second?", at: at(100), answer: "The same." }), turn({ session_id: "e3", thread: 1, turn: 3, message: "A turn with no date.", at: "", answer: "Nothing." })] });
    const URL = "/work-items/w1/nodes/verification?sel=verification.escalation.escalation&tab=thread";

    it.each([
      ["while its session still ran: the question and no answer", 1, false],
      ["once its session had ended: the question and its answer", 2, true],
    ])("shows the escalation's turns up to the moment %s", async (_id, seq, answered) => {
      stubFetch({ "GET /work-items/w1/timeline": [200, etl] });
      mount(`${URL}&at=${seq}`, { chat: chatOf, worker_sessions: [esc("done")] as never });
      expect(await screen.findByText("Why did lint fail?")).toBeInTheDocument();
      // The second turn is today's and came after the moment, the third has no date: without the date filter they would show.
      expect(screen.queryByText("And the second?")).toBeNull();
      expect(screen.queryByText("The same.")).toBeNull();
      expect(screen.queryByText("A turn with no date.")).toBeNull();
      expect(screen.queryByText("Nothing.")).toBeNull();
      expect(!!screen.queryByText("A stale import.")).toBe(answered);
      expect(screen.getByText(THREAD_LEFT_OUT)).toBeInTheDocument();
      expect(screen.getByRole("tab", { name: "Thread" })).toHaveAttribute("aria-selected", "true");
      // The live conversation is not at a past moment: no composer and no column.
      expect(screen.queryByRole("textbox")).toBeNull();
    });
    it("does not open the chat column when the Thread tab is picked at a past moment", async () => {
      stubFetch({ "GET /work-items/w1/timeline": [200, etl] });
      mount("/work-items/w1/nodes/verification?sel=verification.escalation.escalation&tab=log&at=2", { chat: chatOf, worker_sessions: [esc("done")] as never });
      await userEvent.click(await screen.findByRole("tab", { name: "Thread" }));
      expect(where()).not.toContain("chat=1");
      expect(screen.queryByRole("textbox")).toBeNull();
    });
    it("shows the gate's round as the frame had it: decided then and not the rounds it has today", async () => {
      const done = (n: number, outcome: string, over = {}) => ({ n, requested_at: at(n * 100), ended_at: at(n * 100 + 20), outcome, by: "human", note: null, sent_to: null, verdict: null, reopened: false, reviewer: null, review: null, threads: { total: 0, open: 0, by_label: { must_fix: 0, question: 0, nit: 0 } }, first_threads: [], ...over });
      const gf = [frame(1, at(0), { current_node_id: "plan" }), frame(2, at(130), { current_node_id: "plan", gate_rounds: { plan_approval: [done(1, "rejected", { sent_to: "plan" })] } as never }), frame(3, at(300), { current_node_id: "verification" })];
      stubFetch({ "GET /work-items/w1/timeline": [200, timelineOf(gf, { visits: [] })], "GET /work-items/w1/threads": [200, []] });
      mount("/work-items/w1/nodes/plan_approval?sel=plan_approval&at=2", { current_node_id: "verification", gate_rounds: { plan_approval: [done(1, "rejected", { sent_to: "plan" }), done(2, "approved")] } as never });
      await screen.findByRole("button", { name: "Back to now" });
      const pane = screen.getByRole("complementary", { name: /pane$/ });
      // The `decided` row is drawn for a gate seen at a past moment: before this part it was only for an earlier round picked by hand.
      await waitFor(() => expect(pane).toHaveTextContent("decided"));
      expect(pane).toHaveTextContent("changes requested");
      expect(pane).not.toHaveTextContent(/approved/i);
      expect(pane).not.toHaveTextContent("Round 2");
    });
  });

  // Every control that acts on the item: a footer's, a gate's, Config's (its ✎, Override… and Reset… buttons and reset links).
  const ACTION = /^(Pause|Resume|Retry|Skip( node| step| task)?|Approve|Request changes…?|Review gate|Raise cap|Open config|\+\$5|\+\$10|No cap|Save|Escalate|Cancel item…?|Mark complete…?|Archive|reset|(Override|Reset) .+|✎|Edit .+)$/;
  const chain = detail().chain_definition as never;
  /** A two-frame timeline: frame 1 is `first` (the moment the page steps to), frame 2 a running one (now). */
  const twoFrames = (first: Parameters<typeof frame>[2]) => timelineOf([frame(1, at(0), { chain, ...first }), frame(2, at(30), { chain, current_node_id: "verification", display_status: "running" })]);
  const OVER = { agent_overrides: { model: "claude-sonnet-4-5" }, node_overrides: { plan: { model: "opus" }, verification: { model: "opus" } } };
  // Each row steps with {Home} to a first frame whose page has the action, and finds its own control at now first: a row
  // whose page offers nothing at now could not fail.
  it.each([
    ["a running node's footer", "/work-items/w1?sel=verification", { current_node_id: "verification", display_status: "running", worker_sessions: [{ id: "s1", work_item_id: "w1", node_id: "verification", hook_point: "verification.checks.lint", status: "running", attempt: 1, thread: 1, round: 0, pass: 1, created_at: at(90), started_at: at(90), exited_at: null }] }, { current_node_id: "verification", display_status: "running" }, /^Pause$/],
    ["a gate waiting for you", "/work-items/w1?sel=plan_approval", { current_node_id: "plan_approval", display_status: "needs_you", pending_gate: "plan_approval", stop: null }, { current_node_id: "plan_approval", display_status: "needs_you", pending_gate: "plan_approval" }, /^Approve$/],
    ["the chain's Config", "/work-items/w1?tab=config", { current_node_id: null, display_status: "paused", status: "paused", materialized_chain: FROZEN, ...OVER, budget_cap: { cap_usd: 5, source: "item", spent_usd: 1 } }, { current_node_id: null, display_status: "paused", status: "paused", ...OVER }, /^reset$/],
    ["a node's Config", "/work-items/w1?sel=plan&tab=config", { current_node_id: null, display_status: "paused", status: "paused", materialized_chain: FROZEN, ...OVER }, { current_node_id: null, display_status: "paused", status: "paused", ...OVER }, /^(Override|Reset) /],
  ] as const)("shows no action button at a past moment: %s", async (_id, path, live, first, own) => {
    resetHarnessOptions();
    stubFetch({ ...route, "GET /work-items/w1/timeline": [200, twoFrames(first as never)], "GET /harnesses/profiles": [200, { profiles: [{ id: "claude", provider: "claude" }], agent_profiles: [] }], "GET /harnesses": [200, []] });
    mount(path, live as never);
    const bar = await screen.findByRole("slider", { name: "Time bar" });
    // The same page, at now, offers this row's own control (and the ACTION list knows its name): the check below can fail.
    await waitFor(() => expect(screen.queryAllByRole("button", { name: own }).length).toBeGreaterThan(0));
    expect(screen.queryAllByRole("button", { name: ACTION }).length).toBeGreaterThan(0);
    bar.focus();
    await userEvent.keyboard("{Home}");
    expect(screen.getByText("You're looking at the past, so there are no actions here.")).toBeInTheDocument();
    expect(screen.queryAllByRole("button", { name: ACTION }).map((b) => b.textContent)).toEqual([]);
  });

  // The right end of a running item's bar is now. A press or a drag there, the natural "go to now", must not hide the
  // actions and show Back to now on a page that reads as the present (the pointer twin of the End and → keys).
  it.each([
    ["presses at the bar's right end", "pointerDown", 600],
    ["presses past the right end", "pointerDown", 700],
    ["drags to the right end", "pointerMove", 600],
    ["drags past the right end", "pointerMove", 900],
  ] as const)("a pointer that %s stays at now: the actions are there and Back to now is not", async (_id, kind, x) => {
    const running = { current_node_id: "verification", display_status: "running" };
    const own = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "clientWidth") ?? Object.getOwnPropertyDescriptor(Element.prototype, "clientWidth")!;
    const spy = vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(function (this: HTMLElement) {
      return this.classList.contains("timebar-track") ? 600 : (own.get!.call(this) as number);
    });
    onTestFinished(() => spy.mockRestore());
    mount("/work-items/w1?sel=verification", { ...running, worker_sessions: [{ id: "s1", work_item_id: "w1", node_id: "verification", hook_point: "verification.checks.lint", status: "running", attempt: 1, thread: 1, round: 0, pass: 1, created_at: at(90), started_at: at(90), exited_at: null }] } as never);
    const bar = await screen.findByRole("slider", { name: "Time bar" });
    bar.getBoundingClientRect = () => ({ left: 0, top: 0, width: 600, height: 20, right: 600, bottom: 20, x: 0, y: 0, toJSON() {} });
    await waitFor(() => expect(screen.queryAllByRole("button", { name: /^Pause$/ }).length).toBeGreaterThan(0));
    // A press at the middle does look at the past (so the check below is not vacuous).
    fireEvent.pointerDown(bar, { clientX: 100, pointerId: 1 });
    expect(await screen.findByRole("button", { name: "Back to now" })).toBeInTheDocument();
    expect(screen.queryAllByRole("button", { name: /^Pause$/ })).toEqual([]);
    await userEvent.click(screen.getByRole("button", { name: "Back to now" }));
    fireEvent[kind](bar, { clientX: x, pointerId: 1, buttons: 1 });
    expect(screen.queryByRole("button", { name: "Back to now" })).toBeNull();
    expect(screen.queryAllByRole("button", { name: /^Pause$/ }).length).toBeGreaterThan(0);
    expect(screen.queryByText("You're looking at the past, so there are no actions here.")).toBeNull();
  });

  // The node's Config at a past moment lists what was changed for it (read-only); the editing rows would hide that list.
  it("keeps a node's Config at a past moment as a list of what was changed, with no reset", async () => {
    resetHarnessOptions();
    const first = { current_node_id: null, display_status: "paused", status: "paused", ...OVER };
    stubFetch({ ...route, "GET /work-items/w1/timeline": [200, twoFrames(first as never)], "GET /harnesses/profiles": [200, { profiles: [{ id: "claude", provider: "claude" }], agent_profiles: [] }], "GET /harnesses": [200, []] });
    mount("/work-items/w1?sel=plan&tab=config", { ...first, materialized_chain: FROZEN } as never);
    const bar = await screen.findByRole("slider", { name: "Time bar" });
    await screen.findAllByRole("button", { name: /^(Override|Reset) / });
    bar.focus();
    await userEvent.keyboard("{Home}");
    const pane = await screen.findByRole("complementary", { name: /pane$/ });
    expect(pane).toHaveTextContent("Changed for this item");
    expect(pane).toHaveTextContent("model opus");
    expect(within(pane).queryAllByRole("button", { name: /^(Override|Reset) |^reset$/ })).toEqual([]);
  });

  // A finished item's bar ends at its last event. The first move held "today" instead, so a stretch from then to now appeared
  // and every block rescaled under the pointer.
  it("keeps a finished item's bar as it was on the first move: it still ends at its last event", async () => {
    const done = timelineOf(
      [frame(1, at(0)), frame(2, at(40), { type: "done", display_status: "done", status: "completed", current_node_id: null })],
      { visits: [{ node_id: "plan", number: 1, of: 1, send_back: false, open: false, ...span(at(0), at(40), 1, 2), segments: [{ kind: "working", ...span(at(0), at(40), 1, 2) }], marks: [], idle: [] }] },
    );
    stubFetch({ "GET /work-items/w1/timeline": [200, done] });
    mount("/work-items/w1", { display_status: "done", status: "completed", current_node_id: null });
    const bar = await screen.findByRole("slider", { name: "Time bar" });
    const pieces = () => [...document.querySelectorAll(".tb-clip > span")].map((p) => (p as HTMLElement).className);
    const before = pieces();
    expect(before.some((c) => c.includes("tb-between"))).toBe(false);
    bar.focus();
    await userEvent.keyboard("{Home}");
    expect(screen.getByRole("button", { name: "Back to now" })).toBeInTheDocument();
    expect(pieces()).toEqual(before);
  });

  // A click on a document while the page looks at the past opens nothing (the viewers are today's), and must not open it later.
  it("does not open a document a click named at a past moment when it returns to now", async () => {
    const attached = { attachments: [{ kind: "spec", path: "docs/spec.md" }] };
    const doc = { document_id: "d1", attachment_kind: "spec", title: "Spec", kind: "spec", path: "docs/spec.md", hook_point: "plan", attempt: 1 };
    stubFetch({ "GET /work-items/w1/timeline": [200, twoFrames({ ...attached } as never)], "GET /work-items/w1/documents": [200, { work_item_id: "w1", documents: [doc] }], "GET /documents/d1": [200, { id: "d1", title: "Spec", path: "docs/spec.md", content: "# The spec" }] });
    mount("/work-items/w1", attached as never);
    const bar = await screen.findByRole("slider", { name: "Time bar" });
    // At now the link opens the viewer (the control the check below needs).
    await userEvent.click(await screen.findByRole("button", { name: "Spec: spec.md" }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    bar.focus();
    await userEvent.keyboard("{Home}");
    await userEvent.click(await screen.findByRole("button", { name: "Spec: spec.md" }));
    expect(where()).not.toContain("doc=");
    await userEvent.click(screen.getByRole("button", { name: "Back to now" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(where()).not.toContain("doc=");
  });

  // A viewer a click opened at one moment is shut while the page looks at another, and does not come back with "now".
  it("does not bring back a document a click opened before the bar moved, when it returns to now", async () => {
    const gate = { pending_gate: "plan_approval", current_node_id: "plan_approval", display_status: "needs_you", gate_artifact: ".x/plan.md" };
    stubFetch({ "GET /work-items/w1/timeline": [200, timelineOf([frame(1, at(0)), frame(2, at(30), { chain, ...gate })])], "GET /work-items/w1/artifact": [200, { path: ".x/plan.md", title: "The plan", content: "# The plan\n\nDo it." }] });
    mount("/work-items/w1?sel=plan_approval", gate as never);
    const bar = await screen.findByRole("slider", { name: "Time bar" });
    await userEvent.click(await screen.findByRole("button", { name: /^Read plan\.md/ }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    // Moving the bar shuts the viewer (it is not drawn while looking); coming back must not open it again.
    fireEvent.keyDown(bar, { key: "Home" });
    expect(await screen.findByRole("button", { name: "Back to now" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Back to now" }));
    expect(screen.queryByRole("button", { name: "Back to now" })).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

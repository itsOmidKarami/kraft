import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, MemoryRouter, Outlet, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";
import { useStore } from "../../store";
import type { WorkerSession } from "../../types";
import { Shell } from "../shell/Shell";
import { ItemPage } from "./ItemPage";
import { canvasWidth, chatting, detail, frame, stubFetch, timelineOf } from "./testkit";
import { turn } from "../chat/testkit";
import { usePaneMemory } from "./Workspace";
import type { ItemDetail } from "./useItem";

const Where = () => {
  const l = useLocation();
  return <span data-testid="where">{l.pathname + l.search}</span>;
};
/** `shell`: inside the app shell, where the header's actions are drawn. */
const mount = (path = "/work-items/w1", shell = false) =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route element={shell ? <Shell /> : <Outlet />}>
          <Route path="/work-items/:id" element={<><ItemPage /><Where /></>} />
          <Route path="/work-items/:id/nodes/:node" element={<><ItemPage /><Where /></>} />
        </Route>
        <Route path="*" element={<Where />} />
      </Routes>
    </MemoryRouter>,
  );

beforeEach(() => {
  usePaneMemory.setState({ pane: { open: true, userCollapsed: false } });
  useStore.setState({ eventsByItem: {} });
});
afterEach(() => vi.unstubAllGlobals());

describe("ItemPage", () => {
  it("shows the board's skeleton while the item is read (WI-5)", async () => {
    // A read that never answers: the page stays loading.
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(() => {})));
    mount();
    expect(screen.getByLabelText("Loading the work item")).toHaveAttribute("aria-busy", "true");
  });

  it("opens the gate's review from the banner's Review", async () => {
    const gated = detail({ status: "needs_human", display_status: "needs_you", current_node_id: "plan_approval", pending_gate: "plan_approval", stop: { kind: "gate", node: "plan_approval", task: null, resume_at: null, reason: null } as never });
    stubFetch({ "GET /work-items/w1": [200, gated] });
    mount();
    await screen.findByText(/Waiting for you to approve/);
    await userEvent.click(within(document.querySelector<HTMLElement>(".item-banner")!).getByRole("button", { name: "Review" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/work-items/w1/review?gate=plan_approval&doc=1");
  });

  // R11a-05: Raise cap only opened Config; the editor stayed shut and the focus on the button.
  it("opens the budget editor on Config from a budget stop's Raise cap, the focus in its field", async () => {
    const capped = detail({ status: "needs_human", display_status: "needs_you", stop: { kind: "budget", node: "verification", task: null, resume_at: null, reason: "Spend cap reached", scope: "work_item" } as never, budget_cap: { cap_usd: 5, source: "item", spent_usd: 5 } as never });
    stubFetch({ "GET /work-items/w1": [200, capped], "GET /policy": [200, {}] });
    mount();
    await userEvent.click(await screen.findByRole("button", { name: "Raise cap" }));
    expect(screen.getByTestId("where")).toHaveTextContent("tab=config");
    expect(await screen.findByRole("textbox", { name: "Budget in dollars" })).toHaveFocus();
  });

  // R12b-11: an archived item's page asked for its diff, and the 404 went to the console on every load. A joined
  // slice still asks: the server reads its commits on its parent's branch.
  it.each([
    ["an item", {}, false],
    ["a slice", { parent_id: "p1" }, true],
  ])("asks for %s's diff once its worktree is gone", async (_, more, asks) => {
    const calls = stubFetch({
      "GET /work-items/w1": [200, detail({ status: "completed", display_status: "archived", worktree_exists: false, ...more })],
      "GET /work-items/w1/diff": [200, { files: [], landed: { files: [{ path: "a.py", insertions: 2, deletions: 1 }] } }],
    });
    mount();
    expect(await screen.findByRole("heading", { level: 1 })).toBeInTheDocument();
    await waitFor(() => expect(calls.some((c) => c.path === "/work-items/w1")).toBe(true));
    if (asks) expect((await screen.findByRole("link", { name: "Review changes" })).parentElement).toHaveTextContent("1 file +2 −1");
    expect(calls.some((c) => c.path.endsWith("/diff"))).toBe(asks);
  });

  it("reads a failed item's diff once for both the diff line and the card's work kept", async () => {
    const failed = detail({ status: "needs_human", display_status: "failed", branch: "kraft/design-the-cache-w1", worktree_exists: true, stop: { kind: "failed", node: "verification", task: null, attempt: 1, resume_at: null, reason: "Tests failed.", facts: {} } as never });
    const calls = stubFetch({ "GET /work-items/w1": [200, failed], "GET /work-items/w1/diff": [200, { files: [{ path: "a.py", insertions: 2, deletions: 1 }, { path: "b.py", insertions: 1, deletions: 0 }] }] });
    mount();
    expect((await screen.findByRole("link", { name: "Review changes" })).parentElement).toHaveTextContent("2 files +3 −1");
    expect(await screen.findByRole("region", { name: "Failed" })).toHaveTextContent("work keptbranch kraft/design-the-cache-w1 · 2 files");
    expect(calls.filter((c) => c.path.endsWith("/diff"))).toHaveLength(1);
  });

  // R12b-06: on a time cap Raise cap only opened Config, which has no row for that cap. It is one button now, the banner's.
  it("opens the cap's own editor from the one Raise cap on a stop that names its limit", async () => {
    const limit = { path: "", key: "time_cap_minutes", value: 1, maximum: null };
    const capped = detail({ status: "needs_human", display_status: "needs_you", stop: { kind: "cap", node: "verification", task: null, resume_at: null, reason: "running time hit its 1m cap", limit } as never });
    stubFetch({ "GET /work-items/w1": [200, capped], "GET /policy": [200, {}] });
    mount("/work-items/w1", true);
    await userEvent.click(await screen.findByRole("button", { name: "Raise cap" }));
    expect(await screen.findByRole("dialog", { name: "Raise running-time cap" })).toBeInTheDocument();
    expect(screen.getByTestId("where")).not.toHaveTextContent("tab=config");
  });

  // One primary per state: the banner or card carries it; the header shows state and the ⋮, the diff line the fact.
  it.each([
    ["a gate", { status: "needs_human", display_status: "needs_you", pending_gate: "plan_approval", stop: { kind: "gate", node: "plan_approval", task: null, resume_at: null, reason: null } }, "Review", 0],
    ["a failed item", { status: "needs_human", display_status: "failed", stop: { kind: "failed", node: "verification", task: null, attempt: 1, resume_at: null, reason: "Tests failed.", facts: {} } }, "Retry", 1],
  ])("%s has one primary action, in the banner or card", async (_name, over, primary, diffLink) => {
    stubFetch({ "GET /work-items/w1": [200, detail({ ...over, worktree_exists: true } as never)], "GET /work-items/w1/diff": [200, { files: [{ path: "a.py", insertions: 2, deletions: 1 }] }] });
    mount("/work-items/w1", true);
    await screen.findAllByText(/1 file/);
    expect(screen.getAllByRole("button", { name: new RegExp(`^${primary}`) })).toHaveLength(1);
    expect(screen.queryAllByRole("link", { name: "Review changes" })).toHaveLength(diffLink);
    expect(screen.queryByRole("button", { name: "Open gate" })).toBeNull();
    expect(document.querySelector(".item-main")).toBeNull();
  });
});

const sess = (id: string, hook_point: string, attempt: number, over: Partial<WorkerSession> = {}) =>
  ({ id, node_id: "verification", hook_point, status: "failed", attempt, round: 0, thread: 1, created_at: `2026-09-13T09:0${attempt}:00Z`, started_at: null, exited_at: null, wall_ms: 1000, model: "sonnet", ...over }) as WorkerSession;
const pane = (name: string) => screen.getByRole("complementary", { name: `${name} pane` });
/** A live frame for the item, as the socket delivers it: the page reads the item again. */
const live = (seq: number) => act(() => useStore.getState().applyEvent({ seq, work_item_id: "w1", type: "worker_session_created", payload: {}, created_at: "t" }));

// A new session or a thread message leaves the item's updated_at where it was:
// what the pane reads beside the item must still follow the new attempt.
describe("ItemPage, live", () => {
  it("shows a reply's new thread in the chat without a reload", async () => {
    const one = chatting({ turns: [turn({ session_id: "e1", message: "Why did lint fail?" })] });
    const answers: Record<string, [number, unknown]> = { "GET /work-items/w1": [200, one] };
    stubFetch(answers);
    mount("/work-items/w1?chat=1");
    const conversation = await screen.findByRole("log", { name: "Conversation" });
    expect(conversation).toHaveTextContent("Why did lint fail?");
    answers["GET /work-items/w1"] = [200, { ...one, chat: { ...one.chat!, thread: 2, state: "working", turns: [...one.chat!.turns, turn({ session_id: "e2", thread: 2, message: "sdas", status: "running" })] } }];
    live(2);
    await waitFor(() => expect(screen.getByRole("log", { name: "Conversation" })).toHaveTextContent("sdas"));
    expect(within(screen.getByRole("log", { name: "Conversation" })).getAllByRole("separator").map((x) => x.textContent)).toEqual(["thread 1", "thread 2"]);
  });

  it.each([
    ["the failed card", { status: "needs_human", display_status: "failed", stop: { kind: "failed", node: "verification", task: null, attempt: 1, resume_at: null, reason: "Tests failed.", facts: {} }, actions: ["retry", "escalate"] }],
    ["the question card, beside Send & resume", { status: "needs_human", display_status: "needs_you", needs_context_question: "Which policy?", stop: { kind: "question", node: "verification", task: null, resume_at: null, reason: null }, actions: ["resume", "escalate"] }],
  ])("opens the chat from %s's Talk to the agent", async (_n, over) => {
    stubFetch({ "GET /work-items/w1": [200, chatting({}, over as never)] });
    mount("/work-items/w1");
    await screen.findAllByText(/Tests failed|Which policy/);
    await userEvent.click(await screen.findByRole("button", { name: "Talk to the agent" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/work-items/w1?chat=1");
    expect(screen.getByRole("region", { name: "Agent chat" })).toBeInTheDocument();
  });

  it("gives the chat its room again from Talk to the agent, though the chat is already open", async () => {
    onTestFinished(canvasWidth(1000));
    const failed = { status: "needs_human", display_status: "failed", stop: { kind: "failed", node: "verification", task: null, attempt: 1, resume_at: null, reason: "Tests failed.", facts: {} }, actions: ["retry", "escalate"] };
    stubFetch({ "GET /work-items/w1": [200, chatting({}, failed as never)] });
    mount("/work-items/w1?chat=1");
    await userEvent.click(await screen.findByRole("button", { name: "Expand pane" }));
    expect(screen.queryByRole("complementary", { name: /pane, collapsed$/ })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Talk to the agent" }));
    expect(screen.getByRole("complementary", { name: /pane, collapsed$/ })).toBeInTheDocument();
  });

  it("shows a new attempt's documents on Overview while the pane follows the newest", async () => {
    const path = "verification.review.code_review";
    const one = detail({ worker_sessions: [sess("r1", path, 1)] });
    const answers: Record<string, [number, unknown]> = { "GET /work-items/w1": [200, one] };
    stubFetch(answers);
    mount(`/work-items/w1/nodes/verification?sel=${path}`);
    expect(await within(await screen.findByRole("complementary", { name: "code_review pane" })).findByText("This attempt wrote no documents.")).toBeInTheDocument();
    answers["GET /work-items/w1"] = [200, { ...one, worker_sessions: [...one.worker_sessions, sess("r2", path, 2, { status: "done" })] }];
    answers["GET /work-items/w1/documents"] = [200, { work_item_id: "w1", documents: [{ document_id: "d2", title: "Review notes", path: "a.md", kind: "reviews", worker_session_id: "r2", hook_point: path, attempt: 2 }] }];
    live(2);
    expect(await within(pane("code_review")).findByRole("button", { name: /Review notes/ })).toBeInTheDocument();
    expect(within(pane("code_review")).getByText(/attempt 2 of 2/)).toBeInTheDocument();
  });

  it("keeps a pinned older attempt when a newer one starts, and the count shows the newer one", async () => {
    const path = "verification.review.code_review";
    const two = detail({ worker_sessions: [sess("r1", path, 1), sess("r2", path, 2)] });
    const answers: Record<string, [number, unknown]> = { "GET /work-items/w1": [200, two] };
    stubFetch(answers);
    mount(`/work-items/w1/nodes/verification?sel=${path}&attempt=1`);
    expect(await within(await screen.findByRole("complementary", { name: "code_review pane" })).findByText(/attempt 1 of 2/)).toBeInTheDocument();
    answers["GET /work-items/w1"] = [200, { ...two, worker_sessions: [...two.worker_sessions, sess("r3", path, 3, { status: "running" })] }];
    live(2);
    expect(await within(pane("code_review")).findByRole("button", { name: "attempt 1 of 3" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "attempt 1 of 3" }));
    expect(screen.getAllByRole("menuitemradio").map((r) => r.getAttribute("aria-checked"))).toEqual(["false", "false", "true"]);
  });

  const path = "verification.review.code_review";
  // A running session's status does not move between plan tasks, so the task it is on must move the diff.
  it.each([
    ["a new attempt starts", (one: ItemDetail) => ({ ...one, worker_sessions: [...one.worker_sessions, sess("r2", path, 2, { status: "running" })] })],
    ["a plan task is done", (one: ItemDetail) => ({ ...one, progress: { current: 2, total: 3, title: "t2" } })],
  ])("reads the diff line again when %s", async (_name, next) => {
    const one = detail({ worker_sessions: [sess("r1", path, 1)], progress: { current: 1, total: 3, title: "t1" } });
    const answers: Record<string, [number, unknown]> = { "GET /work-items/w1": [200, one], "GET /work-items/w1/diff": [200, { files: [{ path: "a.py", insertions: 1, deletions: 0 }] }] };
    stubFetch(answers);
    mount(`/work-items/w1/nodes/verification?sel=${path}`);
    expect(await screen.findByText(/1 file/)).toBeInTheDocument();
    answers["GET /work-items/w1"] = [200, next(one)];
    answers["GET /work-items/w1/diff"] = [200, { files: [{ path: "a.py", insertions: 1, deletions: 0 }, { path: "b.py", insertions: 2, deletions: 0 }] }];
    live(2);
    expect(await screen.findByText(/2 files/)).toBeInTheDocument();
  });

  it("shows a draft applied while Config is open, without a reload", async () => {
    const applied = { seq: 2, work_item_id: "w1", type: "chain_revised", node_id: null, payload: { gate: null, source: "draft", changes: [{ op: "override", path: "merge_request.open.open_draft", task_config: { model: "opus" } }], diff: [] }, created_at: "2026-09-13T09:00:00Z" };
    const answers: Record<string, [number, unknown]> = { "GET /work-items/w1": [200, detail()], "GET /work-items/w1/events": [200, []] };
    stubFetch(answers);
    mount("/work-items/w1?tab=config");
    const pane = await screen.findByRole("complementary", { name: "default pane" });
    await waitFor(() => expect(within(pane).queryByText("model opus")).toBeNull());
    answers["GET /work-items/w1/events"] = [200, [applied]];
    live(2);
    expect(await within(pane).findByText("model opus")).toBeInTheDocument();
  });

  it("adds a new event to the chain's Recent without a reload", async () => {
    const started = (seq: number, node: string) => ({ seq, work_item_id: "w1", type: "node_started", node_id: node, payload: { node_id: node }, created_at: "2026-09-13T09:00:00Z" });
    const answers: Record<string, [number, unknown]> = { "GET /work-items/w1": [200, detail()], "GET /work-items/w1/events": [200, [started(1, "plan")]] };
    stubFetch(answers);
    mount("/work-items/w1");
    const pane = await screen.findByRole("complementary", { name: "default pane" });
    expect(await within(pane).findByText("plan started")).toBeInTheDocument();
    answers["GET /work-items/w1/events"] = [200, [started(1, "plan"), started(2, "verification")]];
    live(2);
    expect(await within(pane).findByText("verification started")).toBeInTheDocument();
  });

  it("starts the next item at now: a moment set on item A does not carry to item B", async () => {
    const at = (min: number) => new Date(2026, 9, 24, 0, min).toISOString();
    const timeline = timelineOf([frame(1, at(0)), frame(2, at(30))]);
    stubFetch({
      "GET /work-items/w1": [200, detail({ id: "w1", title: "First one", display_status: "running", current_node_id: "plan" })],
      "GET /work-items/w2": [200, detail({ id: "w2", title: "Second one", display_status: "running", current_node_id: "plan" })],
      "GET /work-items/w1/timeline": [200, timeline],
      "GET /work-items/w2/timeline": [200, timeline],
    });
    render(
      <MemoryRouter initialEntries={["/work-items/w1"]}>
        <Routes><Route path="/work-items/:id" element={<><ItemPage /><Link to="/work-items/w2">next</Link></>} /></Routes>
      </MemoryRouter>,
    );
    const bar = await screen.findByRole("slider", { name: "Time bar" });
    bar.focus();
    await userEvent.keyboard("{Home}");
    expect(screen.getByRole("button", { name: "Back to now" })).toBeInTheDocument();
    await userEvent.click(screen.getByText("next"));
    expect(await screen.findByText("Second one")).toBeInTheDocument();
    expect(await screen.findByRole("slider", { name: "Time bar" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Back to now" })).toBeNull();
    expect(screen.queryByText(/looking at the past/)).toBeNull();
  });

  // The page outside the workspace is looking only at a past moment: the header's actions, the cards, the title and the brief.
  it("shows no header action or card or edit control at a past moment and keeps the copies", async () => {
    const at = (min: number) => new Date(2026, 9, 24, 0, min).toISOString();
    const timeline = timelineOf([frame(1, at(0), { display_status: "paused", status: "paused", current_node_id: "plan" }), frame(2, at(30), { display_status: "paused", status: "paused", current_node_id: "plan" })]);
    stubFetch({
      "GET /work-items/w1": [200, detail({ id: "w1", title: "First one", description: "The brief", display_status: "paused", status: "paused", current_node_id: "plan", actions: ["resume", "cancel", "complete"] })],
      "GET /work-items/w1/timeline": [200, timeline],
    });
    mount("/work-items/w1", true);
    const bar = await screen.findByRole("slider", { name: "Time bar" });
    // At now: the paused card's Resume, the brief's edit link, the title's rename button and the header's menu are all there.
    expect((await screen.findAllByRole("button", { name: /^Resume/ })).length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: /^edit$/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "First one" })).toBeInTheDocument();
    bar.focus();
    await userEvent.keyboard("{Home}");
    expect(await screen.findByText("You're looking at the past, so there are no actions here.")).toBeInTheDocument();
    for (const name of [/^Resume/, /^Pause/, /^Review/, /^edit$/, /^Add a brief$/, /^Cancel item/, /^Mark complete/]) expect(screen.queryByRole("button", { name })).toBeNull();
    // The title is words only, and the brief reads as before.
    expect(screen.getByRole("heading", { name: "First one" }).querySelector("button")).toBeNull();
    expect(screen.getByText("The brief")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Item menu" }));
    expect(screen.getAllByRole("menuitem").map((m) => m.textContent)).toEqual(["Copy ID", "Copy link"]);
  });
});

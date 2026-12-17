import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { DisplayStatus, WorkItemStop } from "../../../types";
import { acceptWrites, detail, SLICED, stubFetch, type Call } from "../../item/testkit";
import { Toaster } from "../nav/Toaster";
import { Item } from "./Item";
import { chat, turn } from "../../chat/testkit";

/** The writes these pages send; any other write is refused. */
const WRITES = acceptWrites("POST /work-items/w1/draft/apply", "PATCH /work-items/w1", "POST /work-items/w1/budget/raise", "POST /work-items/w1/cancel", "POST /work-items/w1/gates/plan_approval/reject", "POST /work-items/w1/pause", "POST /work-items/w1/reopen-mr", "POST /work-items/w1/resume", "POST /work-items/w1/retry", "POST /work-items/w1/unblock");

const stop = (kind: WorkItemStop["kind"], over: Partial<WorkItemStop> = {}): WorkItemStop => ({ kind, node: "verification", resume_at: null, reason: null, ...over });
const SESSION = { id: "s1", work_item_id: "w1", node_id: "verification", hook_point: "verification.review.code_review", status: "running", attempt: 1, thread: 1, round: 0, created_at: "2026-09-13T09:00:00Z", started_at: "2026-09-13T09:00:00Z", exited_at: null };
const item = (status: DisplayStatus, s: WorkItemStop | null = null, over = {}) => detail({ display_status: status, stop: s, worker_sessions: [SESSION as never], budget_cap: { cap_usd: 10, source: "item", spent_usd: 10 }, ...over });

function Where() {
  const l = useLocation();
  return <output aria-label="where">{l.pathname + l.search}</output>;
}
function mount(it: ReturnType<typeof detail>, path: string | { pathname: string; state: unknown } = "/work-items/w1", answers: Record<string, [number, unknown]> = {}) {
  const calls = stubFetch({ ...WRITES,
    "GET /work-items/w1": [200, it],
    "GET /work-items/w1/compare": [200, { files: [] }],
    "GET /work-items/w1/draft": [200, { ops: [] }],
    "GET /work-items/w1/sessions/s1/log": [200, { lines: [{ n: 1, t: "0:03", src: "agent", text: "loaded review_package", summary: "loaded review_package" }] }],
    ...answers,
  });
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/work-items/:id" element={<><Item /><Where /></>} />
        <Route path="*" element={<Where />} />
      </Routes>
      <Toaster />
    </MemoryRouter>,
  );
  return calls;
}
/** The inline refusal, not the error toast that repeats it. */
const inlineAlert = async () => (await screen.findAllByRole("alert")).find((a) => !a.classList.contains("ph-toast"))!;
const posts = (calls: Call[]) => calls.filter((c) => c.method !== "GET").map((c) => `${c.method} ${c.path}`);
const lastPost = (calls: Call[]) => calls.filter((c) => c.method !== "GET").at(-1);
const where = () => screen.getByLabelText("where").textContent;

afterEach(() => vi.unstubAllGlobals());

describe("the item screen (C)", () => {
  it("shows a paused item's badge in the neutral tone: amber is for what needs a person", async () => {
    mount(item("paused"));
    expect(await screen.findByText("PAUSED")).toHaveClass("ph-tone-muted");
    const ticks = [...document.querySelectorAll(".ph-ticks .ph-tick")].map((t) => t.className);
    expect(ticks.some((c) => c.includes("ph-tick-paused"))).toBe(true);
    expect(ticks.some((c) => c.includes("ph-tick-hot"))).toBe(false);
  });

  it("says an in-place item runs in your checkout", async () => {
    mount({ ...item("running"), in_place: true });
    // Its own span, which item.css keeps on one line, inside the meta line.
    const marker = await screen.findByText("in your checkout");
    expect(marker).toHaveClass("ph-item-inplace");
    expect(marker.closest(".ph-item-meta")).not.toBeNull();
  });

  it("names a slice's parent in its header, a link back to it", async () => {
    mount({ ...item("running"), parent_id: "p1", bead_id: "kraft-c1" });
    const parent = await screen.findByRole("link", { name: "p1" });
    expect(parent).toHaveAttribute("href", "/work-items/p1");
    expect(parent.closest(".ph-header-id")).toHaveTextContent("p1 › kraft-c1");
  });

  it("shows the brief, the chain with done nodes collapsed, a log preview and the pair", async () => {
    mount(item("running"));
    expect(await screen.findByRole("heading", { level: 1, name: "Design the cache" })).toBeInTheDocument();
    expect(screen.getByText("RUNNING")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "2 done" })).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("approve plan")).toBeNull();
    expect(screen.getByRole("button", { name: /verification/ })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "2 done" }));
    expect(screen.getByText("approve plan")).toBeInTheDocument();
    expect(await screen.findByText(/loaded review_package/)).toBeInTheDocument();
    expect(screen.getByText("verification › review › code_review")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Pause" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Steer" })).toBeInTheDocument();
  });

  it("calls a never-started item NOT STARTED above its Start, never PAUSED", async () => {
    const calls = mount(item("paused", null, { status: "paused", current_node_id: null, worker_sessions: [] }));
    expect(await screen.findByText("NOT STARTED")).toBeInTheDocument();
    expect(screen.queryByText("PAUSED")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Start" }));
    await waitFor(() => expect(posts(calls)).toEqual(["POST /work-items/w1/resume"]));
  });

  it("before start: lists the attached spec and plan, opens Kraft's copy of one, and asks for no diff", async () => {
    const attachments = [{ kind: "spec" as const, path: "docs/specs/ws.md" }, { kind: "plan" as const, path: "docs/plans/ui.md" }];
    const calls = mount(item("paused", null, { status: "paused", current_node_id: null, worker_sessions: [], attachments }), "/work-items/w1", {
      "GET /work-items/w1/attachments/plan": [200, { title: "UI plan", path: "docs/plans/ui.md", content: "# UI plan\n\nStep **one**.", truncated: false }],
    });
    await userEvent.click(await screen.findByRole("button", { name: "plan ui.md" }));
    expect(where()).toBe("/work-items/w1?attached=plan");
    expect(await screen.findByRole("heading", { name: "UI plan" })).toBeInTheDocument();
    expect(screen.getByText("one")).toBeInTheDocument();
    // A never-started item has no worktree to compare: the server would answer 409.
    expect(calls.some((c) => c.path.startsWith("/work-items/w1/compare"))).toBe(false);
  });

  // R12b-11: an archived item's worktree is gone, and the compare's 404 went to the console on every load. A joined
  // slice still asks: the server reads its commits on its parent's branch.
  it.each([
    ["an item", {}, false],
    ["a slice", { parent_id: "p1" }, true],
  ])("asks for %s's diff once its worktree is gone", async (_, more, asks) => {
    const calls = mount(item("archived", null, { status: "completed", worktree_exists: false, ...more }), "/work-items/w1");
    expect(await screen.findByRole("heading", { level: 1 })).toBeInTheDocument();
    await waitFor(() => expect(calls.some((c) => c.path.startsWith("/work-items/w1/compare"))).toBe(asks));
  });

  describe("Start with a draft (R9b-01 on the phone)", () => {
    const NEVER = () => item("paused", null, { status: "paused", current_node_id: null, worker_sessions: [] });
    const DRAFT = { "GET /work-items/w1/draft": [200, { ops: [{ op: "override", path: "implementation", policy: { budget_usd: 2 }, passed: false }] }] } as Record<string, [number, unknown]>;

    it("asks first, then Apply and start applies the draft before it starts", async () => {
      const calls = mount(NEVER(), "/work-items/w1", DRAFT);
      await userEvent.click(await screen.findByRole("button", { name: "Start" }));
      const sheet = await screen.findByRole("dialog", { name: "Start with unapplied changes?" });
      expect(posts(calls)).toEqual([]);
      expect(within(sheet).getByText("This item's draft holds changes Start does not apply. Apply them now, or start without them and they stay in the draft.")).toBeInTheDocument();
      await userEvent.click(within(sheet).getByRole("button", { name: "Apply and start" }));
      await waitFor(() => expect(posts(calls)).toEqual(["POST /work-items/w1/draft/apply", "POST /work-items/w1/resume"]));
    });

    it("lists the changes it would apply, as the desktop's dialog does (R10b-12)", async () => {
      mount(NEVER(), "/work-items/w1", DRAFT);
      await userEvent.click(await screen.findByRole("button", { name: "Start" }));
      const sheet = await screen.findByRole("dialog", { name: "Start with unapplied changes?" });
      expect(within(sheet).getByLabelText("Changes")).toHaveTextContent("~ implementation budget ($) → 2");
    });

    it("Start without them starts and leaves the draft", async () => {
      const calls = mount(NEVER(), "/work-items/w1", DRAFT);
      await userEvent.click(await screen.findByRole("button", { name: "Start" }));
      await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Start without them" }));
      await waitFor(() => expect(posts(calls)).toEqual(["POST /work-items/w1/resume"]));
    });

    it("a double tap on Apply and start applies and starts once", async () => {
      const calls = mount(NEVER(), "/work-items/w1", DRAFT);
      await userEvent.click(await screen.findByRole("button", { name: "Start" }));
      const apply = within(await screen.findByRole("dialog")).getByRole("button", { name: "Apply and start" });
      // Two taps before the first apply answers.
      fireEvent.click(apply);
      fireEvent.click(apply);
      await waitFor(() => expect(posts(calls)).toEqual(["POST /work-items/w1/draft/apply", "POST /work-items/w1/resume"]));
    });
  });

  describe("Start on a one-off chain nobody approved", () => {
    const PENDING = () => item("paused", null, { status: "paused", current_node_id: null, worker_sessions: [], one_off: { extends: "default", custom: 1, needs_review: true, approval: null } });
    const ROUTES = {
      "GET /work-items/w1/one-off": [200, { extends: "default", custom: [{ path: "add[0].node", what: "adds k6", value: "run k6 against staging" }], provenance: null, digest: "e".repeat(64), needs_review: true, added: [], redrafted: [] }],
      "POST /work-items/w1/one-off/approve": [200, {}],
    } as Record<string, [number, unknown]>;

    it("reads the chain on Start, so a draft applied since that added custom content still gets its sheet", async () => {
      const calls = mount(item("paused", null, { status: "paused", current_node_id: null, worker_sessions: [], one_off: { extends: "default", custom: 0, needs_review: false, approval: null } }), "/work-items/w1", ROUTES);
      await userEvent.click(await screen.findByRole("button", { name: "Start" }));
      expect(await screen.findByRole("dialog", { name: "Approve this chain, then start?" })).toBeInTheDocument();
      expect(posts(calls)).toEqual([]);
    });

    it("starts at once when the read says nothing needs approving", async () => {
      const calls = mount(PENDING(), "/work-items/w1", { ...ROUTES, "GET /work-items/w1/one-off": [200, { ...(ROUTES["GET /work-items/w1/one-off"][1] as object), needs_review: false }], "POST /work-items/w1/resume": [200, {}] });
      await userEvent.click(await screen.findByRole("button", { name: "Start" }));
      await waitFor(() => expect(posts(calls)).toEqual(["POST /work-items/w1/resume"]));
      expect(screen.queryByRole("dialog")).toBeNull();
    });

    it("asks before starting when the sheet came back by Forward or a reload, not a tap", async () => {
      const calls = mount(PENDING(), { pathname: "/work-items/w1", state: { phSheet: "one-off" } }, { ...ROUTES, "GET /work-items/w1/one-off": [200, { ...(ROUTES["GET /work-items/w1/one-off"][1] as object), needs_review: false }], "POST /work-items/w1/resume": [200, {}] });
      const sheet = await screen.findByRole("dialog", { name: "Start this item?" });
      expect(posts(calls)).toEqual([]);
      await userEvent.click(within(sheet).getByRole("button", { name: "Start" }));
      await waitFor(() => expect(posts(calls)).toEqual(["POST /work-items/w1/resume"]));
    });

    it("says the item runs a one-off chain and who approved it, as the desktop's Chain pane does", async () => {
      mount(item("paused", null, { status: "paused", current_node_id: null, worker_sessions: [], one_off: { extends: "default", custom: 1, needs_review: false, approval: { by: "human", door: "web", at: new Date(Date.now() - 2 * 3600_000).toISOString(), digest: "d", review_digest: "d" } } }));
      expect(await screen.findByText("one-off chain · approved by you in the web UI · 2h ago")).toBeInTheDocument();
    });

    it("shows no sheet until the read answers", async () => {
      let release!: () => void;
      const held = new Promise<void>((r) => (release = r));
      mount(PENDING(), "/work-items/w1", ROUTES);
      const base = vi.mocked(fetch).getMockImplementation()!;
      vi.mocked(fetch).mockImplementation(async (input, init) => {
        if (String(input).endsWith("/one-off")) await held;
        return base(input as string, init);
      });
      await userEvent.click(await screen.findByRole("button", { name: "Start" }));
      await new Promise((r) => setTimeout(r, 20));
      expect(screen.queryByRole("dialog")).toBeNull();
      // Busy meanwhile, as the desktop's Start is: a second tap sends nothing.
      expect(screen.getByRole("button", { name: "Start" })).toBeDisabled();
      release();
      expect(await screen.findByRole("dialog", { name: "Approve this chain, then start?" })).toBeInTheDocument();
    });

    it("a failed read says why on the sheet, with Approve and start off and Cancel to leave", async () => {
      const calls = mount(PENDING(), "/work-items/w1", { ...ROUTES, "GET /work-items/w1/one-off": [500, { detail: "could not read the chain" }] });
      await userEvent.click(await screen.findByRole("button", { name: "Start" }));
      const sheet = await screen.findByRole("dialog", { name: "Approve this chain, then start?" });
      expect(within(sheet).getByRole("alert")).toHaveTextContent("could not read the chain");
      expect(within(sheet).queryByText(/Reading/)).toBeNull();
      expect(within(sheet).getByRole("button", { name: "Approve and start" })).toBeDisabled();
      await userEvent.click(within(sheet).getByRole("button", { name: "Cancel" }));
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
      expect(posts(calls)).toEqual([]);
    });

    it("Start without them, then Approve and start, leaves no sheet behind: the chain's sheet took the draft's place", async () => {
      const calls = mount(PENDING(), "/work-items/w1", { ...ROUTES, "GET /work-items/w1/draft": [200, { ops: [{ op: "override", path: "implementation", policy: { budget_usd: 2 }, passed: false }] }], "POST /work-items/w1/resume": [200, {}] });
      await userEvent.click(await screen.findByRole("button", { name: "Start" }));
      await userEvent.click(within(await screen.findByRole("dialog", { name: "Start with unapplied changes?" })).getByRole("button", { name: "Start without them" }));
      await userEvent.click(within(await screen.findByRole("dialog", { name: "Approve this chain, then start?" })).getByRole("button", { name: "Approve and start" }));
      await waitFor(() => expect(posts(calls)).toEqual(["POST /work-items/w1/one-off/approve", "POST /work-items/w1/resume"]));
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    });

    it("shows no sheet when Forward brings its entry back over an item that has started", async () => {
      const calls = mount(item("running", null, { one_off: { extends: "default", custom: 1, needs_review: false, approval: null } }), { pathname: "/work-items/w1", state: { phSheet: "one-off" } }, { ...ROUTES, "GET /work-items/w1/one-off": [200, { ...(ROUTES["GET /work-items/w1/one-off"][1] as object), needs_review: false }] });
      await screen.findByRole("button", { name: "Pause" });
      await new Promise((r) => setTimeout(r, 20));
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(calls.some((c) => c.path.endsWith("/one-off"))).toBe(false);
    });

    it("keeps Start busy until the start a clear read leads to answers", async () => {
      let release!: () => void;
      const held = new Promise<void>((r) => (release = r));
      let resumed = false;
      const calls = mount(PENDING(), "/work-items/w1", { ...ROUTES, "GET /work-items/w1/one-off": [200, { ...(ROUTES["GET /work-items/w1/one-off"][1] as object), needs_review: false }], "POST /work-items/w1/resume": [200, {}] });
      const base = vi.mocked(fetch).getMockImplementation()!;
      vi.mocked(fetch).mockImplementation(async (input, init) => {
        if (String(input).endsWith("/resume")) { resumed = true; await held; }
        return base(input as string, init);
      });
      await userEvent.click(await screen.findByRole("button", { name: "Start" }));
      await waitFor(() => expect(resumed).toBe(true));
      expect(screen.getByRole("button", { name: "Start" })).toBeDisabled();
      release();
      await waitFor(() => expect(posts(calls)).toEqual(["POST /work-items/w1/resume"]));
      await waitFor(() => expect(screen.getByRole("button", { name: "Start" })).toBeEnabled());
      expect(screen.queryByRole("dialog")).toBeNull();
    });

    it("a one-off stranded before its first node offers Start under its FAILED badge, not a Retry with no node to retry: approve, then start", async () => {
      // As the walk stops it (`mark_needs_human(..., kind=CONFIG)`); the API reads the stop's node from `current_node_id`, null here.
      const stranded = stop("config", { node: null, reason: "this item's one-off chain changed before it started and needs approval again: a person approves it in the web UI, on a computer or a phone, then starts it" });
      const calls = mount(item("failed", stranded, { status: "needs_human", current_node_id: null, worker_sessions: [], one_off: { extends: "default", custom: 1, needs_review: true, approval: null }, actions: ["complete", "cancel", "abandon"] }), "/work-items/w1", { ...ROUTES, "POST /work-items/w1/resume": [200, {}] });
      const start = await screen.findByRole("button", { name: "Start" });
      expect(screen.getByText("FAILED")).toBeInTheDocument();
      expect(screen.queryByText("NOT STARTED")).toBeNull();
      expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
      await userEvent.click(start);
      await userEvent.click(within(await screen.findByRole("dialog", { name: "Approve this chain, then start?" })).getByRole("button", { name: "Approve and start" }));
      await waitFor(() => expect(posts(calls)).toEqual(["POST /work-items/w1/one-off/approve", "POST /work-items/w1/resume"]));
    });

    it("opens a sheet with the custom content in full and what changed since filing, and Approve and start posts the digest as the phone door, then starts", async () => {
      const calls = mount(PENDING(), "/work-items/w1", { ...ROUTES, "GET /work-items/w1/one-off": [200, { ...(ROUTES["GET /work-items/w1/one-off"][1] as object), redrafted: [{ diff: ["  implementation", "+ k6"] }] }] });
      await userEvent.click(await screen.findByRole("button", { name: "Start" }));
      const sheet = await screen.findByRole("dialog", { name: "Approve this chain, then start?" });
      expect(await within(sheet).findByText("run k6 against staging")).toBeInTheDocument();
      expect(within(sheet).getByText("changed since filing")).toBeInTheDocument();
      expect(within(sheet).getByText(/\+ k6/)).toBeInTheDocument();
      expect(posts(calls)).toEqual([]);
      await userEvent.click(within(sheet).getByRole("button", { name: "Approve and start" }));
      await waitFor(() => expect(posts(calls)).toEqual(["POST /work-items/w1/one-off/approve", "POST /work-items/w1/resume"]));
      expect(calls.find((c) => c.path.endsWith("/one-off/approve"))?.body).toEqual({ digest: "e".repeat(64), door: "phone" });
    });
  });

  it("a blocked item says what it waits on, and Unblock posts /unblock", async () => {
    const calls = mount(item("blocked", null, { status: "blocked", dependencies: [{ id: "a1", title: "Schema first", status: "active", met: false }] }));
    expect(await screen.findByText("Schema first")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Unblock" }));
    await waitFor(() => expect(posts(calls)).toEqual(["POST /work-items/w1/unblock"]));
    await userEvent.click(screen.getByRole("button", { name: "Schema first" }));
    expect(where()).toBe("/work-items/a1");
  });

  it("opens a node on a tap of its row", async () => {
    mount(item("running"));
    await userEvent.click(await screen.findByRole("button", { name: /verification/ }));
    expect(where()).toBe("/work-items/w1/nodes/verification");
  });

  it("says when the item does not exist", async () => {
    mount(item("running"), "/work-items/w1", { "GET /work-items/w1": [404, { detail: "not found" }] });
    expect(await screen.findByText("This work item does not exist.")).toBeInTheDocument();
  });

  it("links to the review with the changed-file counts when the item has a diff", async () => {
    mount(item("needs_you", stop("gate", { node: "plan_approval" }), { pending_gate: "plan_approval", current_node_id: "plan_approval" }), "/work-items/w1", {
      "GET /work-items/w1/compare": [200, { files: [{ path: "a.py", insertions: 10, deletions: 2, touched_by: [], viewed: false }, { path: "b.py", insertions: 5, deletions: 1, touched_by: [], viewed: false }] }],
    });
    await userEvent.click(await screen.findByRole("button", { name: /2 files/ }));
    expect(where()).toBe("/work-items/w1/review?gate=plan_approval");
  });
});

describe("Pause (C.5)", () => {
  it("asks first, then pauses and reads the state again", async () => {
    const calls = mount(item("running"));
    await userEvent.click(await screen.findByRole("button", { name: "Pause" }));
    const sheet = screen.getByRole("dialog", { name: "Pause this item?" });
    expect(sheet).toHaveTextContent("The running attempt on verification stops now");
    expect(posts(calls)).toEqual([]);
    await userEvent.click(within(sheet).getByRole("button", { name: "Pause now" }));
    await waitFor(() => expect(posts(calls)).toEqual(["POST /work-items/w1/pause"]));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(await screen.findByText("Paused at verification.")).toBeInTheDocument();
  });

  it("words a queued item's pause as leaving the queue", async () => {
    const calls = mount(item("queued"));
    await userEvent.click(await screen.findByRole("button", { name: "Remove from queue" }));
    const sheet = screen.getByRole("dialog", { name: "Remove this item from the queue?" });
    expect(sheet).not.toHaveTextContent(/running attempt/);
    await userEvent.click(within(sheet).getByRole("button", { name: "Remove from queue" }));
    await waitFor(() => expect(posts(calls)).toEqual(["POST /work-items/w1/pause"]));
    expect(await screen.findByText("Removed from the queue.")).toBeInTheDocument();
  });

  it("a Cancel while the pause is still being answered does not let the answer close the screen under it (Kraft-9d8b2.54)", async () => {
    let answer = () => {};
    const gate = new Promise<void>((r) => (answer = r));
    stubFetch({ "GET /work-items/w1": [200, item("running")], "GET /work-items/w1/compare": [200, { files: [] }], "GET /work-items/w1/sessions/s1/log": [200, { lines: [] }] });
    const plain = (globalThis.fetch as unknown as (u: string, i?: RequestInit) => Promise<Response>);
    vi.stubGlobal("fetch", vi.fn(async (u: string, i?: RequestInit) => (String(u).endsWith("/pause") ? (await gate, new Response("{}", { status: 200 })) : plain(u, i))));
    render(
      <MemoryRouter initialEntries={["/", "/work-items/w1"]} initialIndex={1}>
        <Routes><Route path="/work-items/:id" element={<><Item /><Where /></>} /><Route path="*" element={<Where />} /></Routes>
        <Toaster />
      </MemoryRouter>,
    );
    await userEvent.click(await screen.findByRole("button", { name: "Pause" }));
    await userEvent.click(screen.getByRole("button", { name: "Pause now" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    answer();
    expect(await screen.findByText("Paused at verification.")).toBeInTheDocument();
    expect(where()).toBe("/work-items/w1");
  });

  it("keeps a refusal inside the sheet and the sheet open", async () => {
    mount(item("running"), "/work-items/w1", { "POST /work-items/w1/pause": [409, { detail: "work item is already paused" }] });
    await userEvent.click(await screen.findByRole("button", { name: "Pause" }));
    await userEvent.click(screen.getByRole("button", { name: "Pause now" }));
    expect(await inlineAlert()).toHaveTextContent("already paused");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });
});

describe("Steer (C.8, R66)", () => {
  it("on a running item says it pauses, then pauses and resumes with the note, in that order", async () => {
    const calls = mount(item("running"), "/work-items/w1?compose=steer");
    expect(await screen.findByText(/Steering pauses the item\. The running attempt on verification stops now/)).toBeInTheDocument();
    const send = screen.getByRole("button", { name: "Send steer" });
    await userEvent.click(send);
    expect(screen.getByText("Write something first.")).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST")).toEqual([]);
    await userEvent.type(screen.getByRole("textbox", { name: "Your note" }), "skip the flaky suite");
    await userEvent.click(send);
    await waitFor(() => expect(calls.filter((c) => c.method === "POST")).toEqual([
      { method: "POST", path: "/work-items/w1/pause", body: {} },
      { method: "POST", path: "/work-items/w1/resume", body: { steer: "skip the flaky suite" } },
    ]));
    expect(await screen.findByText(/Steered\. verification is running again\./)).toBeInTheDocument();
  });

  it("calls nothing more when the pause is refused, and stays on the composer", async () => {
    const calls = mount(item("running"), "/work-items/w1?compose=steer", { "POST /work-items/w1/pause": [409, { detail: "work item is not running" }] });
    await userEvent.type(await screen.findByRole("textbox", { name: "Your note" }), "x");
    await userEvent.click(screen.getByRole("button", { name: "Send steer" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("not running");
    expect(posts(calls)).toEqual(["POST /work-items/w1/pause"]);
  });

  it("when the pause went through and the resume is refused: leaves it paused and says so", async () => {
    const calls = mount(item("running"), "/work-items/w1?compose=steer", { "POST /work-items/w1/resume": [409, { detail: "no agent task is paused" }] });
    await userEvent.type(await screen.findByRole("textbox", { name: "Your note" }), "x");
    await userEvent.click(screen.getByRole("button", { name: "Send steer" }));
    expect(await screen.findByText("Paused, but the steer was not sent: no agent task is paused")).toBeInTheDocument();
    expect(posts(calls)).toEqual(["POST /work-items/w1/pause", "POST /work-items/w1/resume"]);
  });

  it("on a paused item only resumes with the note", async () => {
    const calls = mount(item("paused"), "/work-items/w1?compose=steer");
    expect(await screen.findByText(/the item resumes with it/)).toBeInTheDocument();
    await userEvent.type(screen.getByRole("textbox", { name: "Your note" }), "go on");
    await userEvent.click(screen.getByRole("button", { name: "Send steer" }));
    await waitFor(() => expect(calls.filter((c) => c.method === "POST")).toEqual([{ method: "POST", path: "/work-items/w1/resume", body: { steer: "go on" } }]));
  });
});

describe("the other composers (C.7)", () => {
  const gateItem = () => item("needs_you", stop("gate", { node: "plan_approval" }), { pending_gate: "plan_approval", current_node_id: "plan_approval" });

  it("Reject names its target and needs a note", async () => {
    const calls = mount(gateItem(), "/work-items/w1?compose=reject");
    // The target is said once, in the help line.
    expect(await screen.findByText(/Sends your note back to plan, with your note/)).toBeInTheDocument();
    expect(screen.queryByText(/Goes back to/)).not.toBeInTheDocument();
    const send = screen.getByRole("button", { name: "Request changes" });
    await userEvent.click(send);
    expect(screen.getByText("Write what needs to change first.")).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST")).toEqual([]);
    await userEvent.type(screen.getByRole("textbox"), "the plan skips the cache bound");
    await userEvent.click(send);
    await waitFor(() => expect(calls.filter((c) => c.method === "POST")).toEqual([{ method: "POST", path: "/work-items/w1/gates/plan_approval/reject", body: { note: "the plan skips the cache bound" } }]));
  });

  it("Answer quotes the question and resumes with the answer", async () => {
    const calls = mount(item("needs_you", stop("question"), { needs_context_question: "Allow the change?" }), "/work-items/w1?compose=answer");
    expect(await screen.findByText(/Allow the change\?/)).toBeInTheDocument();
    await userEvent.type(screen.getByRole("textbox"), "Allow it");
    await userEvent.click(screen.getByRole("button", { name: "Send and resume" }));
    await waitFor(() => expect(lastPost(calls)).toEqual({ method: "POST", path: "/work-items/w1/resume", body: { steer: "Allow it" } }));
  });

  it("Answer opens with an advising agent's suggestion and sends it as advised", async () => {
    const suggested = { ask_id: "ask_1", text: "use postgres", agent: { harness: "claude-code", name: "reviewer", session: "s1" } };
    const calls = mount(item("needs_you", stop("question"), { needs_context_question: "Which db?", agent_answer: suggested }), "/work-items/w1?compose=answer");
    expect(await screen.findByRole("textbox")).toHaveValue("use postgres");
    await userEvent.click(screen.getByRole("button", { name: "Send and resume" }));
    await waitFor(() => expect(lastPost(calls)).toEqual({ method: "POST", path: "/work-items/w1/resume", body: { steer: "use postgres", advised: "ask_1" } }));
  });

  // R12b-13: each opened with the focus on <body>.
  it.each(["steer", "reject", "answer", "cancel", "complete"])("%s opens with the focus in its box", async (kind) => {
    mount(kind === "reject" ? gateItem() : item("running"), `/work-items/w1?compose=${kind}`, { "GET /work-items/w1/cancel-preview": [404, { detail: "not here" }] });
    expect(await screen.findByRole("textbox")).toHaveFocus();
  });

  it.each([
    ["its own address", "/work-items/w1?chat=1"],
    ["the escalate composer's old address", "/work-items/w1?compose=escalate"],
  ])("shows the agent chat at %s, its reply box pinned, in place of the composer", async (_n, path) => {
    const calls = mount(item("failed", stop("failed"), { chat: chat({ turns: [turn({ message: "Why did lint fail?" })] }) }), path, { "POST /work-items/w1/escalate": [200, {}] });
    const region = await screen.findByRole("region", { name: "Agent chat" });
    expect(region).toHaveClass("is-pinned");
    expect(within(region).getByRole("log", { name: "Conversation" })).toHaveTextContent("Why did lint fail?");
    await userEvent.type(within(region).getByLabelText("Message to the agent"), "Try again.");
    await userEvent.click(within(region).getByRole("button", { name: "Send" }));
    await waitFor(() => expect(lastPost(calls)).toMatchObject({ path: "/work-items/w1/escalate", body: { message: "Try again.", new_thread: false } }));
  });

  it("says the chat's state on the item screen and opens it, once the item has a thread", async () => {
    mount(item("failed", stop("failed"), { chat: chat({ state: "failed", why: "a job was left running", turns: [turn()] }) }));
    const card = await screen.findByRole("region", { name: "The agent chat" });
    expect(card).toHaveTextContent("Agent · failed: a job was left running");
    await userEvent.click(within(card).getByRole("button", { name: "Open the chat" }));
    expect(where()).toBe("/work-items/w1?chat=1");
  });

  it("goes to the chat from Talk to the agent where the server has one", async () => {
    mount(item("failed", stop("failed"), { actions: ["retry", "escalate"], chat: chat() }));
    await userEvent.click(await screen.findByRole("button", { name: "Talk to the agent" }));
    expect(where()).toBe("/work-items/w1?chat=1");
  });

  it("Cancel needs a reason, shows what is kept, and can close the MR", async () => {
    const calls = mount(item("running"), "/work-items/w1?compose=cancel", {
      "GET /work-items/w1/cancel-preview": [200, { running: null, kept: { branch: "kraft/x", worktree: "/w", findings: 2, threads: 1 }, mr: { ref: 142, url: "u", state: "open" }, spend: { spent_usd: 3.72, cap_usd: 10 } }],
    });
    expect(await screen.findByText(/branch kraft\/x, the worktree until it is archived, 2 findings, 1 threads/)).toBeInTheDocument();
    await userEvent.click(await screen.findByRole("switch", { name: "Also close !142 on the forge" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel item" }));
    expect(screen.getByText("Write something first.")).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST")).toEqual([]);
    await userEvent.type(screen.getByRole("textbox", { name: "Reason" }), "wrong repo");
    await userEvent.click(screen.getByRole("button", { name: "Cancel item" }));
    await waitFor(() => expect(lastPost(calls)).toEqual({ method: "POST", path: "/work-items/w1/cancel", body: { reason: "wrong repo", close_mr: true } }));
  });

  // #1343: the cancel screen of a never-started item says nothing was made
  // yet, even though the preview still names the branch it would have had.
  it("Cancel for a never-started item says nothing was made yet, naming no branch or worktree", async () => {
    mount(item("paused", null, { status: "paused", current_node_id: null, worker_sessions: [] }), "/work-items/w1?compose=cancel", {
      "GET /work-items/w1/cancel-preview": [200, { running: null, kept: { branch: "kraft/x", worktree: "/w", findings: 0, threads: 0 }, mr: null, spend: { spent_usd: 0, cap_usd: null } }],
    });
    expect(await screen.findByText("Nothing was made yet, so there is nothing to keep. A cancelled item stays cancelled.")).toBeInTheDocument();
    expect(screen.getByText("Nothing was made yet.")).toBeInTheDocument();
    expect(screen.queryByText(/branch|worktree/)).toBeNull();
  });

  it("Cancel names a GitHub MR with # on the close switch", async () => {
    mount(item("running"), "/work-items/w1?compose=cancel", {
      "GET /work-items/w1/cancel-preview": [200, { running: null, kept: { branch: "kraft/x", worktree: "/w", findings: 2, threads: 1 }, mr: { ref: 142, url: "https://github.com/o/r/pull/142", state: "open" }, spend: { spent_usd: 3.72, cap_usd: 10 } }],
    });
    await screen.findByRole("switch", { name: "Also close #142 on the forge" });
  });

  it("keeps a refusal under the button and the text in the box", async () => {
    mount(gateItem(), "/work-items/w1?compose=reject", { "POST /work-items/w1/gates/plan_approval/reject": [409, { detail: "gate 'plan_approval' is not pending" }] });
    await userEvent.type(await screen.findByRole("textbox"), "no");
    await userEvent.click(screen.getByRole("button", { name: "Request changes" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("is not pending");
    expect(screen.getByRole("textbox")).toHaveValue("no");
  });
});

describe("Raise budget (C.6)", () => {
  const stopped = () => item("needs_you", stop("budget", { reason: "The budget ran out.", scope: "work_item" }));
  it("ends the reason with one full stop, not two (Kraft-9d8b2.55)", async () => {
    mount(stopped());
    await userEvent.click(await screen.findByRole("button", { name: "Raise budget" }));
    const text = screen.getByRole("dialog", { name: "Raise budget" }).textContent ?? "";
    expect(text).toContain("The budget ran out. Raising it applies to this item only");
    expect(text).not.toContain("..");
  });

  it("offers steps above the cap, and raising resumes through the budget route", async () => {
    const calls = mount(stopped());
    await userEvent.click(await screen.findByRole("button", { name: "Raise budget" }));
    const sheet = screen.getByRole("dialog", { name: "Raise budget" });
    expect(sheet).toHaveTextContent("$15");
    await userEvent.click(within(sheet).getByRole("button", { name: /\+\$5/ }));
    await waitFor(() => expect(calls.filter((c) => c.method === "POST")).toEqual([{ method: "POST", path: "/work-items/w1/budget/raise", body: { budget_usd: 15 } }]));
  });
  it("takes a typed amount and refuses a non-amount before calling", async () => {
    const calls = mount(stopped());
    await userEvent.click(await screen.findByRole("button", { name: "Raise budget" }));
    await userEvent.click(screen.getByRole("button", { name: "Set an amount…" }));
    const input = screen.getByLabelText("Budget in dollars", { selector: "input" });
    expect(input).toHaveAttribute("inputmode", "decimal");
    await userEvent.clear(input);
    await userEvent.type(input, "0{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("above 0");
    expect(posts(calls)).toEqual([]);
    // r12 review: Number() took "Infinity", which removed the cap.
    for (const typed of ["Infinity", "1,000"]) {
      await userEvent.clear(input);
      await userEvent.type(input, `${typed}{Enter}`);
      await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("like 1000 or 1.5"));
      expect(posts(calls)).toEqual([]);
    }
    await userEvent.clear(input);
    await userEvent.type(input, "25{Enter}");
    await waitFor(() => expect(lastPost(calls)).toEqual({ method: "POST", path: "/work-items/w1/budget/raise", body: { budget_usd: 25 } }));
  });
  it("does not offer a raise for a time cap: Retry is the way on", async () => {
    mount(item("needs_you", stop("cap", { reason: "Running time hit its 8h cap" })));
    expect(await screen.findByRole("button", { name: "Retry" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Raise/ })).toBeNull();
  });
});

describe("the question card (PH-12)", () => {
  it("draws a speech bubble before its title", async () => {
    mount(item("needs_you", stop("question"), { needs_context_question: "Allow the change?" }));
    const card = await screen.findByRole("region", { name: "Needs you" });
    expect(card.querySelector(".ph-statecard-title svg.lucide-message-square")).not.toBeNull();
  });
});

describe("⋮ (C.5)", () => {
  it("lists what the bar does not and acts", async () => {
    const calls = mount(item("running", null, { mr_ref: { number: 142, url: "https://forge/142" } }), "/work-items/w1", { "POST /work-items/w1/duplicate": [200, { id: "w2", status: "paused" }], "GET /work-items/w2": [200, item("paused", null, { id: "w2" })] });
    await userEvent.click(await screen.findByRole("button", { name: "More actions" }));
    const sheet = screen.getByRole("dialog");
    const labels = within(sheet).getAllByRole("button").map((b) => b.textContent);
    // No Escalate: /escalate refuses a running item.
    expect(labels).toEqual(["Item settings", "Open MR !142", "Duplicate", "Mark complete…", "Cancel item…"]);
    await userEvent.click(within(sheet).getByRole("button", { name: "Duplicate" }));
    await waitFor(() => expect(where()).toBe("/work-items/w2"));
    expect(posts(calls)).toEqual(["POST /work-items/w1/duplicate"]);
  });
  it("sends Cancel item… to its composer", async () => {
    mount(item("running"), "/work-items/w1", { "GET /work-items/w1/cancel-preview": [200, { running: null, kept: { branch: "b", worktree: "/w", findings: 0, threads: 0 }, mr: null, spend: { spent_usd: 0, cap_usd: null } }] });
    await userEvent.click(await screen.findByRole("button", { name: "More actions" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel item…" }));
    await waitFor(() => expect(where()).toBe("/work-items/w1?compose=cancel"));
  });
});

describe("a gate in the chain reads its rounds, not the page's events (R15b-03)", () => {
  const ended = (outcome: string, by: string | null) => ({ n: 1, requested_at: "t", ended_at: "t", outcome, by, note: null, sent_to: null, verdict: null, reopened: false, reviewer: null, review: null, threads: { total: 0, open: 0, by_label: { must_fix: 0, question: 0, nit: 0 } }, first_threads: [] });
  it.each([
    ["skipped", ended("skipped", null), "skipped", "approved"],
    ["approved by you", ended("approved", "human"), "approved", "agent"],
    ["approved by the assistant, not by an agent", ended("approved", "assistant"), "approved", "agent"],
    ["approved by an agent", ended("approved", "agent"), "approved by an agent", "skipped"],
  ])("reads %s in its row", async (_, round, words, not) => {
    mount(item("running", null, { gate_rounds: { plan_approval: [round] } }), "/work-items/w1");
    await userEvent.click(await screen.findByRole("button", { name: "2 done" }));
    const row = await screen.findByRole("button", { name: /approve plan/ });
    expect(row).toHaveTextContent(words);
    expect(row).not.toHaveTextContent(not);
  });
});

describe("the failed card's cause (R15b-01)", () => {
  const green = { passed: true, scopes: [{ command: "just test", scope: "**", passed: true, exit_code: 0, session_id: "s1" }] };
  const sheetLabels = async () => {
    await userEvent.click(await screen.findByRole("button", { name: "More actions" }));
    return within(screen.getByRole("dialog")).getAllByRole("button").map((b) => b.textContent);
  };

  it("a refused forge credential says what to run and where, with the work kept, and no cause token or settings detour", async () => {
    mount(item("failed", stop("failed", { facts: { cause: "forge_auth" } }), { branch: "kraft/x-w1", test_result: green }), "/work-items/w1", { "GET /work-items/w1/compare": [200, { files: [{ path: "a.py", insertions: 1, deletions: 0, touched_by: [], viewed: false }] }] });
    const card = await screen.findByRole("region", { name: "Failed" });
    await waitFor(() => expect(card).toHaveTextContent("work keptbranch kraft/x-w1 · 1 file · tests passing"));
    expect(card).toHaveTextContent("Sign the forge CLI in on the server's machine: gh auth login, or glab auth login for GitLab. If git itself can't authenticate, check its credentials there too (gh auth setup-git, your SSH key or credential helper). Then Retry.");
    expect(within(card).getByText("gh auth login").tagName).toBe("CODE");
    expect(card).not.toHaveTextContent("forge_auth");
    expect(card).not.toHaveTextContent("cause");
    expect(await sheetLabels()).not.toContain("Check the repo settings");
  });

  it.each([
    ["an https address", "https://github.com/orgs/a/sso?x=1", true],
    ["a control character", "https://github.com/sso\u0007bell", false],
  ])("an sso_url of %s: the address is the hint's last words and a link, once, not a fact", async (_name, sso_url, safe) => {
    mount(item("failed", stop("failed", { facts: { cause: "forge_auth", sso_url } })));
    const card = await screen.findByRole("region", { name: "Failed" });
    expect(card).not.toHaveTextContent("single sign-on fact");
    if (!safe) return expect(within(card).queryByRole("link")).toBeNull();
    const link = within(card).getByRole("link", { name: sso_url });
    expect(link).toHaveAttribute("href", sso_url);
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(card.querySelector(".ph-statecard-fix")!.textContent).toBe(`Open this address to authorize the forge CLI's token for single sign-on, then Retry: ${sso_url}`);
    expect(card.textContent!.split(sso_url).length).toBe(2);
  });

  it("any other infrastructure stop offers the repo settings from the ⋮ sheet, and no forge login words", async () => {
    mount(item("failed", stop("infra", { facts: { cause: "git" } })));
    const card = await screen.findByRole("region", { name: "Failed" });
    expect(card).not.toHaveTextContent("gh auth login");
    expect(card).not.toHaveTextContent("git");
    expect(await sheetLabels()).toContain("Check the repo settings");
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Check the repo settings" }));
    await waitFor(() => expect(where()).toBe("/settings/repos/%2Fcode%2Fkraft-plugins"));
  });
});

describe("pair actions that call straight through", () => {
  it.each([
    ["paused mid-chain → Resume", item("paused"), "Resume", "POST /work-items/w1/resume"],
    ["failed → Retry from the failed node", item("failed", stop("failed")), "Retry", "POST /work-items/w1/retry"],
    ["MR closed → Reopen", item("needs_you", stop("mr_closed", { facts: { ref: 142 } })), "Reopen MR", "POST /work-items/w1/reopen-mr"],
  ])("%s", async (_n, it, label, call) => {
    const calls = mount(it);
    await userEvent.click(await screen.findByRole("button", { name: label }));
    await waitFor(() => expect(posts(calls)).toEqual([call]));
  });
  it.each([
    ["on a node", item("failed", stop("failed", { task: "verification.review.code_review" })), "verification.review.code_review"],
    // Inside a group the stop is on a body node: the retry names its task's whole path, not the group.
    ["inside a group", item("failed", stop("failed", { node: "slices.verification", task: "slices.verification.run.work" }), { chain_definition: { template_id: "d", nodes: SLICED }, current_node_id: "slices.verification" }), "slices.verification.run.work"],
  ])("Retry sends the failed node's path, %s", async (_n, it, path) => {
    const calls = mount(it);
    await userEvent.click(await screen.findByRole("button", { name: "Retry" }));
    await waitFor(() => expect(lastPost(calls)?.body).toEqual({ path }));
  });
  it("a gate stop goes to the review, and Request changes… to its composer", async () => {
    mount(item("needs_you", stop("gate", { node: "plan_approval" }), { pending_gate: "plan_approval", current_node_id: "plan_approval" }));
    await userEvent.click(await screen.findByRole("button", { name: "Request changes…" }));
    await waitFor(() => expect(where()).toBe("/work-items/w1?compose=reject"));
  });
});

describe("raising the cap that stopped the item (R73)", () => {
  const limit = (over = {}) => ({ path: "", key: "time_cap_minutes", value: 480, maximum: 1440, ...over });
  const capped = (l?: unknown) => item("needs_you", { ...stop("cap", { reason: "Running time hit its 8h cap" }), ...(l ? { limit: l } : {}) } as WorkItemStop);
  const sent = (calls: Call[]) => calls.filter((c) => c.method !== "GET").map((c) => `${c.method} ${c.path}`);
  const openSheet = async () => {
    await userEvent.click(await screen.findByRole("button", { name: "Raise cap" }));
    return screen.findByRole("dialog");
  };
  const type = async (v: string) => {
    const box = screen.getByLabelText("Raise the running time cap", { selector: "input" });
    await userEvent.clear(box);
    await userEvent.type(box, `${v}{Enter}`);
  };

  it("?raise=1, from the board's Raise cap, opens the sheet over the item, and Back lands on the item", async () => {
    mount(capped(limit()), "/work-items/w1?raise=1");
    expect(await screen.findByRole("dialog", { name: /Raise the running time cap/ })).toBeInTheDocument();
    expect(where()).toBe("/work-items/w1");
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(await screen.findByRole("button", { name: "Raise cap" })).toBeInTheDocument();
  });

  it("?raise=1 on a stop the item cannot raise shows its card and no sheet", async () => {
    mount(capped(), "/work-items/w1?raise=1");
    expect(await screen.findByRole("button", { name: "Retry" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("without stop.limit a cap stop keeps Steer and Retry and offers no raise", async () => {
    mount(capped());
    expect(await screen.findByRole("button", { name: "Retry" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Steer" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Raise/ })).toBeNull();
  });

  // R14b-08: "Now 1 minutes"; R14b-06: a phone shows the digit keyboard for an amount.
  it.each([
    ["minutes", limit(), "Now 480 minutes of running time.", "numeric"],
    ["one minute", limit({ value: 1 }), "Now 1 minute of running time.", "numeric"],
    ["one attempt", limit({ path: "verification", key: "max_attempts", value: 1 }), "Now 1 attempt on verification.", "numeric"],
  ])("with stop.limit the bar is Steer and Raise cap, and the sheet shows the value and the maximum: %s", async (_n, l, now, mode) => {
    mount(capped(l));
    expect(await screen.findByRole("button", { name: "Steer" })).toBeInTheDocument();
    const dialog = await openSheet();
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
    expect(dialog).toHaveTextContent(`${now} The policy maximum is 1440.`);
    expect(within(dialog).getByRole("textbox")).toHaveAttribute("inputmode", mode);
    expect(within(dialog).getByRole("textbox")).toHaveValue(String(l.value));
    expect(within(dialog).getByRole("button", { name: "Save & retry" })).toBeInTheDocument();
  });

  it("says there is no policy maximum when the server sends none", async () => {
    mount(capped(limit({ maximum: null })));
    expect(await openSheet()).toHaveTextContent("The policy sets no maximum.");
  });

  it("Save & retry patches the item's own policy, then retries, in that order", async () => {
    const calls = mount(capped(limit()));
    await openSheet();
    await type("600");
    await waitFor(() => expect(sent(calls)).toEqual(["PATCH /work-items/w1", "POST /work-items/w1/retry"]));
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({ policy: { time_cap_minutes: 600 } });
    expect(calls.find((c) => c.path === "/work-items/w1/retry")!.body).toEqual({});
  });

  it("a node's own limit goes under policy.paths", async () => {
    const calls = mount(capped(limit({ path: "verification", key: "max_attempts", value: 3 })));
    await userEvent.click(await screen.findByRole("button", { name: "Raise cap" }));
    const box = screen.getByLabelText("Raise the attempts cap", { selector: "input" });
    await userEvent.clear(box);
    await userEvent.type(box, "5{Enter}");
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ policy: { paths: { verification: { max_attempts: 5 } } } }));
  });

  it("a raise keeps the item's other policy overrides, item-wide and on every path", async () => {
    const policy_override = { budget_usd: 5, max_attempts: 4, paths: { verification: { timeout_minutes: 30 }, review: { max_attempts: 2 } } };
    const calls = mount({ ...capped(limit()), policy_override });
    await openSheet();
    await type("600");
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ policy: { ...policy_override, time_cap_minutes: 600 } }));
  });

  it("a number that is not above the current value, or above the maximum, is refused before any call", async () => {
    const calls = mount(capped(limit()));
    await openSheet();
    await type("480");
    expect(await screen.findByRole("alert")).toHaveTextContent("above the current 480");
    await type("2000");
    expect(await screen.findByRole("alert")).toHaveTextContent("The policy maximum is 1440.");
    await type("many");
    expect(await screen.findByRole("alert")).toHaveTextContent("whole number");
    expect(sent(calls)).toEqual([]);
  });

  it.each([["hex", "0x10"], ["an exponent", "1e3"], ["a decimal", "600.5"]])("a whole-number cap refuses %s, which Number() would have read", async (_, typed) => {
    const calls = mount(capped(limit()));
    await openSheet();
    await type(typed);
    expect(await screen.findByRole("alert")).toHaveTextContent("Enter a whole number of");
    expect(sent(calls)).toEqual([]);
  });

  // The policy budget_usd stop reads dollars as the budget sheet does, not with Number() (R13b-01).
  describe("a policy budget_usd stop", () => {
    const budgeted = () => item("needs_you", { ...stop("budget", { reason: "budget_usd reached: $0.05 spent in the work item, cap $0.05" }), limit: limit({ key: "budget_usd", value: 0.05, maximum: null }) } as WorkItemStop);
    const typeCap = async (v: string) => {
      await userEvent.click(await screen.findByRole("button", { name: "Raise budget" }));
      const box = screen.getByLabelText("Raise the budget cap", { selector: "input" });
      expect(box).toHaveAttribute("inputmode", "decimal");
      await userEvent.clear(box);
      await userEvent.type(box, `${v}{Enter}`);
    };

    it("reads 0,5 as fifty cents", async () => {
      const calls = mount(budgeted());
      await typeCap("0,5");
      await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ policy: { budget_usd: 0.5 } }));
    });

    it.each([["hex", "0x10"], ["an exponent", "1e3"], ["an ambiguous 1,000", "1,000"]])("refuses %s with the hint, before any call", async (_, typed) => {
      const calls = mount(budgeted());
      await typeCap(typed);
      expect(await screen.findByRole("alert")).toHaveTextContent("Type the amount plainly, like 1000 or 1.5.");
      expect(sent(calls)).toEqual([]);
    });
  });

  it("a refused patch shows the server's words and does not retry", async () => {
    const calls = mount(capped(limit()), "/work-items/w1", { "PATCH /work-items/w1": [422, { detail: "time_cap_minutes exceeds the policy maximum 480" }] });
    await openSheet();
    await type("600");
    expect(await screen.findByRole("alert")).toHaveTextContent("exceeds the policy maximum 480");
    expect(sent(calls)).toEqual(["PATCH /work-items/w1"]);
  });

  it("a retry refused after the patch says the value was raised", async () => {
    const calls = mount(capped(limit()), "/work-items/w1", { "POST /work-items/w1/retry": [409, { detail: "already running" }] });
    await openSheet();
    const reads = () => calls.filter((c) => c.method === "GET" && c.path === "/work-items/w1").length;
    const before = reads();
    await type("600");
    expect(await inlineAlert()).toHaveTextContent("Raised to 600, but the retry was refused: already running");
    expect(reads()).toBeGreaterThan(before);
    expect(sent(calls)).toEqual(["PATCH /work-items/w1", "POST /work-items/w1/retry"]);
  });

  it("a stop.limit on a stop that is neither a cap nor a budget draws nothing", async () => {
    mount(item("needs_you", { ...stop("question"), limit: limit() } as WorkItemStop));
    await screen.findAllByText(/./);
    expect(screen.queryByRole("button", { name: /^Raise/ })).toBeNull();
  });
});

describe("a budget stop the item cannot raise", () => {
  // The daily cap: the item is under its own $10, so /budget/raise would answer 409.
  const daily = () => item("needs_you", stop("budget", { reason: "budget cap reached: $50.00 spent on today, across every work item, cap $50.00.", scope: "daily" }), { budget_cap: { cap_usd: 10, source: "policy", spent_usd: 2 } });

  it("offers Retry, not Raise budget, and says where the cap is raised", async () => {
    const calls = mount(daily());
    expect(await screen.findByRole("button", { name: "Retry" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Raise/ })).toBeNull();
    expect(screen.getByText(/The item can't raise this cap/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(posts(calls)).toEqual(["POST /work-items/w1/retry"]));
  });

  it("opens no raise sheet when one is asked for anyway", async () => {
    mount(daily(), { pathname: "/work-items/w1", state: { phSheet: "raise" } });
    expect(await screen.findByRole("button", { name: "Retry" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("raising a policy budget_usd that stopped the item (Kraft-9d8b2.59)", () => {
  const policyStop = () => item("needs_you", { ...stop("budget", { reason: "budget_usd reached: $10.00 spent in the work item, cap $10.00." }), limit: { path: "", key: "budget_usd", value: 10, maximum: 25 } } as WorkItemStop);
  const sent = (calls: Call[]) => calls.filter((c) => c.method !== "GET").map((c) => `${c.method} ${c.path}`);

  it("Raise budget opens the dollar sheet that patches the policy and retries, not the +$5 sheet", async () => {
    const calls = mount(policyStop());
    const raise = await screen.findByRole("button", { name: "Raise budget" });
    expect(screen.queryByRole("button", { name: /^Raise the/ })).toBeNull();
    await userEvent.click(raise);
    const sheet = await screen.findByRole("dialog", { name: "Raise the budget cap" });
    expect(sheet).toHaveTextContent("Now $10. The policy maximum is $25.");
    expect(screen.queryByRole("button", { name: /\+\$5/ })).toBeNull();
    const box = screen.getByLabelText("Raise the budget cap", { selector: "input" });
    await userEvent.clear(box);
    await userEvent.type(box, "12.5{Enter}");
    await waitFor(() => expect(sent(calls)).toEqual(["PATCH /work-items/w1", "POST /work-items/w1/retry"]));
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({ policy: { budget_usd: 12.5 } });
  });

  it("refuses a figure above the policy maximum before calling", async () => {
    const calls = mount(policyStop());
    await userEvent.click(await screen.findByRole("button", { name: "Raise budget" }));
    const box = await screen.findByLabelText("Raise the budget cap", { selector: "input" });
    await userEvent.clear(box);
    await userEvent.type(box, "30{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("The policy maximum is $25.");
    expect(sent(calls)).toEqual([]);
  });

  it("a raise asked for on arrival lands on the same sheet", async () => {
    mount(policyStop(), { pathname: "/work-items/w1", state: { phSheet: "raise" } });
    expect(await screen.findByRole("dialog", { name: "Raise the budget cap" })).toBeInTheDocument();
  });
});

void act;

import { act, render as rtlRender, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { GateRound } from "../../../types";
import { acceptWrites, detail, holdFetch, SLICED, stubFetch, V1 } from "../testkit";
import type { ItemDetail } from "../useItem";
import { GateBody, GateFooter, THREADS_LEFT_OUT } from "./GatePane";

/** The writes these pages send; any other write is refused. */
const WRITES = acceptWrites("POST /work-items/w1/gates/plan_approval/approve", "POST /work-items/w1/gates/plan_approval/reject");

afterEach(() => vi.unstubAllGlobals());
const gate = V1[1];
const pending = detail({ current_node_id: "plan_approval", pending_gate: "plan_approval", gate_artifact: ".engineering/plans/p.md", display_status: "needs_you" });
/** A round of plan_approval, as the server reads it from the events. */
const round = (n: number, over: Partial<GateRound> = {}): GateRound => ({ n, requested_at: "t", ended_at: "t", outcome: "approved", by: "human", note: null, sent_to: null, verdict: null, reopened: false, reviewer: null, review: null, threads: { total: 0, open: 0, by_label: { must_fix: 0, question: 0, nit: 0 } }, first_threads: [], ...over });
const rounds = (...rs: GateRound[]) => ({ gate_rounds: { plan_approval: rs } });

let where = "";
const Where = () => {
  const l = useLocation();
  where = l.pathname + l.search;
  return null;
};
// The footer navigates (W8's review page), so it renders inside a router.
const render = (ui: ReactElement) => rtlRender(<MemoryRouter initialEntries={["/work-items/w1"]}>{ui}<Where /></MemoryRouter>);

describe("GateFooter", () => {
  it.each([
    ["approves the gate", undefined, {}],
    ["approves the final review with the head the item shows", "A", { head: "A" }],
  ])("%s", async (_name, review_head, sent) => {
    const calls = stubFetch(WRITES);
    const reload = vi.fn();
    render(<GateFooter item={{ ...pending, review_head }} gate={gate} reload={reload} onRead={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(reload).toHaveBeenCalled());
    expect(calls.filter((c) => c.method === "POST")).toEqual([{ method: "POST", path: "/work-items/w1/gates/plan_approval/approve", body: sent }]);
  });

  it("rejects only with a note, naming where it goes back to", async () => {
    const calls = stubFetch(WRITES);
    render(<GateFooter item={pending} gate={gate} reload={() => {}} onRead={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Request changes…" }));
    const card = screen.getByRole("group", { name: "Request changes: approve plan" });
    expect(card).toHaveTextContent("Sends your note back to plan");
    // Pressed with no note it says what is missing, and sends nothing.
    await userEvent.click(screen.getByRole("button", { name: "Request changes" }));
    expect(screen.getByText("Write what needs to change first.")).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST")).toEqual([]);
    await userEvent.type(screen.getByLabelText("Why (the next agent reads it)"), "Add the invalidation story.");
    await userEvent.click(screen.getByRole("button", { name: "Request changes" }));
    await waitFor(() => expect(calls.filter((c) => c.method === "POST")).toEqual([{ method: "POST", path: "/work-items/w1/gates/plan_approval/reject", body: { note: "Add the invalidation story." } }]));
  });

  // Escape closes an empty note as Cancel does; one with text in it stays, text and all (R11b-02).
  it.each(["Cancel", "Escape"])("moves focus into the note on Request changes…, and back to Request changes… on %s (R7b-10)", async (how) => {
    render(<GateFooter item={pending} gate={gate} reload={() => {}} onRead={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Request changes…" }));
    expect(screen.getByLabelText("Why (the next agent reads it)")).toHaveFocus();
    if (how === "Cancel") await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    else await userEvent.keyboard("{Escape}");
    expect(screen.getByRole("button", { name: "Request changes…" })).toHaveFocus();
  });

  it("keeps a note with text in it on Escape (R11b-02)", async () => {
    render(<GateFooter item={pending} gate={gate} reload={() => {}} onRead={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Request changes…" }));
    await userEvent.keyboard("The spec misses the cache eviction policy.{Escape}");
    expect(screen.getByLabelText("Why (the next agent reads it)")).toHaveValue("The spec misses the cache eviction policy.");
  });

  it("rejects on ⌘↵ from the note, and not before there is one", async () => {
    const calls = stubFetch(WRITES);
    render(<GateFooter item={pending} gate={gate} reload={() => {}} onRead={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Request changes…" }));
    const note = screen.getByLabelText("Why (the next agent reads it)");
    await userEvent.click(note);
    await userEvent.keyboard("{Meta>}{Enter}{/Meta}");
    expect(calls.filter((c) => c.method === "POST")).toEqual([]);
    await userEvent.type(note, "Add the invalidation story.");
    await userEvent.keyboard("{Meta>}{Enter}{/Meta}");
    await waitFor(() => expect(calls.filter((c) => c.method === "POST")).toEqual([{ method: "POST", path: "/work-items/w1/gates/plan_approval/reject", body: { note: "Add the invalidation story." } }]));
  });

  it("keeps an approval the server refuses on the footer, with its reason, and reloads nothing", async () => {
    stubFetch({ "POST /work-items/w1/gates/plan_approval/approve": [409, { detail: "gate 'plan_approval' is not pending" }] });
    const reload = vi.fn();
    render(<GateFooter item={pending} gate={gate} reload={reload} onRead={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("is not pending");
    expect(screen.getByRole("button", { name: "Approve" })).toBeEnabled();
    expect(reload).not.toHaveBeenCalled();
  });

  it("keeps the reject composer and its note when the server refuses, saying why", async () => {
    stubFetch({ "POST /work-items/w1/gates/plan_approval/reject": [409, { detail: "no fix rounds left" }] });
    const reload = vi.fn();
    render(<GateFooter item={pending} gate={gate} reload={reload} onRead={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Request changes…" }));
    await userEvent.type(screen.getByLabelText("Why (the next agent reads it)"), "Add the invalidation story.");
    await userEvent.click(screen.getByRole("button", { name: "Request changes" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("no fix rounds left");
    expect(screen.getByRole("group", { name: "Request changes: approve plan" })).toBeInTheDocument();
    expect(screen.getByLabelText("Why (the next agent reads it)")).toHaveValue("Add the invalidation story.");
    expect(reload).not.toHaveBeenCalled();
  });

  it("opens the gate's document from Read", async () => {
    const onRead = vi.fn();
    render(<GateFooter item={pending} gate={gate} reload={() => {}} onRead={onRead} />);
    await userEvent.click(screen.getByRole("button", { name: /Read p\.md/ }));
    expect(onRead).toHaveBeenCalled();
  });

  it("reviews changes on the review page: the gate's document first while it is pending (W8)", async () => {
    const { unmount } = render(<GateFooter item={pending} gate={gate} reload={() => {}} onRead={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Review gate" }));
    expect(where).toBe("/work-items/w1/review?gate=plan_approval&doc=1");
    unmount();
    render(<GateFooter item={detail({ gate_artifact: null })} gate={gate} reload={() => {}} onRead={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Review gate" }));
    expect(where).toBe("/work-items/w1/review?gate=plan_approval");
  });
});

describe("GateBody", () => {
  it("says who passed a gate, and what a pending one decides on", async () => {
    stubFetch();
    const { unmount } = render(<GateBody item={detail(rounds(round(1, { by: "agent" })))} version="1" gate={gate} />);
    expect(screen.getByText("passed · auto")).toBeInTheDocument();
    expect(screen.queryByText("decides on")).toBeNull();
    unmount();
    const { unmount: unmount2 } = render(<GateBody item={pending} version="1" gate={gate} />);
    expect(screen.getByText("waiting for you")).toBeInTheDocument();
    expect(screen.getByText("p.md")).toBeInTheDocument();
    // The node it rejects to by its name, as the footer says it.
    expect(screen.getByText("reject to").nextElementSibling).toHaveTextContent(/^plan$/);
    unmount2();
    const far = { ...pending, chain_definition: { ...pending.chain_definition, nodes: V1.map((n) => (n.id === "plan_approval" ? { ...n, reject_to: "merge_request" } : n)) } };
    render(<GateBody item={far} version="1" gate={gate} />);
    expect(screen.getByText("reject to").nextElementSibling).toHaveTextContent(/^merge request$/);
  });

  // R14b-05: a skipped gate on a finished item was "not reached", though the item had passed it.
  const skipped = round(1, { outcome: "skipped", by: null });
  it.each([
    ["skipped", rounds(skipped), "skipped"],
    ["skipped, then decided on a retry", rounds(skipped, round(2)), "passed · you"],
    ["another gate's skip", { gate_rounds: { final_review: [skipped] } }, "not reached"],
    // A run inside a later group stands at `slices.<node>`: the gate before it is behind it.
    ["behind a run inside a group", { display_status: "running", chain_definition: { template_id: "d", nodes: SLICED }, current_node_id: "slices.implementation" }, "passed"],
  ] as [string, Partial<ItemDetail>, string][])("a gate that is %s", (_n, over, status) => {
    stubFetch();
    render(<GateBody item={detail({ display_status: "done", current_node_id: null, ...over })} version="1" gate={gate} />);
    expect(screen.getByText("status").nextElementSibling).toHaveTextContent(status);
  });

  const scope = (n: number, passed: boolean, name = `s${n}/**`, targeted?: true) => ({ command: `cmd${n}`, scope: name, passed, exit_code: passed ? 0 : 1, session_id: `sess${n}`, ...(targeted && { targeted }) });
  it.each([
    ["no run: no tests line", null, null],
    ["every scope passed", { passed: true, scopes: [scope(1, true), scope(2, true), scope(3, true)] }, "✓ 3 scopes"],
    ["one of three failed, named and linked to its log", { passed: false, scopes: [scope(1, true), scope(2, false, "backend/**"), scope(3, true)] }, "✗ 1 of 3 scopes · cmd2"],
    ["every scope passed, all targeted", { passed: true, scopes: [scope(1, true, "s1/**", true), scope(2, true, "s2/**", true), scope(3, true, "s3/**", true)] }, "✓ 3 scopes (targeted)"],
    ["every scope passed, one of three targeted", { passed: true, scopes: [scope(1, true, "s1/**", true), scope(2, true), scope(3, true)] }, "✓ 3 scopes (1 targeted)"],
  ])("tests line: %s", async (_name, test_result, line) => {
    stubFetch();
    render(<GateBody item={{ ...pending, test_result }} version="1" gate={gate} />);
    if (line === null) return expect(screen.queryByText("tests")).toBeNull();
    expect(screen.getByText("tests").nextElementSibling).toHaveTextContent(line);
    if (line.startsWith("✗")) expect(screen.getByRole("link", { name: "cmd2" })).toHaveAttribute("href", "/api/work-items/w1/sessions/sess2/log?format=text");
    else expect(screen.queryByRole("link", { name: /\*\*/ })).toBeNull();
  });

  // plan_approval asked, sent back with a long note, asked again, approved: what 510ysadf did (its note was about 700 characters).
  const LONG = "The plan skips the invalidation story. Add a section on what happens when git_scan sees a blob_sha change mid-query. ".repeat(6).trim();
  const sentBack = round(1, { outcome: "rejected", by: "assistant", note: LONG, sent_to: "plan" });
  const twice = rounds(sentBack, round(2, { by: "assistant" }));

  const waiting = rounds(sentBack, round(2, { outcome: "pending", by: null, ended_at: null }));
  const historyHead = () => screen.queryByRole("heading", { name: /^History/ });

  // "now" is for a round still waiting: an ended newest round is not "now".
  it.each([
    ["the newest still waiting is now", waiting, ["Round 2 · now", "Round 1"]],
    ["an ended newest is not", twice, ["Round 2", "Round 1"]],
  ])("lists every round newest first: %s", (_name, over, labels) => {
    stubFetch();
    render(<GateBody item={detail(over)} version="1" gate={gate} />);
    expect(screen.getByRole("heading", { name: "History · 2 rounds" })).toBeInTheDocument();
    const rows = screen.getAllByRole("button", { name: /^Round/ });
    expect(rows.map((r) => r.querySelector(".ip-hist-n")?.textContent)).toEqual(labels);
    expect(rows[0]).toHaveTextContent(over === waiting ? "waiting" : "approved · assistant");
    expect(rows[1]).toHaveTextContent("changes requested · assistant");
  });

  it("says a review round's count in its History row, never its note", () => {
    stubFetch({ "GET /work-items/w1/threads": [200, []] });
    const reviewed = round(1, { outcome: "rejected", by: "human", note: "must fix: SECRET NOTE", sent_to: "plan", review: { id: "rv", outcome: "request_changes", summary: "s", head_sha: "h" }, threads: { total: 2, open: 1, by_label: { must_fix: 1, question: 1, nit: 0 } } });
    render(<GateBody item={detail({ ...rounds(reviewed, round(2, { outcome: "pending", by: null, ended_at: null })), pending_gate: "plan_approval" })} version="1" gate={gate} />);
    const row = screen.getByRole("button", { name: /^Round 1/ });
    expect(row).toHaveTextContent("2 threads · 1 must-fix · 1 question · 1 open");
    expect(row).not.toHaveTextContent("SECRET NOTE");
    expect(screen.getByRole("button", { name: /^Round 2/ })).not.toHaveTextContent("thread");
  });

  it("opens the picked row of an ended review round in review, at the canvas's URL", () => {
    stubFetch({ "GET /work-items/w1/threads": [200, []] });
    const reviewed = round(1, { outcome: "rejected", by: "human", note: "n", sent_to: "plan", review: { id: "rv", outcome: "request_changes", summary: "s", head_sha: "h" }, threads: { total: 2, open: 1, by_label: { must_fix: 1, question: 1, nit: 0 } } });
    const noted = round(2, { outcome: "rejected", by: "human", note: "n", sent_to: "plan" });
    const at = (picked: number) => <MemoryRouter><GateBody item={detail({ ...rounds(reviewed, noted, round(3, { outcome: "pending", by: null, ended_at: null })), pending_gate: "plan_approval" })} version="1" gate={gate} picked={picked} /></MemoryRouter>;
    const { rerender } = rtlRender(at(1));
    expect(screen.getByRole("link", { name: "Open in review" })).toHaveAttribute("href", "/work-items/w1/review?gate=plan_approval&round=1");
    // Not the row that is not picked, nor a round that holds no review, nor the waiting round.
    rerender(at(2));
    expect(screen.queryByRole("link", { name: "Open in review" })).toBeNull();
    rerender(at(3));
    expect(screen.queryByRole("link", { name: "Open in review" })).toBeNull();
  });

  // It repeats the status line, until a round has ended.
  it.each([
    ["only a round that is waiting", rounds(round(1, { outcome: "pending", by: null, ended_at: null })), null],
    ["one round that ended", rounds(round(1, { by: "agent" })), "History · 1 round"],
    ["an ended round and a waiting one", waiting, "History · 2 rounds"],
  ])("History with %s", (_name, over, heading) => {
    stubFetch();
    render(<GateBody item={detail({ ...over, pending_gate: "plan_approval" })} version="1" gate={gate} />);
    if (heading === null) return expect(historyHead()).toBeNull();
    expect(historyHead()).toHaveTextContent(heading);
  });

  // It grows with every round, so the facts above it must not move down.
  it("puts History after the facts, at the end of the body", () => {
    stubFetch();
    const { container } = render(<GateBody item={detail({ ...waiting, pending_gate: "plan_approval", gate_artifact: ".x/p.md" })} version="1" gate={gate} />);
    const facts = container.querySelector("dl")!;
    expect(facts.compareDocumentPosition(historyHead()!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(container.lastElementChild).toBe(container.querySelector(".ip-hist"));
  });

  // The canvas previews the note and the drawer holds it whole; a row says when, what and who, and marks the one shown.
  it("shows no note text in a row, and never opens one: the picked row is marked and the rest are the same", () => {
    stubFetch();
    const both = rounds(sentBack, round(2, { outcome: "rejected", by: "assistant", note: LONG, sent_to: "plan" }), round(3, { outcome: "pending", by: null, ended_at: null }));
    render(<GateBody item={detail(both)} version="1" gate={gate} picked={1} />);
    const [, second, first] = screen.getAllByRole("button", { name: /^Round/ });
    expect(first).toHaveAttribute("aria-current", "true");
    expect(second).not.toHaveAttribute("aria-current");
    for (const row of [first, second]) {
      expect(row).not.toHaveTextContent("invalidation");
      expect(row.querySelectorAll("span:not(.ip-hist-head):not(.ip-hist-head *)")).toHaveLength(1);
    }
    expect(second).toHaveTextContent(/^Round 2.*changes requested · assistant$/);
    expect(first).not.toHaveAttribute("aria-expanded");
    expect(first.querySelectorAll("button, [aria-expanded]")).toHaveLength(0);
  });

  it("clicking a row picks its round, and the newest round picks none", async () => {
    stubFetch();
    const onPick = vi.fn();
    render(<GateBody item={detail(twice)} version="1" gate={gate} onPick={onPick} />);
    await userEvent.click(screen.getByRole("button", { name: /^Round 1/ }));
    expect(onPick).toHaveBeenLastCalledWith(1);
    await userEvent.click(screen.getByRole("button", { name: /^Round 2/ }));
    expect(onPick).toHaveBeenLastCalledWith(undefined);
  });

  it("a round with no request has no asked fact, and still reads who passed it", () => {
    stubFetch();
    const unasked = detail({ ...rounds(round(1, { requested_at: null, by: "kraft" }), round(2)) });
    render(<GateBody item={unasked} version="1" gate={gate} picked={1} />);
    expect(screen.queryByText("asked")).toBeNull();
    expect(screen.getByText("decided")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Round 1/ })).toHaveTextContent("approved · auto");
  });

  // The reviewer's rejection is the round's note too: the canvas previews it, so the pane says it nowhere.
  it("a reviewer's own rejection leaves its note to the canvas", () => {
    stubFetch();
    const note = "Task 3 has no test.";
    const item = detail(rounds(round(1, { outcome: "rejected", by: "agent", note, sent_to: "plan", reviewer: { kind: "reject", note } })));
    render(<GateBody item={item} version="1" gate={gate} />);
    expect(screen.getByText("Reviewer: reject")).toBeInTheDocument();
    expect(screen.queryByText(note)).toBeNull();
  });

  it("a past round shows that round's reviewer, not the newest's", () => {
    stubFetch();
    const item = detail(rounds(round(1, { reviewer: { kind: "ready", note: "" } }), round(2)));
    const { unmount } = render(<GateBody item={item} version="1" gate={gate} picked={1} />);
    expect(screen.getByText("Reviewer: ready for you")).toBeInTheDocument();
    unmount();
    render(<GateBody item={item} version="1" gate={gate} />);
    expect(screen.queryByText(/^Reviewer/)).toBeNull();
  });

  it("a past round shows no files and no decides-on, and its own facts", async () => {
    const answers = { "GET /work-items/w1/diff": [200, { files: [{ path: "a.py", insertions: 1, deletions: 0 }] }] } as Record<string, [number, unknown]>;
    const calls = stubFetch(answers);
    const item = { ...pending, ...rounds(sentBack, round(2, { outcome: "pending", by: null, ended_at: null })), test_result: { passed: true, scopes: [] } as never };
    const { unmount } = render(<GateBody item={item} version="1" gate={gate} />);
    expect(await screen.findByText("a.py")).toBeInTheDocument();
    expect(screen.getByText("decides on")).toBeInTheDocument();
    unmount();
    calls.length = 0;
    render(<GateBody item={item} version="1" gate={gate} picked={1} />);
    await act(async () => {});
    // Nothing is read for the files of a round that is over, and none of the newest's are drawn.
    expect(calls.filter((c) => c.path === "/work-items/w1/diff")).toEqual([]);
    expect(screen.queryByText("a.py")).toBeNull();
    for (const gone of ["decides on", "status", "tests"]) expect(screen.queryByText(gone)).toBeNull();
    for (const kept of ["decided", "asked", "reject to"]) expect(screen.getByText(kept)).toBeInTheDocument();
  });

  it("lists the open threads, not the resolved ones", async () => {
    stubFetch({ "GET /work-items/w1/threads": [200, [{ id: "a", state: "open", comments: [{ body: "no size bound" }] }, { id: "b", state: "resolved", comments: [{ body: "fixed already" }] }]] });
    render(<GateBody item={pending} version="1" gate={gate} />);
    expect(await screen.findByText("no size bound")).toBeInTheDocument();
    expect(screen.queryByText("fixed already")).toBeNull();
  });

  // A task's own doubt is owed to whoever decides the gate; the API bounds it at the last resolved gate.
  it.each([
    ["a pending gate lists them", pending, true],
    ["a gate that is not pending does not", detail(), false],
  ])("concerns: %s", (_n, item, shown) => {
    stubFetch();
    render(<GateBody item={{ ...item, concerns: ["fix is inferred, not reproduced"] }} version="1" gate={gate} />);
    expect(screen.queryByText("fix is inferred, not reproduced") !== null).toBe(shown);
    expect(screen.queryByText("Concerns · 1") !== null).toBe(shown);
  });

  // Kraft's note on the reviewer's outcome is owed to whoever decides the gate, the changed-files warning above all.
  const reviewed = (kind: "ready" | "undecided", note: string) => rounds(round(1, { outcome: "pending", by: null, ended_at: null, reviewer: { kind, note } }));
  // The reviewer's `concerns` are usually its note too: shown once, under the outcome.
  it.each([
    ["could not decide", "undecided" as const, "The reviewer changed files, so its verdict was ignored; its changes are still in the worktree: a.py", []],
    ["ready for you", "ready" as const, "Every task is covered.", []],
    ["ready for you", "ready" as const, "Every task is covered.", [" Every task is covered.\n"]],
  ])("shows the reviewer's note: %s, %s, %s, concerns %j", (word, kind, note, concerns) => {
    stubFetch();
    render(<GateBody item={{ ...pending, concerns, ...reviewed(kind, note) }} version="1" gate={gate} />);
    expect(screen.getByText(`Reviewer: ${word}`)).toBeInTheDocument();
    expect(screen.getByText(note)).toBeInTheDocument();
    expect(screen.queryByText(/^Concerns/)).toBeNull();
  });

  it("reads the threads again on each read of the item, and an older read that answers late does not win", async () => {
    const reads = holdFetch(/\/work-items\/w1\/threads/);
    const at = (version: string) => <MemoryRouter><GateBody item={pending} version={version} gate={gate} /></MemoryRouter>;
    const { rerender } = rtlRender(at("1"));
    rerender(at("2"));
    await waitFor(() => expect(reads).toHaveLength(2));
    await act(async () => reads[1]([{ id: "a", state: "open", comments: [{ body: "no size bound" }] }]));
    expect(await screen.findByText("no size bound")).toBeInTheDocument();
    await act(async () => reads[0]([]));
    expect(screen.getByText("no size bound")).toBeInTheDocument();
  });

  it("reads the changed files again when a session starts or ends", async () => {
    const answers: Record<string, [number, unknown]> = { "GET /work-items/w1/diff": [200, { files: [{ path: "a.py", insertions: 1, deletions: 0 }] }] };
    stubFetch(answers);
    const at = (it: typeof pending) => <MemoryRouter><GateBody item={it} version="1" gate={gate} /></MemoryRouter>;
    const { rerender } = rtlRender(at(pending));
    expect(await screen.findByText("a.py")).toBeInTheDocument();
    answers["GET /work-items/w1/diff"] = [200, { files: [{ path: "a.py", insertions: 1, deletions: 0 }, { path: "b.py", insertions: 2, deletions: 0 }] }];
    rerender(at({ ...pending, worker_sessions: [{ id: "s9", status: "done" } as never] }));
    expect(await screen.findByText("b.py")).toBeInTheDocument();
  });
});

describe("GateBody at a past moment", () => {
  const scope = (n: number, passed: boolean) => ({ command: `cmd${n}`, scope: `s${n}/**`, passed, exit_code: 0, session_id: `sess${n}` });
  const T = (min: number) => new Date(2026, 9, 24, 0, min).toISOString();
  // A person's comment is dated by the review that sent it (`review_id`); an agent's reply has none and is dated by itself.
  const comment = (body: string, min: number, over = {}) => ({ body, author: "plan", review_id: null, created_at: T(min), draft: false, ...over });
  const sentBy = (review_id: string, drafted: number, body: string) => comment(body, drafted, { author: "you", review_id });
  const thread = (id: string, comments: object[], over = {}) => ({ id, state: "open", gate: "plan_approval", node_id: "plan", file_path: null, created_at: T(1), draft: false, comments, ...over });
  const rows = [
    thread("t1", [sentBy("r1", 2, "Add the invalidation story."), comment("Done in the second round.", 100)]),
    // Typed before the moment and sent after it: it did not exist at the moment, whatever its own date says.
    thread("t2", [sentBy("r2", 15, "Typed early and sent late.")]),
    thread("t3", [comment("A draft nobody sent.", 20, { author: "you", draft: true })], { draft: true }),
    thread("t4", [comment("Undated.", 30, { created_at: undefined })]),
    // Another gate's thread is not this gate's.
    thread("t5", [sentBy("r1", 2, "A thread of another gate.")], { gate: "final_review" }),
  ];
  const sent = (review_id: string, min: number) => ({ seq: min, work_item_id: "w1", type: "review_submitted", payload: { review_id }, node_id: "plan_approval", created_at: T(min) });
  const events = [sent("r1", 10), sent("r2", 100)];
  const answers = (): Record<string, [number, unknown]> => ({ "GET /work-items/w1/threads": [200, rows], "GET /work-items/w1/events": [200, events], "GET /work-items/w1/diff": [200, { files: [{ path: "a.py", insertions: 1, deletions: 0 }] }] });
  const mountAt = (min: number, item = pending) => { stubFetch(answers()); return render(<GateBody item={item} version="1" gate={gate} until={Date.parse(T(min))} />); };

  it("shows the threads and comments sent by the moment and none that came later or belong to another gate", async () => {
    mountAt(60);
    expect(await screen.findByText("Add the invalidation story.")).toBeInTheDocument();
    // Without the date filter today's reply, the late review, the draft and the other gate's thread would all show.
    expect(screen.queryByText("Done in the second round.")).toBeNull();
    expect(screen.queryByText("Typed early and sent late.")).toBeNull();
    expect(screen.queryByText("A draft nobody sent.")).toBeNull();
    expect(screen.queryByText("Undated.")).toBeNull();
    expect(screen.queryByText("A thread of another gate.")).toBeNull();
    expect(screen.getByRole("heading", { name: "Threads · 1" })).toBeInTheDocument();
    expect(screen.getByText(THREADS_LEFT_OUT)).toBeInTheDocument();
  });
  it("shows a comment typed early once its review was sent", async () => {
    mountAt(150);
    expect(await screen.findByText("Typed early and sent late.")).toBeInTheDocument();
    expect(screen.getByText("Done in the second round.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Threads · 2" })).toBeInTheDocument();
  });
  it("marks no thread open or resolved and does not say the gate was decided when the frame had it waiting", async () => {
    // The item handed in is the moment's: the round was still pending then.
    const then = { ...pending, ...rounds(round(1, { outcome: "pending", ended_at: null, by: null })) };
    mountAt(60, then);
    await screen.findByText("Add the invalidation story.");
    expect(screen.queryByText(/Open threads/)).toBeNull();
    expect(screen.queryByText("decided")).toBeNull();
    expect(screen.queryByText(/approved/i)).toBeNull();
    expect(screen.getByText("waiting for you")).toBeInTheDocument();
  });
  it("shows a decided round as the frame had it, with its own words", async () => {
    mountAt(60, { ...pending, pending_gate: null, ...rounds(round(1, { outcome: "rejected", sent_to: "plan", by: "human" })) } as never);
    await screen.findByText("Add the invalidation story.");
    expect(screen.getByText("decided")).toBeInTheDocument();
    expect(screen.getByText("asked")).toBeInTheDocument();
  });
  it("says Loading… and not Threads · 0 while the log that dates a person's comments is being read", async () => {
    const held = holdFetch(/\/work-items\/w1\/events/, { "GET /work-items/w1/threads": [200, rows] });
    render(<GateBody item={pending} version="1" gate={gate} until={Date.parse(T(60))} />);
    expect(await screen.findByText("Loading…")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /^Threads/ })).toBeNull();
    await waitFor(() => expect(held).toHaveLength(1));
    await act(async () => { held[0](events); });
    expect(await screen.findByRole("heading", { name: "Threads · 1" })).toBeInTheDocument();
    expect(screen.queryByText("Loading…")).toBeNull();
  });
  it("draws no changed files, no decides-on row, no concerns and no tests at a past moment, and reads no diff", async () => {
    // The same page without a moment: its own control, so the checks below can fail.
    const today = { ...pending, concerns: ["Mind the cache."], test_result: { passed: true, scopes: [scope(1, true)] } as never };
    const control = stubFetch(answers());
    const { unmount } = render(<GateBody item={today} version="1" gate={gate} />);
    expect(await screen.findByText("a.py")).toBeInTheDocument();
    expect(screen.getByText("decides on")).toBeInTheDocument();
    expect(screen.getByText("Mind the cache.")).toBeInTheDocument();
    expect(control.some((c) => c.path.includes("/diff"))).toBe(true);
    unmount();
    const calls = stubFetch(answers());
    render(<GateBody item={today} version="1" gate={gate} until={Date.parse(T(60))} />);
    await screen.findByText("Add the invalidation story.");
    expect(screen.queryByText("a.py")).toBeNull();
    expect(screen.queryByText("Mind the cache.")).toBeNull();
    expect(screen.queryByText("decides on")).toBeNull();
    expect(screen.queryByText("tests")).toBeNull();
    expect(calls.some((c) => c.path.includes("/diff"))).toBe(false);
  });
});

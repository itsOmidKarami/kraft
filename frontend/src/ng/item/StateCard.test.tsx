import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { DiffFile, ItemAction, WorkerSession } from "../../types";
import { BROKEN_BASE_TEXT, FORGE_ACCOUNT_SSO_HINT, FORGE_ACCOUNT_SSO_UNNAMED_HINT, FORGE_SSO_HINT, hintText } from "./cause";
import { ComesAfterCard, PausedCard, StateCard, useFolded } from "./StateCard";
import { acceptWrites, detail, sliced, stubFetch, type Call } from "./testkit";

/** The writes these pages send; any other write is refused. */
const WRITES = acceptWrites("POST /work-items/w1/reopen-mr", "POST /work-items/w1/resume", "POST /work-items/w1/retry", "POST /work-items/w1/unblock");

afterEach(() => {
  vi.unstubAllGlobals();
  useFolded.setState({ choice: new Map() });
});

const stop = (kind: string, over = {}) => ({ kind, node: "merge_request", task: "merge_request.open.open_draft", attempt: 3, resume_at: null, reason: "The forge refused.", facts: {}, ...over }) as never;
const handlers = () => ({ reload: vi.fn(), onCancel: vi.fn(), onEscalate: vi.fn(), onDuplicate: vi.fn(), onOpenNode: vi.fn() });
/** A card's action buttons: every button but the head that folds it. */
const acts = (card: HTMLElement) => within(card).queryAllByRole("button").filter((b) => !b.hasAttribute("aria-expanded")).map((b) => b.textContent);
const posts = (calls: Call[]) => calls.filter((c) => c.method === "POST");
let where = "";
const Where = () => {
  const l = useLocation();
  where = l.pathname + l.search;
  return null;
};
const routed = (ui: ReactElement) => render(<MemoryRouter initialEntries={["/work-items/w1"]}>{ui}<Where /></MemoryRouter>);
const show = (over: Parameters<typeof detail>[0], h = handlers()) => ({ h, ...routed(<StateCard item={detail(over)} {...h} />) });

describe("StateCard: queued", () => {
  it("says whose use of the checkout it waits on, and that it starts when the checkout frees", () => {
    show({ display_status: "queued", status: "queued", queued: { verb: "resume", since: "2026-10-10T09:00:00+00:00", storage: null, why: "checkout", held_by: "w2", held_by_title: "Cache the index" } });
    const card = screen.getByRole("region", { name: "Queued" });
    expect(card).toHaveTextContent("waiting for the checkout");
    expect(card).toHaveTextContent("It starts when the checkout frees.");
    // The holder is a fact linking to it, as the Blocked card's items are, not run into the sentence.
    const holder = within(card).getByRole("link", { name: "Cache the index" });
    expect(holder).toHaveAttribute("href", "/work-items/w2");
    // Underlined at rest and the facts' own size, as a link inside a line (link-btn is-inline).
    expect(holder).toHaveClass("is-inline");
    expect(within(card).getByText("in use by").tagName).toBe("DT");
  });

  it("says the worktrees are over the limit and that it starts when space frees", () => {
    show({ display_status: "queued", status: "queued", queued: { verb: "resume", since: "2026-10-10T09:00:00+00:00", storage: { used_bytes: Math.floor(12.1 * 1024 ** 3), limit_bytes: 10 * 1024 ** 3 } } });
    expect(screen.getByRole("region", { name: "Queued" })).toHaveTextContent("Waiting for space: 12.1 GB counted against the 10 GB limit. It starts when space frees.");
  });

  it("is no card when a busy slot is what it waits on", () => {
    show({ display_status: "queued", status: "queued", queued: { verb: "resume", since: "2026-10-10T09:00:00+00:00", storage: null } });
    expect(screen.queryByRole("region", { name: "Queued" })).toBeNull();
  });
});

describe("ComesAfterCard", () => {
  const DEPS = [{ id: "a1", title: "Schema first", status: "needs_human", met: false }, { id: "b2", title: "Old cleanup", status: "completed", met: true }] as const;
  const after = (over: Parameters<typeof detail>[0]) => {
    const reload = vi.fn();
    routed(<ComesAfterCard item={detail({ dependencies: [...DEPS], ...over })} reload={reload} />);
    return reload;
  };

  it.each([
    ["blocked", "blocked", "Blocked", true],
    ["paused", "paused", "Comes after", true],
    // `/unblock` takes a blocked or paused item only.
    ["needs_you", "needs_human", "Comes after", false],
    // The server's `actions` (F4) refusing unblock.
    ["blocked", "blocked", "Blocked", false, ["pause", "cancel"]],
  ] as const)("a %s item lists what it comes after, each a link, and offers Unblock only where the server takes it", (display_status, status, title, offered, actions?: readonly ItemAction[]) => {
    after({ display_status, status, ...(actions && { actions: [...actions] }) });
    const card = screen.getByRole("region", { name: title });
    expect(card).toHaveTextContent("waiting on 1 item");
    expect(within(card).getByRole("link", { name: "Schema first" })).toHaveAttribute("href", "/work-items/a1");
    expect(within(card).getByRole("link", { name: "Schema first" })).toHaveClass("is-inline"); // as the Queued card's holder
    expect(card).toHaveTextContent("needs humanSchema first");
    expect(card).toHaveTextContent("completedOld cleanup");
    expect(!!within(card).queryByRole("button", { name: "Unblock" })).toBe(offered);
  });

  it("Unblock posts /unblock and reads the item again; a refusal stays on the card", async () => {
    const calls = stubFetch(WRITES);
    const reload = after({ display_status: "blocked", status: "blocked" });
    await userEvent.click(screen.getByRole("button", { name: "Unblock" }));
    await waitFor(() => expect(reload).toHaveBeenCalled());
    expect(posts(calls)).toEqual([{ method: "POST", path: "/work-items/w1/unblock", body: {} }]);
    stubFetch({ "POST /work-items/w1/unblock": [409, { detail: "work item is active" }] });
    await userEvent.click(screen.getByRole("button", { name: "Unblock" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("work item is active");
  });

  it("is gone once nothing it comes after is unfinished", () => {
    after({ display_status: "running", dependencies: [DEPS[1]] });
    expect(screen.queryByRole("region")).toBeNull();
  });

  // After Unblock the item stays blocked until the scheduler's next pass.
  it("a blocked item with nothing left to wait for says Kraft queues it, with no Unblock", () => {
    after({ display_status: "blocked", status: "blocked", dependencies: [] });
    const card = screen.getByRole("region", { name: "Blocked" });
    expect(card).toHaveTextContent("nothing left to wait for");
    expect(card).toHaveTextContent("Kraft queues it within seconds.");
    expect(acts(card)).toEqual([]);
  });
});

describe("StateCard", () => {
  it("failed: where, the reason, the facts sent, Retry from the task by its path", async () => {
    const calls = stubFetch(WRITES);
    const { h } = show({ display_status: "failed", stop: stop("failed", { facts: { error: "403 Forbidden", tried: "3 times over 6m" } }), budget_cap: { cap_usd: 5, source: "policy", spent_usd: 2.41 } });
    const card = screen.getByRole("region", { name: "Failed" });
    expect(card).toHaveTextContent("merge_request › open › open_draft · attempt 3");
    expect(card).toHaveTextContent("The forge refused.");
    expect(card).toHaveTextContent("error403 Forbidden");
    expect(card).toHaveTextContent("spent$2.41 of $5.00");
    await userEvent.click(within(card).getByRole("button", { name: "Retry from open_draft" }));
    await waitFor(() => expect(h.reload).toHaveBeenCalled());
    expect(posts(calls)).toEqual([{ method: "POST", path: "/work-items/w1/retry", body: { path: "merge_request.open.open_draft" } }]);
    await userEvent.click(within(card).getByRole("button", { name: "Talk to the agent" }));
    expect(h.onEscalate).toHaveBeenCalled();
    await userEvent.click(within(card).getByRole("button", { name: "Open merge request →" }));
    expect(h.onOpenNode).toHaveBeenCalledWith("merge_request");
  });

  it("failed inside a slice group: Retry names the body node's task and sends its whole path", async () => {
    const calls = stubFetch(WRITES);
    const { h } = show(sliced("slices.verification", { display_status: "failed", stop: stop("failed", { node: "slices.verification", task: "slices.verification.run.work" }) }));
    const card = screen.getByRole("region", { name: "Failed" });
    expect(card).toHaveTextContent("slices › verification › run › work");
    await userEvent.click(within(card).getByRole("button", { name: "Retry from work" }));
    await waitFor(() => expect(h.reload).toHaveBeenCalled());
    expect(posts(calls)).toEqual([{ method: "POST", path: "/work-items/w1/retry", body: { path: "slices.verification.run.work" } }]);
  });

  it("its head folds it to one line, kept across a remount, and a new attempt opens it again", async () => {
    const failed = (attempt: number) => ({ display_status: "failed", stop: stop("failed", { attempt }) }) as const;
    const { unmount } = show(failed(3));
    await userEvent.click(screen.getByRole("button", { name: /^Failed/ }));
    expect(screen.getByRole("button", { name: /^Failed/ })).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("button", { name: "Talk to the agent" })).toBeNull();
    unmount();
    show(failed(3));
    expect(screen.queryByText("The forge refused.")).not.toBeVisible();
    cleanup();
    show(failed(4));
    expect(screen.getByText("The forge refused.")).toBeVisible();
  });

  it("starts folded in a node's view, where the brief is hidden too, and its head opens it", async () => {
    render(<MemoryRouter initialEntries={["/work-items/w1/nodes/merge_request"]}><Routes><Route path="/work-items/:id/nodes/:node" element={<StateCard item={detail({ display_status: "failed", stop: stop("failed") })} {...handlers()} />} /></Routes></MemoryRouter>);
    expect(screen.getByText("The forge refused.")).not.toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: /^Failed/ }));
    expect(screen.getByText("The forge refused.")).toBeVisible();
  });

  // R11a-01: a stuck loop had no card, so its only Retry was at the foot of the node's pane.
  // R12b-01: a stuck fix loop stops on its judge, which no retry path can name; the card retries the node.
  const judge = { node: "verification", task: "verification.fix_loop.judge" };
  it.each([
    ["stuck", "Stuck", null, {}, "merge_request › open › open_draft", "Retry from open_draft", "merge_request.open.open_draft"],
    ["stuck", "Stuck", null, judge, "verification › fix_loop › judge", "Retry from verification", "verification"],
    ["question", "Needs you", null, {}, "merge_request › open › open_draft", "Retry from open_draft", "merge_request.open.open_draft"],
  ] as const)("a needs-you %s stop with no card of its own gets one: the reason, Retry by a path the server takes, Escalate…", async (kind, title, question, over, at, label, path) => {
    const calls = stubFetch(WRITES);
    const { h } = show({ display_status: "needs_you", status: "needs_human", needs_context_question: question, stop: stop(kind, { reason: "stuck: 1 finding(s) unchanged across cycle 1", ...over }) });
    const card = screen.getByRole("region", { name: title });
    expect(card).toHaveTextContent(`${at} · attempt 3`);
    expect(card).toHaveTextContent("stuck: 1 finding(s) unchanged across cycle 1");
    await userEvent.click(within(card).getByRole("button", { name: label }));
    await waitFor(() => expect(h.reload).toHaveBeenCalled());
    expect(posts(calls)).toEqual([{ method: "POST", path: "/work-items/w1/retry", body: { path } }]);
    await userEvent.click(within(card).getByRole("button", { name: "Talk to the agent" }));
    expect(h.onEscalate).toHaveBeenCalled();
  });

  // Kraft-1n450: the judge's stop on red CI read as one paragraph, with its findings only as hashes in it.
  const said = "Re-run the e2e job.\n\nDocker Hub's pull rate limit failed it.";
  const verdict = (reasoning: string) => ({ seq: 1, work_item_id: "w1", type: "judge_verdict", node_id: "verification", created_at: "2026-09-13T09:00:00Z", payload: {
    node_id: "verification", cycle: 1, verdict: "stop_needs_human", reasoning,
    findings: [
      { severity: "important", message: "job e2e failed: script_failure", file: null, line: null, source_plugin: "verification.checks.lint", jobs: [{ label: "verification.checks.lint" }] },
      // A failed command's finding: its job's label is the command, its message runs to lines.
      { severity: "critical", message: "verification.checks.lint failed\n- just lint: E501", file: null, line: null, source_plugin: "verification.checks.lint", jobs: [{ label: "just lint" }] },
    ],
  } });
  it("a judge's stuck stop keeps its paragraphs, lists its findings with their logs, and offers Re-run CI first", async () => {
    const calls = stubFetch({ ...acceptWrites("POST /work-items/w1/ci-rerun"), "GET /work-items/w1/events": [200, [verdict(said)]] });
    const { h } = show({ display_status: "needs_you", status: "needs_human", actions: ["retry", "rerun_ci", "escalate"], stop: stop("stuck", { ...judge, reason: `judge: ${said}` }) });
    const card = screen.getByRole("region", { name: "Stuck" });
    expect(within(card).getByText(/^judge: Re-run the e2e job\./).textContent).toBe(`judge: ${said}`);
    const rows = await within(card).findByRole("list", { name: "Findings" });
    expect(rows).toHaveTextContent("important job e2e failed: script_failure");
    expect(within(rows).getByText(/^verification\.checks\.lint failed/).textContent).toBe("verification.checks.lint failed\n- just lint: E501");
    // Each log link by its finding's first line, both to the task's log.
    const logs = within(rows).getAllByRole("link");
    expect(logs.map((l) => l.getAttribute("aria-label"))).toEqual(["log: job e2e failed: script_failure", "log: verification.checks.lint failed"]);
    for (const l of logs) expect(l.getAttribute("href")).toMatch(/tab=log/);
    expect(acts(card)).toEqual(["Re-run CI", "Retry from verification", "Talk to the agent", "Open verification →"]);
    expect(within(card).getByRole("button", { name: "Re-run CI" })).toHaveClass("btn-primary");
    expect(within(card).getByRole("button", { name: "Retry from verification" })).toHaveClass("btn-secondary");
    await userEvent.click(within(card).getByRole("button", { name: "Re-run CI" }));
    await waitFor(() => expect(h.reload).toHaveBeenCalled());
    expect(posts(calls)).toEqual([{ method: "POST", path: "/work-items/w1/ci-rerun", body: { reason: "re-run by a person: CI failed outside the code" } }]);
  });

  it.each([
    // A stall after an earlier judge verdict: that verdict's findings are not this stop's.
    // No `actions` (an older server): Retry and Escalate… by their own rules, Re-run CI never.
    ["a stall's", "stuck: 1 finding(s) unchanged across cycle 1", false, undefined],
    ["the judge's own", `judge: ${said}`, true, ["retry", "escalate"]],
  ] as const)("%s stuck stop lists findings only if it is the verdict, and with no rerun_ci door offers no Re-run CI", async (_case, reason, listed, actions?: readonly ItemAction[]) => {
    const calls = stubFetch({ "GET /work-items/w1/events": [200, [verdict(said)]] });
    show({ display_status: "needs_you", status: "needs_human", ...(actions && { actions: [...actions] }), stop: stop("stuck", { ...judge, reason }) });
    const card = screen.getByRole("region", { name: "Stuck" });
    await waitFor(() => expect(calls.some((c) => c.path === "/work-items/w1/events")).toBe(true));
    await act(() => new Promise((done) => setTimeout(done, 0))); // the events have landed
    expect(!!within(card).queryByRole("list", { name: "Findings" })).toBe(listed);
    expect(acts(card)).toEqual(["Retry from verification", "Talk to the agent", "Open verification →"]);
    expect(within(card).getByRole("button", { name: "Retry from verification" })).toHaveClass("btn-primary");
  });

  // A `ci.pipeline` wait's red pipeline: Re-run CI leads where the server lists it, and posts the re-run.
  it.each([
    ["listing rerun_ci", ["retry", "rerun_ci", "complete", "cancel"], ["Re-run CI", "Retry from open_draft", "Open merge request →"]],
    ["not listing it", ["retry", "complete", "cancel"], ["Retry from open_draft", "Open merge request →"]],
    ["an older server sending no actions", undefined, ["Retry from open_draft", "Talk to the agent", "Open merge request →"]],
  ] as const)("a failed stop, the server %s, offers %j", async (_name, actions, labels) => {
    const calls = stubFetch(acceptWrites("POST /work-items/w1/ci-rerun"));
    const { h } = show({ display_status: "failed", stop: stop("failed", { reason: "pipeline 7 is red" }), ...(actions && { actions: [...actions] as ItemAction[] }) });
    const card = screen.getByRole("region", { name: "Failed" });
    expect(acts(card)).toEqual(labels);
    expect(within(card).getByRole("button", { name: labels[0] })).toHaveClass("btn-primary");
    if (labels[0] !== "Re-run CI") return;
    expect(within(card).getByRole("button", { name: "Retry from open_draft" })).toHaveClass("btn-secondary");
    await userEvent.click(within(card).getByRole("button", { name: "Re-run CI" }));
    await waitFor(() => expect(h.reload).toHaveBeenCalled());
    expect(posts(calls)).toEqual([{ method: "POST", path: "/work-items/w1/ci-rerun", body: { reason: "re-run by a person: CI failed outside the code" } }]);
  });

  // The infra stop's `facts.cause` picks what the card offers (Kraft-9d8b2.67); every other cause, or none, says where to look.
  it.each([
    ["forge_auth", ["Retry from open_draft", "Talk to the agent", "Open merge request →"], null],
    ["stranded", ["Retry from open_draft", "Talk to the agent", "Open merge request →"], "the run was left behind by a restart"],
    ["git", ["Retry from open_draft", "Check the repo settings", "Talk to the agent", "Open merge request →"], null],
    [undefined, ["Retry from open_draft", "Check the repo settings", "Talk to the agent", "Open merge request →"], null],
    ["forge_unreachable", ["Retry from open_draft", "Check the repo settings", "Talk to the agent", "Open merge request →"], "the forge could not be reached"],
  ])("an infra failure with cause %s offers %j", async (cause, labels, why) => {
    stubFetch();
    show({ display_status: "failed", stop: stop("infra", { facts: cause ? { cause } : {} }) });
    const card = screen.getByRole("region", { name: "Failed" });
    expect(acts(card)).toEqual(labels);
    // A cause with words says them as a fact; the others are not a fact of their own.
    expect(card).not.toHaveTextContent("cause");
    if (why) expect(within(card).getByText("why").nextSibling).toHaveTextContent(why);
    else expect(within(card).queryByText("why")).toBeNull();
    // A refused credential is fixed on the server's machine, so its words are on the card and no button leads to settings.
    if (cause === "forge_auth") expect(card).toHaveTextContent("Sign the forge CLI in on the server's machine: gh auth login, or glab auth login for GitLab. If git itself can't authenticate, check its credentials there too (gh auth setup-git, your SSH key or credential helper). Then Retry.");
    else expect(card).not.toHaveTextContent("gh auth login");
    const repos = within(card).queryByRole("button", { name: /Check the repo settings/ });
    if (repos) {
      await userEvent.click(repos);
      expect(where).toBe("/settings/repos/%2Fcode%2Fkraft-plugins");
    }
  });

  // A forge task's failure is a failed stop, not an infra one, and still names the credential as its cause.
  it("a failed (not infra) stop with cause forge_auth says to sign the forge CLI in; any other failed stop has no settings button", () => {
    stubFetch();
    const { unmount } = show({ display_status: "failed", stop: stop("failed", { facts: { cause: "forge_auth" } }) });
    const card = screen.getByRole("region", { name: "Failed" });
    expect(card).toHaveTextContent("Sign the forge CLI in on the server's machine");
    expect(within(card).queryByRole("button", { name: /Repos|repo settings/ })).toBeNull();
    unmount();
    show({ display_status: "failed", stop: stop("failed", { facts: { cause: "forge_unreachable" } }) });
    expect(within(screen.getByRole("region", { name: "Failed" })).queryByRole("button", { name: /Check the repo settings/ })).toBeNull();
  });

  it.each([
    ["env", "env CORP_GL", "Set CORP_GL to a new token where Kraft starts, then restart Kraft. Then Retry."],
    ["file, its path last", "file /etc/kraft/gl.token", "Put a new token in the file, then check it with kraft admin forge test corp-gl. Then Retry: /etc/kraft/gl.token"],
    ["command", "command", "Fix the token command for corp-gl in forges.yaml, then check it with kraft admin forge test corp-gl. Then Retry."],
    ["git-credential", "git-credential", "Save a new token in git's credential helper for this host, then check it with kraft admin forge test corp-gl. Then Retry."],
    ["a path holding replacement patterns, taken literally", "file /srv/$&/$'/$$.token", "Put a new token in the file, then check it with kraft admin forge test corp-gl. Then Retry: /srv/$&/$'/$$.token"],
  ])("a forge_auth stop naming an account and a %s source: that source's token hint, with neither a fact row", (_name, source, hint) => {
    stubFetch();
    show({ display_status: "failed", stop: stop("failed", { facts: { cause: "forge_auth", account: "corp-gl", source } }) });
    const card = screen.getByRole("region", { name: "Failed" });
    expect(card.querySelector(".item-card-fix")!.textContent).toBe(hint);
    expect(within(card).queryByText("account")).toBeNull();
    expect(within(card).queryByText("source")).toBeNull();
  });

  // The forge's authorize address is the hint's last words and a link, only when it is a plain https address.
  it.each([
    ["https", "https://github.com/orgs/acme/sso?authorization_request=abc", true],
    ["http", "http://github.com/sso", false],
    ["a backtick", "https://github.com/sso`id`", false],
    ["a control character", "https://github.com/sso\u0007bell", false],
  ])("a forge_auth stop with an sso_url of %s: the SSO hint with the address as its link last, or the login hint", (_name, sso_url, safe) => {
    stubFetch();
    show({ display_status: "failed", stop: stop("failed", { facts: { cause: "forge_auth", sso_url } }) });
    const card = screen.getByRole("region", { name: "Failed" });
    const hint = card.querySelector(".item-card-fix")!;
    expect(card).not.toHaveTextContent("single sign-on fact");
    expect(within(card).queryByText("sso_url")).toBeNull();
    if (!safe) {
      expect(within(card).queryByRole("link", { name: sso_url })).toBeNull();
      expect(hint).toHaveTextContent("Sign the forge CLI in on the server's machine");
      return;
    }
    expect(hint.textContent).toBe(`Open this address to authorize the forge CLI's token for single sign-on, then Retry: ${sso_url}`);
    const link = within(card).getByRole("link", { name: sso_url });
    expect(link).toHaveAttribute("href", sso_url);
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(within(card).queryByText("single sign-on")).toBeNull();
  });

  it("a forge_auth stop with an sso_url and an API account: the account's SSO hint, the address still its link last", () => {
    stubFetch();
    const sso = "https://github.com/orgs/acme/sso?authorization_request=abc";
    show({ display_status: "failed", stop: stop("failed", { facts: { cause: "forge_auth", account: "corp-gh", source: "env CORP_GH", sso_url: sso } }) });
    const card = screen.getByRole("region", { name: "Failed" });
    expect(card.querySelector(".item-card-fix")!.textContent).toBe(`Open this address to authorize forge account corp-gh's token for single sign-on, then Retry: ${sso}`);
    expect(within(card).getByRole("link", { name: sso })).toHaveAttribute("href", sso);
    expect(within(card).queryByText("account")).toBeNull();
    // On a phone "corp-gh's" must not break after the hyphen: the name is one non-breaking element.
    expect(within(card).getByText("corp-gh")).toHaveStyle({ whiteSpace: "nowrap" });
  });

  it.each([
    ["the CLI's", FORGE_SSO_HINT],
    ["an account's", FORGE_ACCOUNT_SSO_HINT.replace("{account}", "corp-gh")],
    ["an unprintable account's", FORGE_ACCOUNT_SSO_UNNAMED_HINT],
  ])("%s SSO hint, built from the constants: the address is its link whatever the copy says", (_name, hint) => {
    const sso = "https://github.com/orgs/acme/sso?x=1";
    const { container } = render(<p>{hintText(hint.replace("{sso_url}", sso))}</p>);
    expect(within(container).getByRole("link", { name: sso })).toHaveAttribute("href", sso);
  });

  it("a forge_auth stop with an sso_url and an account name that cannot be printed: the neutral hint, address still its link", () => {
    stubFetch();
    const sso = "https://github.com/orgs/acme/sso?authorization_request=abc";
    show({ display_status: "failed", stop: stop("failed", { facts: { cause: "forge_auth", account: "corp`gh", source: "env CORP_GH", sso_url: sso } }) });
    const card = screen.getByRole("region", { name: "Failed" });
    expect(card.querySelector(".item-card-fix")!.textContent).toBe(`Open this address to authorize the forge account's token for single sign-on, then Retry: ${sso}`);
    expect(within(card).getByRole("link", { name: sso })).toHaveAttribute("href", sso);
  });

  it("failed with failing test scopes: each as a row, the paragraph stops at the node, no log tail", () => {
    const calls = stubFetch();
    const scopes = [{ command: "npm test", scope: "web/**", exit_code: 1 }, { command: "just test-c", setup: true, area: "c", exit_code: 2 }];
    show({ display_status: "failed", stop: stop("failed", { reason: "task failed in node verification: tests [builtin] — tests failed: `npm test` (scope `web/**`, exit 1); `just test-c` (setup of area `c`, exit 2)", facts: { ...scopes[0], failed_scopes: scopes } }) });
    const card = screen.getByRole("region", { name: "Failed" });
    expect(card.querySelector(".item-card-text")?.textContent).toBe("task failed in node verification: tests [builtin]");
    expect([...card.querySelectorAll(".item-card-list li")].map((li) => li.textContent)).toEqual(["npm test (scope web/**, exit 1)", "just test-c (setup of area c, exit 2)"]);
    expect(card).not.toHaveTextContent("command");
    expect(calls.filter((c) => c.path.includes("/log"))).toEqual([]);
  });

  describe("a failed stop with no cause shows the end of the task's log", () => {
    const session = { id: "s9", node_id: "merge_request", hook_point: "merge_request.open.open_draft", status: "failed", created_at: "2026-10-10T10:00:00Z" } as WorkerSession;
    const line = (n: number, text: string) => ({ n, t: "", src: "agent", text, summary: text });
    const failed = (over = {}) => ({ display_status: "failed", stop: stop("failed", { reason: "task failed in node merge_request: open_draft [agent]" }), worker_sessions: [session], ...over }) as Parameters<typeof detail>[0];
    const tail = async () => within(screen.getByRole("region", { name: "Failed" }));

    it("the last five lines, each clipped on its own, and the link to the full log", async () => {
      stubFetch({ "GET /work-items/w1/sessions/s9/log": [200, { lines: [1, 2, 3, 4, 5, 6, 7].map((n) => line(n, n === 7 ? `last ${"x".repeat(400)}` : `line ${n}`)) }] });
      show(failed());
      const card = await tail();
      await waitFor(() => expect(card.getByRole("list", { name: "Last lines of the log" })).toBeInTheDocument());
      expect([...card.getByRole("list", { name: "Last lines of the log" }).children].map((li) => li.textContent?.slice(0, 6))).toEqual(["line 3", "line 4", "line 5", "line 6", "last x"]);
      await userEvent.click(card.getByRole("link", { name: "Open the full log →" }));
      expect(where).toBe("/work-items/w1?sel=merge_request.open.open_draft&tab=log");
    });

    it.each([
      ["an empty log", [200, { lines: [] }], "The log is empty."],
      ["no log for the attempt", [404, {}], "No log for this attempt yet."],
    ] as const)("%s says so", async (_name, answer, words) => {
      stubFetch({ "GET /work-items/w1/sessions/s9/log": [answer[0], answer[1]] });
      show(failed());
      expect(await (await tail()).findByText(words)).toBeInTheDocument();
    });

    it("says it is reading while the log loads, and that no session has one when none ran", async () => {
      stubFetch({ "GET /work-items/w1/sessions/s9/log": [200, { lines: [] }] });
      const { unmount } = show(failed());
      expect((await tail()).getByText("Reading the log…")).toBeInTheDocument();
      unmount();
      show(failed({ worker_sessions: [] }));
      expect((await tail()).getByText("No session log to show for this stop.")).toBeInTheDocument();
    });

    it("a one-off stranded before its first node shows its reason and no log tail", async () => {
      stubFetch();
      const reason = "this item's one-off chain changed before it started and needs approval again: a person approves it in the web UI, on a computer or a phone, then starts it";
      show(failed({ worker_sessions: [], current_node_id: null, stop: stop("config", { node: null, task: null, attempt: null, reason }), one_off: { extends: "default", custom: 1, needs_review: true, approval: null } }));
      const card = await tail();
      expect(card.getByText(reason)).toBeInTheDocument();
      expect(card.queryByText("No session log to show for this stop.")).toBeNull();
    });
  });

  it("Retry says what it restarts and that the branch is kept", () => {
    stubFetch();
    show({ display_status: "failed", stop: stop("failed", { facts: { error: "403" } }), branch: "kraft/design-the-cache-w1", budget_cap: { cap_usd: 10, source: "item", spent_usd: 0.04 } });
    const card = screen.getByRole("region", { name: "Failed" });
    expect(card).toHaveTextContent(/Restarts open_draft on the kept branch$/);
    expect(within(card).getByRole("button", { name: "Retry from open_draft" })).toHaveAccessibleDescription(/^Restarts open_draft/);
  });

  // The pane's Retry (the one with the steer) leaves the stopped node to the card, so the card takes the steer.
  it.each([["steerable", true, { path: "merge_request.open.open_draft", steer: "check the tokenizer" }], ["not steerable", false, { path: "merge_request.open.open_draft" }]])("a failed card's Retry on a %s item sends the steer typed in it, if it has the box", async (_n, steerable, body) => {
    const calls = stubFetch(WRITES);
    show({ display_status: "failed", stop: stop("failed", { facts: { error: "403" } }), steerable });
    const card = screen.getByRole("region", { name: "Failed" });
    const box = within(card).queryByLabelText("Steer for the retry");
    expect(!!box).toBe(steerable);
    if (box) await userEvent.type(box, "check the tokenizer");
    await userEvent.click(within(card).getByRole("button", { name: "Retry from open_draft" }));
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    expect(posts(calls)[0].body).toMatchObject(body);
  });

  it("says what a failed run kept: its branch and the files changed on it (WI-4)", async () => {
    const files = [{ path: "a.py", insertions: 2, deletions: 1 }, { path: "b.py", insertions: 1, deletions: 0 }] as DiffFile[];
    routed(<StateCard item={detail({ display_status: "failed", stop: stop("failed"), branch: "kraft/design-the-cache-w1", worktree_exists: true })} files={files} {...handlers()} />);
    expect(screen.getByRole("region", { name: "Failed" })).toHaveTextContent("work keptbranch kraft/design-the-cache-w1 · 2 files");
  });

  const scoped = (...targeted: (true | undefined)[]) => targeted.map((t, i) => ({ command: `cmd${i}`, scope: null, passed: true, exit_code: 0, session_id: `s${i}`, ...(t && { targeted: t }) }));
  it.each([
    [true, [], "branch kraft/design-the-cache-w1 · 2 files · tests passing"],
    [false, [], "branch kraft/design-the-cache-w1 · 2 files"],
    [null, [], "branch kraft/design-the-cache-w1 · 2 files"],
    [true, scoped(true, true), "branch kraft/design-the-cache-w1 · 2 files · targeted tests passing"],
    [true, scoped(true, undefined), "branch kraft/design-the-cache-w1 · 2 files · partly targeted tests passing"],
  ])("tests passing on the work-kept line only when the verification passed (test_result.passed %s)", (passed, scopes, kept) => {
    const files = [{ path: "a.py", insertions: 2, deletions: 1 }, { path: "b.py", insertions: 1, deletions: 0 }] as DiffFile[];
    const test_result = passed === null ? null : { passed, scopes };
    routed(<StateCard item={detail({ display_status: "failed", stop: stop("failed"), branch: "kraft/design-the-cache-w1", worktree_exists: true, test_result })} files={files} {...handlers()} />);
    expect(screen.getByText("work kept").nextElementSibling?.textContent).toBe(kept);
  });

  // R10b-01: /retry claims only a stopped item, so a waiting one offers no Retry now
  // and no harness switch (each answered 409); the fallback the policy allows is a fact.
  it("waiting on the provider: says Kraft retries by itself, names the allowed fallback, and offers no Retry the server would refuse", () => {
    stubFetch(WRITES);
    const s = stop("rate_limit", { node: "verification", task: "verification.review.code_review", facts: { harness: "claude-code", fallback: ["codex", "gemini"], fallback_allowed: ["codex"] } });
    show({ display_status: "waiting", stop: s, rate_limit: { count: 2, cap: 5 } });
    const card = screen.getByRole("region", { name: "Waiting on the provider" });
    expect(card).toHaveTextContent("2 of 5 used");
    expect(card).toHaveTextContent("codex is allowed by the harness list");
    expect(card).toHaveTextContent("Kraft retries by itself");
    expect(within(card).queryByRole("button", { name: /Retry|for this attempt/ })).toBeNull();
  });

  // Only a step waiting for its machine gives its wait a reason.
  it.each([
    ["Waiting on CI", null],
    ["Waiting for a machine", "waiting for gpu-box (full)"],
  ])("%s: says why, and offers no Retry now: the server would refuse it", (title, reason) => {
    show({ display_status: "waiting", stop: stop("wait", { reason }) });
    const card = screen.getByRole("region", { name: title });
    if (reason) expect(card).toHaveTextContent(reason);
    expect(within(card).queryByRole("button", { name: /Retry/ })).toBeNull();
  });

  it.each([
    ["wait", "Waiting on CI", "next check"],
    ["rate_limit", "Waiting on the provider", "next retry"],
  ])("%s: the %s card's %s counts down with no new data", (kind, title, fact) => {
    vi.useFakeTimers({ toFake: ["Date", "setInterval", "clearInterval"] });
    try {
      vi.setSystemTime(new Date("2026-11-19T10:00:00Z"));
      show({ display_status: "waiting", stop: stop(kind, { reason: null, resume_at: "2026-11-19T10:04:30Z" }) });
      const check = () => within(screen.getByRole("region", { name: title })).getByText(fact).nextElementSibling;
      expect(check()).toHaveTextContent("in 4m");
      act(() => vi.advanceTimersByTime(120_000));
      expect(check()).toHaveTextContent("in 2m");
    } finally {
      vi.useRealTimers();
    }
  });

  it("slices: a parent says its children are the work, with their count, and offers no Retry", () => {
    // The server shows a parent whose slice needs the person under Needs you, and its own status stays waiting.
    show({ display_status: "needs_you", status: "waiting", stop: stop("slices"), slices: { done: 2, needs_you: 1, paused: 0, running: 0, queued: 0, dropped: 0, total: 3 } });
    const card = screen.getByRole("region", { name: "Waiting for slices" });
    expect(card).toHaveTextContent("slices2 done, 1 needs you");
    expect(within(card).queryByRole("button", { name: /Retry/ })).toBeNull();
    // A slice that needs the person is not "nothing needs doing".
    expect(card).toHaveTextContent("one needs you");
    expect(card).not.toHaveTextContent("nothing needs doing");
  });

  it("slices: a parent whose slices all run says nothing needs doing", () => {
    show({ display_status: "waiting", status: "waiting", stop: stop("slices"), slices: { done: 2, needs_you: 0, paused: 0, running: 1, queued: 0, dropped: 0, total: 3 } });
    expect(screen.getByRole("region", { name: "Waiting for slices" })).toHaveTextContent("nothing needs doing here");
  });

  it("conflict: the files the handler left and cleared, review and send back", async () => {
    const { h } = show({ display_status: "needs_you", stop: stop("conflict", { facts: { unresolved: ["search/cache.py", "search/reindex.py"], resolved: ["search/config.py"] } }) });
    const card = screen.getByRole("region", { name: "Rebase needs you" });
    expect(card).toHaveTextContent("unresolvedsearch/cache.py · search/reindex.py");
    expect(card).toHaveTextContent("resolvedsearch/config.py");
    await userEvent.click(within(card).getByRole("button", { name: "Send back with guidance" }));
    expect(h.onEscalate).toHaveBeenCalled();
    // Decisions §14: the review page on that node (W8).
    await userEvent.click(within(card).getByRole("button", { name: "Review the conflicts" }));
    expect(where).toBe("/work-items/w1/review?nodes=merge_request");
  });

  it("MR closed: who closed it, Reopen, a new MR from the node that opened it, and Cancel item…", async () => {
    const calls = stubFetch({ ...WRITES, "GET /work-items/w1/events": [200, [
      { seq: 1, work_item_id: "w1", type: "mr_opened", payload: { number: 142 }, node_id: "merge_request", created_at: "2026-09-13T09:00:00Z" },
      { seq: 2, work_item_id: "w1", type: "mr_closed", payload: { ref: 142, by: "mara" }, node_id: null, created_at: "2026-09-13T09:30:00Z" },
    ]] });
    const { h } = show({ display_status: "needs_you", stop: stop("mr_closed", { node: "mr_checks", task: null, facts: { ref: 142, url: "u" } }) });
    const card = screen.getByRole("region", { name: "MR !142 was closed on the forge" });
    await within(card).findByText(/closed by mara/);
    await userEvent.click(within(card).getByRole("button", { name: "Reopen !142" }));
    await userEvent.click(within(card).getByRole("button", { name: "Open a new MR" }));
    await waitFor(() => expect(posts(calls)).toHaveLength(2));
    expect(posts(calls)).toEqual([
      { method: "POST", path: "/work-items/w1/reopen-mr", body: {} },
      { method: "POST", path: "/work-items/w1/retry", body: { path: "merge_request" } },
    ]);
    await userEvent.click(within(card).getByRole("button", { name: "Cancel item…" }));
    expect(h.onCancel).toHaveBeenCalled();
  });

  it("MR closed on GitHub reads #N on the card and the Reopen button", async () => {
    const calls = stubFetch({ ...WRITES, "GET /work-items/w1/events": [200, [
      { seq: 1, work_item_id: "w1", type: "mr_opened", payload: { number: 142 }, node_id: "merge_request", created_at: "2026-09-13T09:00:00Z" },
      { seq: 2, work_item_id: "w1", type: "mr_closed", payload: { ref: 142, by: "mara" }, node_id: null, created_at: "2026-09-13T09:30:00Z" },
    ]] });
    const { h } = show({ display_status: "needs_you", stop: stop("mr_closed", { node: "mr_checks", task: null, facts: { ref: 142, url: "https://github.com/o/r/pull/142" } }) });
    const card = screen.getByRole("region", { name: "MR #142 was closed on the forge" });
    await within(card).findByText(/closed by mara/);
    await userEvent.click(within(card).getByRole("button", { name: "Reopen #142" }));
    await waitFor(() => expect(posts(calls)).toEqual([
      { method: "POST", path: "/work-items/w1/reopen-mr", body: {} },
    ]));
    expect(h.onCancel).not.toHaveBeenCalled();
  });

  it("MR closed without a URL in the stop reads #N from the item's MR ref", async () => {
    stubFetch({ ...WRITES, "GET /work-items/w1/events": [200, [
      { seq: 1, work_item_id: "w1", type: "mr_opened", payload: { number: 142 }, node_id: "merge_request", created_at: "2026-09-13T09:00:00Z" },
      { seq: 2, work_item_id: "w1", type: "mr_closed", payload: { ref: 142, by: "mara" }, node_id: null, created_at: "2026-09-13T09:30:00Z" },
    ]] });
    show({ display_status: "needs_you", stop: stop("mr_closed", { node: "mr_checks", task: null, facts: { ref: 142 } }), mr_ref: { number: 142, url: "https://github.com/o/r/pull/142" } });
    const card = screen.getByRole("region", { name: "MR #142 was closed on the forge" });
    within(card).getByRole("button", { name: "Reopen #142" });
  });

  it("done leads with the outcome: the MR, the diff, spend against the cap, the time taken; Archive is its one action", async () => {
    const calls = stubFetch({ ...WRITES, "POST /work-items/w1/archive": [200, {}] });
    const files = [{ path: "a.py", insertions: 12, deletions: 3 }, { path: "b.py", insertions: 1, deletions: 0 }] as DiffFile[];
    const { h } = { h: handlers() };
    routed(<StateCard item={detail({ display_status: "done", stop: null, mr_ref: { number: 42, url: "https://forge/mr/42" }, budget_cap: { cap_usd: 10, source: "item", spent_usd: 2.5 }, running_time: { running_s: 754, cap_minutes: null } })} files={files} {...h} />);
    const card = screen.getByRole("region", { name: "Done" });
    expect(within(card).getByRole("link", { name: "!42" })).toHaveAttribute("href", "https://forge/mr/42");
    expect(card).toHaveTextContent("changes2 files +13 −3");
    expect(card).toHaveTextContent("spent$2.50 of $10.00");
    expect(card).toHaveTextContent("took12m");
    expect(acts(card)).toEqual(["Archive"]);
    expect(within(card).getByRole("button", { name: "Archive" })).toHaveClass("btn-secondary");
    await userEvent.click(within(card).getByRole("button", { name: "Archive" }));
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
  });

  it.each([
    ["a GitHub pull request #N", "https://github.com/acme/app/pull/1401", "#1401"],
    ["a GitLab merge request !N", "https://gitlab.example/acme/app/-/merge_requests/1401", "!1401"],
  ])("done signs %s, as the board row does", (_, url, name) => {
    stubFetch();
    show({ display_status: "done", stop: null, mr_ref: { number: 1401, url } });
    expect(within(screen.getByRole("region", { name: "Done" })).getByRole("link", { name })).toHaveAttribute("href", url);
  });

  it("done with no MR says none was opened; a closed one says so", async () => {
    stubFetch();
    const { unmount } = show({ display_status: "done", stop: null, mr_ref: null });
    expect(screen.getByRole("region", { name: "Done" })).toHaveTextContent("No merge request was opened.");
    unmount();
    stubFetch({ "GET /work-items/w1/events": [200, [{ seq: 1, work_item_id: "w1", type: "mr_closed", payload: { ref: 42 }, node_id: null, created_at: "t" }]] });
    show({ display_status: "done", stop: null, mr_ref: { number: 42, url: "u" } });
    expect(await within(screen.getByRole("region", { name: "Done" })).findByText(/closed on the forge/)).toBeInTheDocument();
  });

  it("cancelled: the reason from the cancel event, Duplicate and Archive", async () => {
    stubFetch({ "GET /work-items/w1/events": [200, [{ seq: 1, work_item_id: "w1", type: "work_item_cancelled", payload: { reason: "superseded", node_id: "verification" }, node_id: "verification", created_at: "t" }]] });
    const { h } = show({ display_status: "cancelled", stop: null, started_at: "2026-09-13T09:00:00Z" });
    const card = screen.getByRole("region", { name: "Cancelled" });
    expect(await within(card).findByText("superseded")).toBeInTheDocument();
    expect(within(card).getByText("work kept")).toBeInTheDocument();
    await userEvent.click(within(card).getByRole("button", { name: "Duplicate as new item" }));
    expect(h.onDuplicate).toHaveBeenCalled();
  });

  // #1343: a cancelled item that never started made nothing, so its card
  // says so and carries no work-kept fact naming a branch or a worktree.
  it("cancelled before it started: nothing was made yet, and no work-kept fact", async () => {
    stubFetch({ "GET /work-items/w1/events": [200, [{ seq: 1, work_item_id: "w1", type: "work_item_cancelled", payload: { reason: "filed by mistake", node_id: null }, node_id: null, created_at: "t" }]] });
    show({ display_status: "cancelled", stop: null, started_at: null, current_node_id: null });
    const card = screen.getByRole("region", { name: "Cancelled" });
    expect(await within(card).findByText("filed by mistake")).toBeInTheDocument();
    expect(within(card).getByText(/nothing was made yet/)).toBeInTheDocument();
    expect(within(card).queryByText("work kept")).toBeNull();
    expect(card).not.toHaveTextContent("branch");
    expect(card).not.toHaveTextContent("worktree");
  });

  it("abandoned: its own card, with the reason the abandon recorded", async () => {
    stubFetch({ "GET /work-items/w1/events": [200, [{ seq: 1, work_item_id: "w1", type: "work_item_abandoned", payload: { reason: "refiled as w9" }, node_id: null, created_at: "t" }]] });
    const { h } = show({ display_status: "cancelled", stop: null, ended_reason: "refiled as w9" });
    const card = await screen.findByRole("region", { name: "Abandoned" });
    expect(within(card).getByText("refiled as w9")).toBeInTheDocument();
    expect(within(card).queryByText("work kept")).not.toBeInTheDocument();
    await userEvent.click(within(card).getByRole("button", { name: "Duplicate as new item" }));
    expect(h.onDuplicate).toHaveBeenCalled();
  });

  // The server's `actions` (F4): a door it does not list is no button; links and Open node stay.
  it.each<[string, Parameters<typeof detail>[0], string, string[]]>([
    ["a failed infra stop, the server refusing retry", { display_status: "failed", stop: stop("infra"), actions: ["escalate", "cancel"] }, "Failed", ["Check the repo settings", "Talk to the agent", "Open merge request →"]],
    ["a stuck stop, the server refusing escalate", { display_status: "needs_you", stop: stop("stuck"), actions: ["retry", "cancel"] }, "Stuck", ["Retry from open_draft", "Open merge request →"]],
    ["a conflict, the server refusing escalate", { display_status: "needs_you", stop: stop("conflict"), actions: ["cancel"] }, "Rebase needs you", ["Review the conflicts", "Open merge request →"]],
    ["cancelled, the server refusing archive", { display_status: "cancelled", stop: null, current_node_id: null, actions: [] }, "Cancelled", ["Duplicate as new item"]],
  ])("%s", (_name, over, title, labels) => {
    stubFetch();
    show(over);
    expect(acts(screen.getByRole("region", { name: title }))).toEqual(labels);
  });

  it.each([["running", null], ["needs_you", "gate"], ["needs_you", "question"], ["needs_you", "cap"], ["paused", null]])("renders nothing for %s (%s)", (display_status, kind) => {
    stubFetch();
    // A question with its text has the question card (Banner's QuestionCard); without it, the card below.
    const { container } = routed(<StateCard item={detail({ display_status: display_status as never, stop: kind ? stop(kind) : null, needs_context_question: "Keep the header?" })} {...handlers()} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("PausedCard", () => {
  const paused = (hook: string) => ({ id: hook, hook_point: hook, status: "paused", node_id: "verification" }) as WorkerSession;

  it("resumes with the steer, or without one", async () => {
    const calls = stubFetch(WRITES);
    const reload = vi.fn();
    render(<PausedCard item={detail({ display_status: "paused", worker_sessions: [paused("verification.review.code_review")] })} reload={reload} />);
    // One primary at a time: Resume, then Resume with steer once a steer is typed.
    expect(screen.queryByRole("button", { name: "Resume with steer" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Resume" }));
    await userEvent.type(screen.getByLabelText("Steer"), "look at reindex first");
    expect(screen.queryByRole("button", { name: "Resume" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Resume with steer" }));
    await waitFor(() => expect(posts(calls)).toHaveLength(2));
    expect(posts(calls).map((c) => c.body)).toEqual([{ steer: null }, { steer: "look at reindex first" }]);
  });

  it("names a run paused inside a slice group by its body node", () => {
    render(<PausedCard item={sliced("slices.verification", { display_status: "paused", worker_sessions: [] })} reload={() => {}} />);
    expect(screen.getByRole("region", { name: "Paused" })).toHaveTextContent("at verification");
  });

  it("says when a broken base paused it, and who broke it", async () => {
    stubFetch({ "GET /work-items/w1/events": [200, [{ type: "paused_by_broken_base", payload: { broken_by: "w7", follow_up_bead: null }, created_at: "2026-10-23T16:57:04Z", node_id: null }]] });
    routed(<PausedCard item={detail({ display_status: "paused", worker_sessions: [] })} reload={() => {}} />);
    expect(await screen.findByText(BROKEN_BASE_TEXT)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "w7" })).toHaveAttribute("href", "/work-items/w7");
    expect(screen.queryByText("follow-up")).toBeNull();
  });

  it("offers no Resume when the server's actions refuse it (F4)", () => {
    render(<PausedCard item={detail({ display_status: "paused", worker_sessions: [paused("verification.review.code_review")], actions: ["steer", "cancel"] })} reload={() => {}} />);
    expect(screen.queryByRole("button", { name: /Resume/ })).toBeNull();
  });

  it("resumes with the steer on ⌘↵, and not with an empty one", async () => {
    const calls = stubFetch(WRITES);
    render(<PausedCard item={detail({ display_status: "paused", worker_sessions: [paused("verification.review.code_review")] })} reload={() => {}} />);
    await userEvent.click(screen.getByLabelText("Steer"));
    await userEvent.keyboard("{Meta>}{Enter}{/Meta}");
    expect(posts(calls)).toEqual([]);
    await userEvent.type(screen.getByLabelText("Steer"), "look at reindex first");
    await userEvent.keyboard("{Meta>}{Enter}{/Meta}");
    await waitFor(() => expect(posts(calls).map((c) => c.body)).toEqual([{ steer: "look at reindex first" }]));
  });

  it("offers plain Resume only when the item is not steerable, since the server refuses a steer then", async () => {
    const calls = stubFetch(WRITES);
    const reload = vi.fn();
    render(<PausedCard item={detail({ display_status: "paused", steerable: false, worker_sessions: [paused("verification.review.code_review"), paused("verification.review.automated_review")] })} reload={reload} />);
    expect(screen.queryByLabelText("Steer")).toBeNull();
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.queryByRole("button", { name: "Resume with steer" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Resume" }));
    await waitFor(() => expect(reload).toHaveBeenCalled());
    expect(posts(calls).map((c) => c.body)).toEqual([{ steer: null }]);
  });

  it("sends the steer to one paused task when several are paused and one is picked", async () => {
    const calls = stubFetch(WRITES);
    render(<PausedCard item={detail({ display_status: "paused", worker_sessions: [paused("verification.review.code_review"), paused("verification.review.automated_review")] })} reload={() => {}} />);
    await userEvent.selectOptions(screen.getByRole("combobox"), "verification.review.automated_review");
    await userEvent.type(screen.getByLabelText("Steer"), "only you");
    await userEvent.click(screen.getByRole("button", { name: "Resume with steer" }));
    await waitFor(() => expect(posts(calls)).toEqual([{ method: "POST", path: "/work-items/w1/resume", body: { steer: null, steers: { "verification.review.automated_review": "only you" } } }]));
  });

  it("for a never-started item is the Not started card, with no steer and no Resume", () => {
    render(<PausedCard item={detail({ display_status: "paused", current_node_id: null, worker_sessions: [] })} reload={() => {}} />);
    expect(screen.getByRole("region", { name: "Not started" })).toHaveTextContent("Nothing has run, and nothing spends tokens until you start it. Start runs it from");
    expect(screen.queryByRole("region", { name: "Paused" })).toBeNull();
    expect(screen.queryByLabelText("Steer")).toBeNull();
    expect(screen.queryByRole("button", { name: /Resume/ })).toBeNull();
  });

  it("is only for a paused item", () => {
    const { container } = render(<PausedCard item={detail({ display_status: "running" })} reload={() => {}} />);
    expect(container).toBeEmptyDOMElement();
  });
});

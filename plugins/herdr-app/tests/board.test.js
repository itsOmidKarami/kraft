// The panel's rules. `node --test plugins/herdr-app/tests/board.test.js`
process.env.TZ = "UTC";

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { test } from "node:test";

import * as board from "../mods/kraft/board.js";

const contract = JSON.parse(readFileSync(new URL("../contract.json", import.meta.url), "utf8"));

const gate = (id, artifact = null) => ({ id, kind: "gate", artifact, nodes: null });
const work = (id) => ({ id, kind: "exec", artifact: null, nodes: null, tasks: [`${id}.main.build`] });
const CHAIN = [
  work("spec"), gate("spec_approval", "spec"),
  work("plan"), gate("plan_approval", "plan"),
  work("chain_revision"), gate("chain_revision_approval", "chain_revision"),
  work("implementation"), gate("local_review", "work_brief"),
  work("draft_merge_request"), gate("final_review", "review_brief"),
  work("merge"),
];

/** A finished session of a node's own agent task. */
const ran = (node_id, over = {}) => ({ node_id, status: "done", hook_point: `${node_id}.main.build`, harness: "claude", ...over });
/** An item as `view show` gives it, running unless `over` says otherwise. */
const detail = (over = {}) => ({
  id: "ab12cd34", title: "Add export", repo: "/code/app",
  status: "active", display_status: "running", current_node_id: "implementation",
  pending_gate: null, gate_artifact: null, review_head: null, updated_at: "2026-12-22T10:00:00Z",
  actions: [], stop: null, stop_reason: null, slices: null, takeover: null, with_agent: null,
  worker_sessions: [ran("implementation")],
  chain_definition: { nodes: CHAIN },
  ...over,
});
/** The same item waiting at `id`, with its document on disk. */
const at = (id, over = {}) => detail({
  status: "needs_human", display_status: "needs_you", current_node_id: id, pending_gate: id,
  gate_artifact: `items/ab12cd34/docs/${id}.md`, actions: ["approve", "reject"], ...over,
});
/** An item as `view list` gives it. */
const row = (id, display_status, over = {}) => ({
  id, title: `Item ${id}`, repo: "/code/app", display_status, current_node_id: "implementation",
  pending_gate: null, takeover: null, ...over,
});
const child = (id, display_status) => ({ id, title: `Slice ${id}`, display_status, current_node_id: "build", takeover: null });
const reviewer = (over = {}) => ({ node_id: "spec_approval", status: "running", hook_point: "spec_approval.auto_review", ...over });
const ids = (rows) => rows.map((r) => r.id);

/** One `test` per named case, so a failure names the case. */
const cases = (name, table, check) => {
  for (const [label, ...args] of table) test(`${name}: ${label}`, () => check(...args));
};

// --- states and rows

test("every status Kraft can show has a state, and only needs_you and failed are blocked", () => {
  assert.deepEqual(Object.keys(board.STATES).sort(), [...contract.statuses].sort());
  const having = (state) => contract.statuses.filter((s) => board.STATES[s] === state);
  assert.deepEqual(having("blocked"), ["needs_you", "failed"]);
  assert.deepEqual(having("working"), ["running", "escalated", "taken_over"]);
});

test("items that need a person come first, and Kraft's order holds inside a group", () => {
  const order = ["running", "paused", "needs_you", "queued", "failed", "taken_over", "escalated"];
  assert.deepEqual(ids(board.rows(order.map((s) => row(s, s)))),
    ["needs_you", "failed", "paused", "taken_over", "running", "escalated", "queued"]);
});

test("finished items are left out", () => {
  assert.deepEqual(board.rows(["done", "cancelled", "archived"].map((s) => row(s, s))), []);
});

test("a slice that needs a person has a row under its parent, and only it counts", () => {
  const rows = board.rows([
    row("other", "failed"),
    row("parent", "needs_you", { repo: "/code/lib", slices: { needs_you: 1 }, children: [child("ok", "running"), child("bad", "failed")] }),
  ]);
  assert.deepEqual(ids(rows), ["other", "parent", "bad"]);
  assert.equal(rows[2].repo, "/code/lib");
  assert.equal(rows[2].parentId, "parent");
  assert.equal(board.needCount(rows, {}), 2);
});

test("a parent isn't counted while a helper agent works on its slice", () => {
  const rows = board.rows([row("parent", "needs_you", { slices: { needs_you: 1 }, children: [child("kid", "escalated")] })]);
  assert.deepEqual([ids(rows), board.needCount(rows, {})], [["parent"], 0]);
});

test("neither a slice under review nor its parent is counted", () => {
  const rows = board.rows([row("parent", "needs_you", { slices: { needs_you: 1 }, children: [child("kid", "needs_you")] })]);
  assert.equal(board.needCount(rows, { kid: at("spec_approval", { id: "kid", worker_sessions: [reviewer()] }) }), 0);
});

const under = (id, parentId) => ({ id, parentId });
const plain = (...names) => names.map((id) => ({ id, parentId: null }));
cases("the open row keeps its place", [
  ["it dropped", plain("b", "c", "a"), plain("a", "b", "c"), "a", ["a", "b", "c"]],
  ["it rose", plain("c", "a", "b"), plain("a", "b", "c"), "c", ["a", "b", "c"]],
  ["another one came first", plain("new", "a", "b"), plain("a", "b"), "b", ["new", "b", "a"]],
  ["the list got shorter", plain("a"), plain("x", "y", "a"), "a", ["a"]],
  ["its slices stay with it", [...plain("b", "p"), under("k", "p")], [...plain("p"), under("k", "p"), ...plain("b")], "k", ["p", "k", "b"]],
  ["it never splits a parent from its slices", [...plain("p"), under("k", "p"), ...plain("a")], plain("x", "a"), "a", ["p", "k", "a"]],
  ["it is gone", plain("b", "c"), plain("a", "b", "c"), "a", ["b", "c"]],
  ["nothing is open", plain("b", "a"), plain("a", "b"), null, ["b", "a"]],
], (next, before, open, expected) => assert.deepEqual(ids(board.hold(next, before, open)), expected));

// --- labels

cases("label and state", [
  ["a gate", row("a", "needs_you", { pending_gate: "plan_approval" }), at("plan_approval"), "approve plan", "blocked"],
  ["a gate before its detail is read", row("a", "needs_you", { pending_gate: "plan_approval" }), null, "approve plan", "blocked"],
  ["a slice's gate, known from its detail", child("a", "needs_you"), at("spec_approval"), "approve spec", "blocked"],
  ["queued at a gate", row("a", "queued", { pending_gate: "plan_approval" }), null, "queued", "idle"],
  ["running", row("a", "running"), null, "implementation", "working"],
  ["taken over", row("a", "taken_over", { takeover: { since: "2026-12-22T09:05:00Z" } }), null, "taken over since 09:05", "working"],
  ["under review", row("a", "needs_you", { pending_gate: "spec_approval" }), at("spec_approval", { worker_sessions: [reviewer()] }), "being reviewed", "working"],
  ["a review of an earlier gate", row("a", "needs_you", { pending_gate: "plan_approval" }), at("spec_approval", { worker_sessions: [reviewer()] }), "approve plan", "blocked"],
  ["a tool permission", row("a", "needs_you"), detail({ display_status: "needs_you" }), "asking permission", "blocked"],
  ["a parent whose slice needs you", row("a", "needs_you"), detail({ display_status: "needs_you", slices: { needs_you: 1 } }), "needs you", "blocked"],
  ["a question", row("a", "needs_you"), detail({ display_status: "needs_you", stop: { kind: "question" } }), "needs you", "blocked"],
  ["failed", row("a", "failed"), null, "failed", "blocked"],
  ["blocked by another item", row("a", "blocked"), null, "after another item", "idle"],
  ["a status this mod doesn't know", row("a", "brand_new"), null, "brand new", "unknown"],
  ["no status, from an older Kraft", row("a", null), null, "unknown", "unknown"],
  ["queued at a gate, its detail still under review", row("a", "queued", { pending_gate: "spec_approval" }), at("spec_approval", { worker_sessions: [reviewer()] }), "queued", "idle"],
], (item, d, label, state) => {
  assert.equal(board.label(item, d), label);
  assert.equal(board.state(item, d), state);
});

cases("under review", [
  ["a running reviewer", at("spec_approval", { worker_sessions: [reviewer()] }), true],
  ["a reviewer about to start", at("spec_approval", { worker_sessions: [reviewer({ status: "pending" })] }), true],
  ["an agent that holds the gate", at("spec_approval", { with_agent: { kind: "gate_review" } }), true],
  ["a finished reviewer", at("spec_approval", { worker_sessions: [reviewer({ status: "done" })] }), false],
  ["a session on another node", at("spec_approval", { worker_sessions: [reviewer({ node_id: "spec" })] }), false],
  ["a helper agent", at("spec_approval", { worker_sessions: [reviewer({ hook_point: "escalation" })] }), false],
  ["no gate", detail({ worker_sessions: [reviewer()] }), false],
], (d, expected) => assert.equal(board.underReview(d), expected));

cases("why", [
  ["a gate, which its label names", at("plan_approval", { stop_reason: "waiting at plan_approval" }), ""],
  ["a stop", detail({ stop_reason: "tests failed\nlong trace" }), "tests failed"],
  ["a question, whole", detail({ stop: { kind: "question" }, stop_reason: "needs_context: Keep the header?\nOr drop it?" }), "Keep the header?\nOr drop it?"],
  ["a question's blank ends", detail({ stop: { kind: "question" }, stop_reason: "needs_context: Which one? \n" }), "Which one?"],
  ["nothing to explain", detail(), ""],
], (d, expected) => assert.equal(board.why(d), expected));

// --- buttons

const without = (id) => CHAIN.filter((n) => n.id !== id);
cases("Approve", [
  ["a spec", at("spec_approval"), true, false],
  ["a plan", at("plan_approval"), true, false],
  ["the local review", at("local_review"), true, false],
  ["the final review", at("final_review"), false, true],
  ["a chain revision", at("chain_revision_approval"), false, true],
  ["a custom gate", at("extra", { chain_definition: { nodes: [gate("extra", "audit"), ...CHAIN] } }), false, true],
  ["a gate with no document", at("extra", { chain_definition: { nodes: [gate("extra"), ...CHAIN] } }), false, true],
  ["a chain with no final review", at("plan_approval", { chain_definition: { nodes: without("final_review") } }), false, true],
  ["a final review that comes first", at("plan_approval", { chain_definition: { nodes: [gate("final_review", "review_brief"), ...without("final_review")] } }), false, true],
  ["a gate inside a group", at("inner", { chain_definition: { nodes: [{ ...work("group"), nodes: [gate("inner", "plan")] }, ...CHAIN] } }), true, false],
  ["a head to name", at("local_review", { review_head: "abc" }), false, true],
  ["a document that isn't there", at("spec_approval", { gate_artifact: null }), false, true],
  ["not offered by Kraft", at("spec_approval", { actions: ["reject"] }), false, false],
], (d, shown, elsewhere) => {
  assert.equal(board.buttons(d).includes("approve"), shown);
  assert.equal(board.approveElsewhere(d), elsewhere);
});

cases("buttons", [
  ["a spec gate", at("spec_approval"), ["read", "approve", "reject", "log", "web"]],
  ["the local review", at("local_review"), ["read", "diff", "approve", "reject", "takeover", "log", "web"]],
  ["the final review", at("final_review"), ["read", "diff", "reject", "takeover", "log", "web"]],
  ["a chain revision", at("chain_revision_approval"), ["read", "reject", "log", "web"]],
  ["retry at a gate", at("final_review", { actions: ["reject", "retry"] }), ["read", "diff", "reject", "takeover", "log", "web"]],
  ["a question", detail({ status: "needs_human", display_status: "needs_you", stop: { kind: "question" }, actions: ["resume", "retry"] }), ["answer", "retry", "takeover", "log", "web"]],
  ["paused", detail({ status: "paused", display_status: "paused", actions: ["resume"] }), ["resume", "takeover", "log", "web"]],
  ["failed", detail({ status: "needs_human", display_status: "failed", actions: ["retry"] }), ["retry", "takeover", "log", "web"]],
  ["running", detail({ actions: ["pause"] }), ["log", "web"]],
  ["filed paused", detail({ status: "paused", display_status: "paused", current_node_id: null, worker_sessions: [], actions: ["resume"] }), ["resume", "web"]],
  ["paused before its step ran", detail({ status: "paused", display_status: "paused", current_node_id: "verification", actions: ["resume"] }), ["resume", "log", "web"]],
  ["taken over", detail({ status: "paused", display_status: "taken_over", actions: ["resume"] }), ["session", "log", "web"]],
], (d, expected) => assert.deepEqual(board.buttons(d), expected));

/** Stopped at `id`, away from a waiting gate. */
const stopped = (id, kind, sessions) =>
  detail({ status: "needs_human", display_status: "failed", current_node_id: id, stop: { kind }, worker_sessions: sessions });
cases("Take over", [
  ["a plan gate", at("plan_approval"), false],
  ["a step's own agent ran", stopped("implementation", "failed", [ran("implementation")]), true],
  ["only the repair agent ran", stopped("implementation", "cap", [ran("implementation", { hook_point: "implementation.fix_loop.repair.fix" })]), true],
  ["a repair named like the judge ran", stopped("implementation", "cap", [ran("implementation", { hook_point: "implementation.fix_loop.judge-notes.fix" })]), true],
  ["only the fix loop's judge ran", stopped("implementation", "cap", [ran("implementation", { hook_point: "implementation.fix_loop.judge" })]), false],
  ["only the judge of a node in the group ran", stopped("implementation", "cap", [ran("implementation", { hook_point: "implementation.build.fix_loop.judge" })]), false],
  ["only the helper of a node in the group ran", stopped("implementation", "failed", [ran("implementation", { hook_point: "implementation.build.escalation.help" })]), false],
  ["only the step's helper agent ran", stopped("implementation", "failed", [ran("implementation", { hook_point: "implementation.escalation" })]), false],
  ["failed at a gate its reviewer read", stopped("local_review", "failed", [ran("local_review", { hook_point: "local_review.auto_review" })]), false],
  ["failed at a gate that got a reply", stopped("local_review", "failed", [ran("local_review", { hook_point: "local_review.reply" })]), false],
  ["a step that is itself called reply", stopped("implementation", "failed", [ran("implementation", { hook_point: "implementation.reply.write" })]), true],
  ["only a command ran", stopped("merge", "failed", [ran("merge", { harness: null })]), false],
  ["only a helper agent ran", stopped("implementation", "failed", [ran("implementation", { hook_point: "escalation" })]), false],
  ["rejected too often at a spec", stopped("spec_approval", "cap", [ran("spec"), reviewer()]), false],
  ["rejected too often at the local review", stopped("local_review", "cap", [ran("implementation")]), true],
  ["handed back at the local review", stopped("local_review", "takeover", [ran("implementation")]), true],
  ["a cap away from a gate", stopped("merge", "cap", [ran("implementation")]), false],
  ["failed at a gate", stopped("local_review", "failed", [ran("implementation")]), false],
], (d, expected) => assert.equal(board.buttons(d).includes("takeover"), expected));

// --- commands and tabs

cases("command", [
  ["approve", "approve", undefined, ["item", "approve", "ab12cd34", "--gate", "plan_approval"]],
  ["reject, a note that looks like a flag", "reject", "-1 on this", ["item", "reject", "ab12cd34", "--gate", "plan_approval", "--note=-1 on this"]],
  ["answer", "answer", "--keep it", ["item", "resume", "ab12cd34", "--steer=--keep it"]],
  ["resume", "resume", undefined, ["item", "resume", "ab12cd34"]],
  ["retry", "retry", undefined, ["item", "retry", "ab12cd34"]],
], (verb, text, expected) => assert.deepEqual(board.command(verb, at("plan_approval"), text), expected));

cases("tab", [
  ["read", "ab12cd34 plan_approval", false, ["view", "artifact", "ab12cd34"]],
  ["diff", "ab12cd34 diff", false, ["view", "diff", "ab12cd34"]],
  ["takeover", "ab12cd34 Add export", false, ["item", "takeover", "ab12cd34"]],
  ["session", "ab12cd34 Add export", true, null],
  ["log", "ab12cd34 log", false, ["view", "logs", "ab12cd34", "-f"]],
  ["console", "Kraft console", true, ["console"]],
].map(([verb, ...rest]) => [verb, verb, ...rest]), (verb, name, reuse, args) =>
  assert.deepEqual(board.tab(verb, at("plan_approval")), { name, reuse, args }));

/** A program in a folder of its own, for a test that runs one. */
const program = (name, script) => {
  const path = join(mkdtempSync(join(tmpdir(), "kraft-panel-")), name);
  writeFileSync(path, `#!/bin/sh\n${script}\n`, { mode: 0o755 });
  return path;
};

cases("a tab keeps a shell open after kraft ends, and its arguments stay arguments", [
  ["no settings", [], "|view|a; rm b|\nshell -l\n"],
  ["a setting", ["KRAFT_HOME=/my kraft"], "/my kraft|view|a; rm b|\nshell -l\n"],
], (env, printed) => {
  const kraft = program("kraft", 'printf "%s|" "$KRAFT_HOME" "$@"; echo');
  const [sh, ...args] = board.shellArgv(env, ["view", "a; rm b"]);
  const { KRAFT_HOME: _, ...rest } = process.env;
  assert.equal(execFileSync(sh, args, {
    env: { ...rest, PATH: `${dirname(kraft)}:${process.env.PATH}`, SHELL: program("shell", 'echo "shell $@"') },
    encoding: "utf8",
  }), printed);
});

test("which Kraft comes from the person's own login shell, whatever else it prints", () => {
  const shell = program("shell", 'echo "Welcome KRAFT_HOME=/no"; KRAFT_PORT=9000 KRAFT_HOME="/my kraft" KRAFT_X=1 KRAFT_HOST= SAID="$1" sh -c "$2"');
  const { KRAFT_HOME: _, KRAFT_PORT: __, ...env } = process.env;
  const printed = execFileSync("sh", board.SETTINGS, { env: { ...env, SHELL: shell }, encoding: "utf8" });
  assert.match(printed, /^SAID=-ilc$/m); // zsh reads .zshrc only with -i
  assert.deepEqual(board.settings({ code: 0, stdout: printed }).sort(), ["KRAFT_HOME=/my kraft", "KRAFT_PORT=9000"]);
  assert.deepEqual(board.settings({ code: 0, stdout: "HOME=/me\n" }), []);
  assert.equal(board.settings({ code: 1, stdout: "" }), null);
});

test("kraft runs as itself when the shell sets nothing", () => {
  assert.deepEqual(board.kraftArgv([], ["view"]), ["kraft", "view"]);
  assert.deepEqual(board.kraftArgv(["KRAFT_PORT=1"], ["view"]), ["env", "KRAFT_PORT=1", "kraft", "view"]);
});

const tabOf = (id, name, named = true) => ({ id, name, named });
const pane = (tab, shell) => ({ tab, program: { shell } });
cases("the tab that still runs a command", [
  ["running", [tabOf("t1", "Kraft console")], [pane("t1", false)], "t1"],
  ["quit, only its shell is left", [tabOf("t1", "Kraft console")], [pane("t1", true)], undefined],
  ["quit, and opened again", [tabOf("t1", "Kraft console"), tabOf("t2", "Kraft console")], [pane("t1", true), pane("t2", false)], "t2"],
  ["another tab", [tabOf("t1", "notes")], [pane("t1", false)], undefined],
  ["a name nobody gave", [tabOf("t1", "Kraft console", false)], [pane("t1", false)], undefined],
  ["beside a mod's pane", [tabOf("t1", "Kraft console")], [{ tab: "t1", mod: "files" }, pane("t1", true)], undefined],
], (tabs, panes, id) => assert.equal(board.runningTab(tabs, panes, "Kraft console")?.id, id));

test("a note needs text", () => {
  assert.deepEqual(["", " \n", "no"].map(board.canSend), [false, false, true]);
});

cases("an item that is still as it was drawn", [
  ["nothing moved", {}, true],
  ["another gate", { pending_gate: "local_review" }, false],
  ["the same gate, reworked", { updated_at: "2026-12-22T10:01:00Z" }, false],
], (moved, same) => assert.equal(board.sameGate(at("plan_approval"), at("plan_approval", moved)), same));

// --- announcements

/** Polls in turn as the panel does: which details are read, then what is news. */
const poll = (steps, memory = { startedAt: 0, stops: {} }, open = "a") => {
  const details = {};
  return steps.map(([items, answers = {}], i) => {
    const rows = board.rows(items);
    for (const id of board.needsDetail(memory, rows, details, open, i)) {
      if (answers[id]) details[id] = answers[id]; else delete details[id];
    }
    const told = board.announce(memory, i + 1, rows, details);
    memory = told.memory;
    return told.news.map((n) => `${n.id}: ${n.body}`);
  });
};
const spec = [[row("a", "needs_you", { pending_gate: "spec_approval" })], { a: at("spec_approval", { id: "a" }) }];
const planned = [[row("a", "needs_you", { pending_gate: "plan_approval" })], { a: at("plan_approval", { id: "a" }) }];
const reviewing = [spec[0], { a: at("spec_approval", { id: "a", worker_sessions: [reviewer()] }) }];
const planReviewed = [planned[0], { a: at("plan_approval", { id: "a", with_agent: { kind: "gate_review" } }) }];
const running = [[row("a", "running")]];
const unread = [spec[0], {}];
const slice = [
  [row("p", "needs_you", { slices: { needs_you: 1 }, children: [child("kid", "needs_you")] })],
  { kid: at("spec_approval", { id: "kid" }) },
];
const sliceReviewed = [slice[0], { kid: at("spec_approval", { id: "kid", worker_sessions: [reviewer()] }) }];
const sliceMoved = [slice[0], { kid: at("plan_approval", { id: "kid" }) }];

cases("news", [
  ["one stop, once", [spec, spec], [["a: approve spec"], []]],
  ["from gate to gate", [spec, planned], [["a: approve spec"], ["a: approve plan"]]],
  ["stopped again after running", [spec, running, spec], [["a: approve spec"], [], ["a: approve spec"]]],
  ["after the reviewer leaves", [reviewing, reviewing, spec], [[], [], ["a: approve spec"]]],
  ["a reviewer that starts late", [spec, reviewing, spec], [["a: approve spec"], [], []]],
  ["the next gate, first seen under review", [spec, planReviewed, planned], [["a: approve spec"], [], ["a: approve plan"]]],
  ["a slice's reviewer that starts late", [slice, sliceReviewed, slice], [["kid: approve spec"], [], []]],
  ["a detail that can't be read waits", [unread, spec], [[], ["a: approve spec"]]],
  ["a slice, under its own name", [slice, slice], [["kid: approve spec"], []]],
  ["a slice from gate to gate", [slice, sliceMoved], [["kid: approve spec"], ["kid: approve plan"]]],
], (steps, expected) => assert.deepEqual(poll(steps), expected));

cases("the first run is silent", [
  ["about what already waits", [spec, spec, planned], [[], [], ["a: approve plan"]]],
  ["also when a detail couldn't be read", [unread, spec, planned], [[], [], ["a: approve plan"]]],
], (steps, expected) => assert.deepEqual(poll(steps, null), expected));

test("a stop whose detail can't be read again keeps its record", () => {
  const memory = { startedAt: 1, stops: { a: "needs_you spec_approval" } };
  const { memory: after, news } = board.announce(memory, 2, board.rows(spec[0]), {});
  assert.deepEqual([after.stops, news], [memory.stops, []]);
});

test("a failed item's news is its stop reason", () => {
  const items = [row("a", "failed")];
  const told = board.announce({ startedAt: 0, stops: {} }, 1, board.rows(items),
    { a: detail({ id: "a", display_status: "failed", stop_reason: "tests failed\ntrace" }) });
  assert.deepEqual(told.news, [{ id: "a", title: "Item a", body: "tests failed" }]);
});

test("an item that gives no reason is told by its label", () => {
  const told = board.announce({ startedAt: 0, stops: {} }, 1, board.rows([row("a", "failed")]),
    { a: detail({ id: "a", display_status: "failed" }) });
  assert.equal(told.news[0].body, "failed");
});

cases("many at once", [["three", 3, 3], ["four", 4, 1]], (count, news) => {
  const items = Array.from({ length: count }, (_, i) => row(`i${i}`, "failed"));
  const details = Object.fromEntries(items.map((i) => [i.id, detail({ id: i.id, display_status: "failed" })]));
  const told = board.announce({ startedAt: 0, stops: {} }, 1, board.rows(items), details);
  assert.equal(told.news.length, news);
  if (news === 1) assert.deepEqual(told.news[0], { id: null, title: "4 items need you", body: "Kraft" });
});

test("an answer older than the last one recorded is ignored", () => {
  const memory = { startedAt: 5, stops: {} };
  assert.deepEqual(board.announce(memory, 4, board.rows(spec[0]), spec[1]), { memory, news: [] });
});

test("the memory object is the same when nothing changed, so nothing is written", () => {
  const memory = { startedAt: 1, stops: { a: "needs_you spec_approval" } };
  assert.equal(board.announce(memory, 2, board.rows(spec[0]), spec[1]).memory, memory);
});

test("details are read only where they can change something", () => {
  const known = { startedAt: 1, stops: { a: "needs_you spec_approval", b: "failed " } };
  const rows = board.rows([spec[0][0], row("b", "failed"), row("c", "running"), slice[0][0]]);
  const details = { a: spec[1].a, b: detail({ id: "b", display_status: "failed" }), kid: slice[1].kid };
  assert.deepEqual(board.needsDetail(known, rows, details, "a", 0), ["a", "kid"]);
  assert.deepEqual(board.needsDetail(known, rows, details, "c", 0), ["kid", "c", "a"]);
  assert.deepEqual(board.needsDetail(known, rows, {}, null, 0), ["a", "b", "kid"]);
  assert.deepEqual(board.needsDetail(known, rows, { ...details, a: reviewing[1].a }, null, 0), ["a", "kid"]);
});

test("gates told already are read again one a poll, in turn", () => {
  const gates = ["a", "b", "c"].map((id) => row(id, "needs_you", { pending_gate: "spec_approval" }));
  const known = { startedAt: 1, stops: Object.fromEntries(gates.map(({ id }) => [id, "needs_you spec_approval"])) };
  const details = Object.fromEntries(gates.map(({ id }) => [id, at("spec_approval", { id })]));
  const read = (turn) => board.needsDetail(known, board.rows(gates), details, null, turn);
  assert.deepEqual([0, 1, 2, 3].map(read), [["a"], ["b"], ["c"], ["a"]]);
});

// --- telling, asking and failing

cases("where a notification goes", [
  ["Herdr in front", true, false, "herdr"],
  ["Herdr in front, a newer Herdr", true, true, "herdr"],
  ["another app in front, a newer Herdr", false, true, "system"],
  ["another app in front", false, false, "osascript"],
], (active, has, expected) => assert.equal(board.channel(active, has), expected));

test("osascript gets the title as an argument, whatever is in it", () => {
  const title = '-e "x" \\ & (do shell script "id")';
  const args = board.osascriptArgs(title, "plan_approval");
  assert.deepEqual(args.slice(args.indexOf("--")), ["--", title, "plan_approval"]);
  assert.equal(args.slice(0, args.indexOf("--")).some((a) => a.includes("do shell script")), false);
});

test("the panel asks less often while hidden", () => {
  assert.deepEqual([board.interval(true), board.interval(false)], [10_000, 30_000]);
});

const NO_SERVER = "kraft: no Kraft server at http://127.0.0.1:8765 — start one with `kraft`";
cases("problem", [
  ["no server", { result: { code: 1, stdout: "", stderr: NO_SERVER } }, 300, "Kraft isn't running", NO_SERVER.slice(7)],
  ["no command", { error: new Error("no such file") }, 5, "Can't find the `kraft` command", "Put it on your login shell's PATH."],
  ["no command, said by env", { result: { code: 127, stdout: "", stderr: "env: kraft: No such file or directory" } }, 5, "Can't find the `kraft` command", "Put it on your login shell's PATH."],
  ["no answer", { error: new Error("timed out") }, 15_000, "Kraft didn't answer", "The panel keeps trying."],
  ["another error", { result: { code: 1, stdout: "", stderr: "kraft: sign in first\nmore" } }, 300, "sign in first", ""],
  ["not JSON", { result: { code: 0, stdout: "hello", stderr: "" } }, 300, "Unexpected answer from kraft", "Update Kraft, then try again."],
], (outcome, elapsed, title, text) => assert.deepEqual(board.problem(outcome, elapsed), { title, detail: text }));

cases("Kraft's reply", [
  ["done", { code: 0, stdout: "approved plan_approval on a; the item is now running\n", stderr: "a warning" }, "approved plan_approval on a; the item is now running"],
  ["refused", { code: 1, stdout: "", stderr: "kraft: no gate is pending\n" }, "no gate is pending"],
  ["refused on stdout", { code: 1, stdout: "kraft: not now\n", stderr: "" }, "not now"],
  ["silent", { code: 2, stdout: "", stderr: "" }, "kraft ended with code 2"],
], (result, expected) => assert.equal(board.reply(result), expected));

// --- folding

const panel = (px) => ({ id: "k", type: "block", content: { mod: "kraft" }, size: { px } });
const main = { id: "main", type: "block", content: { tab: "active" } };
cases("the panel's place in the layout", [
  ["beside the tabs", { type: "row", children: [main, panel(320)] }, "k"],
  ["after another mod", { type: "row", children: [{ ...panel(268), id: "side", content: { mod: "files" } }, panel(320)] }, "k"],
  ["deeper", { type: "row", children: [main, { type: "row", children: [panel(320)] }] }, "k"],
  ["under the tabs, where px is a height", { type: "column", children: [main, panel(320)] }, undefined],
  ["with no width of its own", { type: "row", children: [main, { ...panel(1), size: { weight: 1 } }] }, undefined],
  ["not in it", { type: "row", children: [main] }, undefined],
  ["no layout, during a check", null, undefined],
], (layout, id) => assert.equal(board.dockOf(layout)?.id, id));

cases("folding", [
  ["open", 320, undefined, false, 44],
  ["the narrowest open one", 160, undefined, false, 44],
  ["folded", 44, 400, true, 400],
  ["folded, no width remembered", 44, undefined, true, 320],
  ["dragged narrow", 120, 90, true, 320],
], (px, remembered, folded, next) => {
  assert.equal(board.narrow(px), folded);
  assert.equal(board.nextWidth(panel(px), remembered), next);
});

// --- words

cases("a gate's name", [
  ["what it approves", "spec_approval", "approve spec"],
  ["one not named after its document", "local_review", "approve local review"],
  ["with dashes", "api-design-approval", "approve api design"],
  ["the word in the middle", "pre_approval_check", "approve pre approval check"],
], (id, name) => assert.equal(board.gateName(id), name));

test("a button starts with a capital", () => assert.equal(board.sentence("approve spec"), "Approve spec"));

test("a running row names its node in words", () =>
  assert.equal(board.label(row("a", "running", { current_node_id: "draft_merge_request" })), "draft merge request"));

cases("which item a row is", [
  ["its repo and id", { id: "a", repo: "/code/app" }, "app · a"],
  ["a folder with a slash at the end", { id: "a", repo: "/code/app/" }, "app · a"],
], (item, words) => assert.equal(board.which(item), words));

// --- the web UI, and a Kraft that isn't running

const check = (over) => JSON.stringify([{ name: "home", ok: true, detail: "" }, { name: "server", ok: true, detail: "http://127.0.0.1:8765", ...over }]);
cases("the web UI's address", [
  ["from kraft admin doctor", check(), "http://127.0.0.1:8765"],
  ["no server", check({ ok: false, detail: "no Kraft server at http://127.0.0.1:8765" }), null],
  ["over https", check({ detail: "https://kraft.example" }), "https://kraft.example"],
  ["a failed check that names one", check({ ok: false }), null],
  ["not an address to open", check({ detail: "file:///etc/passwd" }), null],
  ["an address inside a sentence", check({ detail: "see http://127.0.0.1:8765" }), null],
  ["an address with more after it", check({ detail: "http://127.0.0.1:8765 (old)" }), null],
  ["no answer to read", "Traceback", null],
], (stdout, address) => assert.equal(board.webAddress(stdout), address));

cases("the item's web page", [
  ["the final review", at("final_review"), "/work-items/ab12cd34/review"],
  ["the local review", at("local_review_approval"), "/work-items/ab12cd34"],
  ["any other gate", at("spec_approval"), "/work-items/ab12cd34"],
  ["no gate", detail(), "/work-items/ab12cd34"],
], (d, path) => assert.equal(board.webPath(d), path));

cases("Start Kraft", [
  ["when it isn't running", { title: "Kraft isn't running", detail: "" }, true],
  ["not when it doesn't answer", { title: "Kraft didn't answer", detail: "The panel keeps trying." }, false],
], (error, offered) => assert.equal(board.canStart(error), offered));

const agents = (detail) => JSON.stringify([{ name: "mcp server", ok: true, detail }]);
cases("the Kraft this person's agents use, when it's another machine's", [
  ["set by kraft admin init --server", agents("uses https://kraft.example"), "https://kraft.example"],
  ["this machine's", agents("registered as kraft"), null],
  ["no answer to read", "Traceback", null],
], (stdout, address) => assert.equal(board.elsewhere(stdout), address));

test("Kraft starts in the person's own login shell", () => {
  const shell = program("shell", 'printf "%s\\n" "$@"');
  const ran = execFileSync("sh", board.START, { env: { ...process.env, SHELL: shell }, encoding: "utf8" });
  assert.deepEqual(ran.trim().split("\n"), ["-ilc", "kraft admin start --detach"]);
});

test("looking never decides", () => {
  assert.deepEqual(board.VIEWS, ["read", "diff", "log", "web"]);
});

test("a second click counts only once a double click is over", () => {
  assert.deepEqual([board.deliberate(1000, 1200), board.deliberate(1000, 1600)], [false, true]);
});

cases("why Kraft didn't start", [
  ["Kraft's own words, after the shell's", { code: 1, stdout: "", stderr: "bash: no job control in this shell\nkraft: detached start failed: port 8765 is taken\n" }, "detached start failed: port 8765 is taken"],
  ["after a note about an old pidfile", { code: 1, stdout: "", stderr: "kraft: removed a stale pidfile: pid 12 is gone\nkraft: refusing to start - port taken\n" }, "refusing to start - port taken"],
  ["a refusal without Kraft's name", { code: 1, stdout: "", stderr: "refusing to bind 0.0.0.0: no password is set.\n" }, "refusing to bind 0.0.0.0: no password is set."],
  ["a failure with no reason", { code: 1, stdout: "", stderr: "kraft: detached start failed:\nkraft: http://127.0.0.1:8765\n[Errno 48] address already in use\nkraft: the whole log is /x/server.log\n" }, "Kraft didn't start. Run `kraft` in a terminal to see why."],
  ["only the shell spoke", { code: 127, stdout: "", stderr: "zsh: command not found: kraft\n" }, "Kraft didn't start. Run `kraft` in a terminal to see why."],
], (result, text) => assert.equal(board.notStarted(result), text));

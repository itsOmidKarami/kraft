// What the panel shows and does, as plain functions: no Herdr calls, so
// `node --test` covers them. A "row" is an item from `kraft view list`; a
// "detail" is the same item from `kraft view show`.

/** What Kraft's display statuses mean in Herdr's colours. Blocked: a person is needed. */
export const STATES = {
  needs_you: "blocked",
  failed: "blocked",
  running: "working",
  escalated: "working",
  taken_over: "working",
  paused: "idle",
  waiting: "idle",
  queued: "idle",
  blocked: "idle",
  done: "idle",
  cancelled: "idle",
  archived: "idle",
};

const FINISHED = ["done", "cancelled", "archived"];
const GROUPS = [["needs_you", "failed"], ["taken_over", "paused"], ["running", "escalated"]];
const WORDS = { blocked: "after another item", escalated: "helper agent" };

/** `kraft` calls that only read are given up after this long. */
export const READ_TIMEOUT = 15_000;

const group = (item) => {
  const at = GROUPS.findIndex((statuses) => statuses.includes(item.display_status));
  return at < 0 ? GROUPS.length : at;
};
const firstLine = (text) => (text ?? "").trim().split("\n")[0].trim();

export const needsPerson = (item) => GROUPS[0].includes(item.display_status);

/** The live items in drawing order. A slice that needs a person gets a row under its
 *  parent. Kraft marks the parent too, also while a helper agent works on the slice,
 *  so such a parent isn't counted. */
export function rows(items) {
  return items
    .filter((item) => !FINISHED.includes(item.display_status))
    .sort((a, b) => group(a) - group(b))
    .flatMap((item) => {
      const slices = (item.children ?? []).filter(needsPerson);
      return [
        { ...item, parentId: null, countable: !slices.length && !item.slices?.needs_you },
        ...slices.map((slice) => ({ ...slice, repo: item.repo, parentId: item.id, countable: true })),
      ];
    });
}

/** The new rows, with the open one where it was `before`: a list that sorts itself
 *  would pull it, and Kraft's reply, from under the pointer. */
export function hold(next, before, open) {
  const top = (row) => row.parentId ?? row.id;
  const held = before.find((row) => row.id === open);
  const inBlock = (row) => held !== undefined && top(row) === top(held);
  const block = next.filter(inBlock);
  if (!block.length) return next;
  const rest = next.filter((row) => !inBlock(row));
  let at = before.findIndex(inBlock);
  while (rest[at]?.parentId) at += 1; // not between a parent and its slices
  return [...rest.slice(0, at), ...block, ...rest.slice(at)];
}

/** The gate a row waits at. A slice's list row doesn't carry one; its detail does. */
const gateOf = (row, detail) => ("pending_gate" in row ? row.pending_gate : detail?.pending_gate) ?? null;

/** The detail, unless it is of an earlier gate than the row's. */
const current = (row, detail) => (detail && gateOf(row, detail) === detail.pending_gate ? detail : null);

/** Kraft's own reviewer, or an agent given the gate, is still deciding it. */
export function underReview(detail) {
  if (!detail.pending_gate) return false;
  return Boolean(detail.with_agent) || detail.worker_sessions.some((session) =>
    session.node_id === detail.pending_gate
    && ["pending", "running"].includes(session.status)
    && session.hook_point !== "escalation");
}

const reviewed = (row, detail) => {
  const now = current(row, detail);
  return needsPerson(row) && now !== null && underReview(now);
};

/** HH:MM, here. Takes what `Date` takes. */
export const clock = (iso) => {
  const at = new Date(iso);
  return [at.getHours(), at.getMinutes()].map((n) => String(n).padStart(2, "0")).join(":");
};

const words = (id) => id.replace(/[_-]+/g, " ");

/** A gate by what it decides, as the web UI and the console name it. */
export const gateName = (id) => `approve ${words(id.replace(/[_-]approval$/, ""))}`;

/** With a capital, to stand on a button. */
export const sentence = (text) => text.replace(/^./, (first) => first.toUpperCase());

/** Which item it is: the list mixes every repo's. */
export const which = ({ repo, id }) => `${repo.split("/").filter(Boolean).at(-1)} · ${id}`;

/** The words at a row's right end. */
export function label(row, detail) {
  const status = row.display_status;
  if (status === "running" && row.current_node_id) return words(row.current_node_id);
  if (status === "taken_over" && row.takeover?.since) return `taken over since ${clock(row.takeover.since)}`;
  if (status === "needs_you") {
    if (reviewed(row, detail)) return "being reviewed";
    const gate = gateOf(row, detail);
    if (gate) return gateName(gate);
    if (detail && !detail.stop && !detail.slices?.needs_you) return "asking permission";
  }
  return WORDS[status] ?? words(status ?? "unknown");
}

export const state = (row, detail) =>
  reviewed(row, detail) ? "working" : STATES[row.display_status] ?? "unknown";

const waiting = (list, details) =>
  list.filter((row) => row.countable && needsPerson(row) && !reviewed(row, details[row.id]));

export const needCount = (list, details) => waiting(list, details).length;

/** Why the open row stopped, unless it waits at a gate: its label says that. A question is given whole: it is what the person answers. */
export function why(detail) {
  if (detail.pending_gate) return "";
  if (detail.stop?.kind === "question") return (detail.stop_reason ?? "").replace(/^needs_context:\s*/, "").trim();
  return firstLine(detail.stop_reason);
}

const nodesOf = (detail) =>
  (detail.chain_definition?.nodes ?? []).flatMap((node) => [node, ...(node.nodes ?? [])]);

/** The kind of document the pending gate decides: `spec`, `plan`, `work_brief`, … */
export const gateDocument = (detail) =>
  (detail.pending_gate && nodesOf(detail).find((node) => node.id === detail.pending_gate)?.artifact) || null;

/** Approving here must never be the last say before a merge, so a later gate has
 *  to show the final review's document. Kraft doesn't say which gate is final. */
function mayApprove(detail) {
  const nodes = nodesOf(detail);
  const at = nodes.findIndex((node) => node.id === detail.pending_gate);
  return detail.actions.includes("approve")
    && ["spec", "plan", "work_brief"].includes(gateDocument(detail))
    && Boolean(detail.gate_artifact)
    && !detail.review_head
    && nodes.slice(at + 1).some((node) => node.artifact === "review_brief");
}

export const approveElsewhere = (detail) => detail.actions.includes("approve") && !mayApprove(detail);

/** Kraft refuses a gate whose work is a document. An item can also be stopped at a gate
 *  that no longer waits: rejected too often, or handed back. Away from a gate, an agent
 *  must have run in one of the node's steps, repairs included. The judge, a helper, a
 *  gate's reviewer and a gate's reply are in no step. */
function mayTakeOver(detail) {
  if (!["paused", "needs_human"].includes(detail.status)) return false;
  const node = nodesOf(detail).find(({ id }) => id === (detail.pending_gate ?? detail.current_node_id));
  if (detail.pending_gate || (node?.kind === "gate" && ["cap", "takeover"].includes(detail.stop?.kind))) {
    return !["spec", "plan", "chain_revision"].includes(node?.artifact);
  }
  return detail.worker_sessions.some(({ harness, node_id, hook_point }) =>
    harness && node_id === detail.current_node_id && hook_point.startsWith(`${node_id}.`)
    && !/(^|\.)(fix_loop\.judge|escalation)(\.|$)|^(auto_review|reply)$/.test(hook_point.slice(node_id.length + 1)));
}

/** The buttons that only show something. The rest act on the item. */
export const VIEWS = ["read", "diff", "log", "web"];

/** The open row's buttons, in order. Kraft's `actions` decide what may be asked. */
export function buttons(detail) {
  const can = (verb) => detail.actions.includes(verb);
  const document = gateDocument(detail);
  const always = [...(detail.worker_sessions.length ? ["log"] : []), "web"];
  if (detail.display_status === "taken_over") return ["session", ...always];
  const question = detail.stop?.kind === "question";
  const shown = {
    read: Boolean(detail.gate_artifact),
    diff: ["work_brief", "review_brief"].includes(document),
    approve: mayApprove(detail),
    reject: can("reject"),
    answer: can("resume") && question,
    resume: can("resume") && !question,
    retry: can("retry") && !detail.pending_gate,
    takeover: mayTakeOver(detail),
  };
  return [...Object.keys(shown).filter((verb) => shown[verb]), ...always];
}

/** The `kraft` arguments of an action. `--note=TEXT`, so text that starts with a dash stays text. */
export function command(verb, detail, text) {
  const { id, pending_gate: gate } = detail;
  return {
    approve: () => ["item", "approve", id, "--gate", gate],
    reject: () => ["item", "reject", id, "--gate", gate, `--note=${text}`],
    answer: () => ["item", "resume", id, `--steer=${text}`],
    resume: () => ["item", "resume", id],
    retry: () => ["item", "retry", id],
  }[verb]();
}

/** The tab a button opens. `reuse`: show that tab instead while it still runs. The rest
 *  open a new one: the old tab still holds the old text, log or finished session. */
export function tab(verb, detail) {
  const { id, title, pending_gate: gate } = detail;
  return {
    read: { name: `${id} ${gate}`, reuse: false, args: ["view", "artifact", id] },
    diff: { name: `${id} diff`, reuse: false, args: ["view", "diff", id] },
    takeover: { name: `${id} ${title}`, reuse: false, args: ["item", "takeover", id] },
    session: { name: `${id} ${title}`, reuse: true, args: null },
    log: { name: `${id} log`, reuse: false, args: ["view", "logs", id, "-f"] },
    console: { name: "Kraft console", reuse: true, args: ["console"] },
  }[verb];
}

/** The web UI's address, out of `kraft admin doctor --json`: null when no server answers. */
export function webAddress(stdout) {
  try {
    const { ok, detail } = JSON.parse(stdout).find((check) => check.name === "server");
    return ok && /^https?:\/\/[^\s/]+$/.test(detail) ? detail : null;
  } catch {
    return null;
  }
}

/** The item's page there; the final review has one of its own. */
export const webPath = (detail) =>
  `/work-items/${encodeURIComponent(detail.id)}${gateDocument(detail) === "review_brief" ? "/review" : ""}`;

/** Prints the settings that say which Kraft is this person's, as their own shell has them.
 *  Herdr opened from the Dock has only that shell's PATH. */
export const SETTINGS = ["-c", 'exec "${SHELL:-sh}" -ilc env'];

/** Those settings, as `NAME=value`, out of how `SETTINGS` ended: null when the shell failed. */
export const settings = ({ code, stdout }) => (code ? null
  : stdout.split("\n").filter((line) => /^KRAFT_(HOME|RUN_DIR|CONFIG_DIR|TEMPLATES_DIR|HOST|PORT)=./.test(line)));

/** The program and arguments that run `kraft` with those settings. */
export const kraftArgv = (env, args) => (env.length ? ["env", ...env, "kraft", ...args] : ["kraft", ...args]);

/** Runs `kraft` and leaves a shell, so the tab and what `kraft` said stay. */
export const shellArgv = (env, args) => ["sh", "-c", '"$@"; exec "${SHELL:-sh}" -l', "kraft", ...kraftArgv(env, args)];

/** The open tab of that name whose program still runs: once it ends, a shell is left. */
export const runningTab = (tabs, panes, name) => tabs.find((tab) =>
  tab.named && tab.name === name && panes.some((pane) => pane.tab === tab.id && pane.program?.shell === false));

export const canSend = (text) => text.trim() !== "";

/** Whether the item still stands where it was drawn. */
export const sameGate = (drawn, fresh) =>
  drawn.pending_gate === fresh.pending_gate && drawn.updated_at === fresh.updated_at;

const stopOf = (row, detail) => `${row.display_status} ${gateOf(row, detail) ?? ""}`;

/** The rows to run `view show` for: the open one, and each that needs a person and is
 *  new, moved, still under review or not read yet. A slice's gate is only in its detail.
 *  Of the gates told already, one a `turn`: a reviewer can still take one, and each
 *  read costs a process. */
export function needsDetail(memory, list, details, openId, turn) {
  const settled = [];
  const due = list.filter((row) => {
    if (row.id === openId) return true;
    if (!row.countable || !needsPerson(row)) return false;
    const detail = details[row.id];
    if (!detail || row.parentId !== null || underReview(detail)
      || memory?.stops[row.id] !== stopOf(row, detail)) return true;
    if (detail.pending_gate) settled.push(row);
    return false;
  });
  return [...due, ...(settled.length ? [settled[turn % settled.length]] : [])].map((row) => row.id);
}

/** What to tell the person, and what is now told. `memory` is null on the very first
 *  run, which tells nothing. A stop recorded as null was there on that run but could
 *  not be read yet. Returns the same `memory` object when nothing changed. */
export function announce(memory, startedAt, list, details) {
  if (memory && startedAt < memory.startedAt) return { memory, news: [] };
  const told = memory?.stops ?? {};
  const stops = {};
  const news = [];
  for (const row of list) {
    // A reviewer took a gate that was told already: not news again when it leaves.
    const stop = stopOf(row, details[row.id]);
    if (reviewed(row, details[row.id]) && told[row.id] === stop) stops[row.id] = stop;
  }
  for (const row of waiting(list, details)) {
    const detail = current(row, details[row.id]);
    const known = row.id in told;
    if (!detail) {
      if (known || !memory) stops[row.id] = known ? told[row.id] : null;
      continue;
    }
    stops[row.id] = stopOf(row, detail);
    if (memory && told[row.id] !== null && told[row.id] !== stops[row.id]) {
      news.push({ id: row.id, title: row.title, body: why(detail) || label(row, detail) });
    }
  }
  const ids = Object.keys(stops);
  const same = memory && ids.length === Object.keys(told).length && ids.every((id) => told[id] === stops[id]);
  return {
    memory: same ? memory : { startedAt, stops },
    news: news.length > 3 ? [{ id: null, title: `${news.length} items need you`, body: "Kraft" }] : news,
  };
}

/** Inside Herdr while its window is in front, else a macOS notification:
 *  Herdr's own where it has them (after 0.1.21), `osascript` where it doesn't. */
export const channel = (active, hasSystemNotify) =>
  active ? "herdr" : hasSystemNotify ? "system" : "osascript";

/** Title and body go in as arguments of a fixed script, so quotes in them do nothing. */
export const osascriptArgs = (title, body) => [
  "-e", "on run argv",
  "-e", "display notification (item 2 of argv) with title (item 1 of argv)",
  "-e", "end run",
  "--", title, body,
];

/** The layout block that shows the panel, where it has a width to fold. */
export function dockOf(node) {
  for (const child of node?.children ?? []) {
    if (node.type === "row" && child.content?.mod === "kraft" && child.size?.px) return child;
    const found = dockOf(child);
    if (found) return found;
  }
  return null;
}

/** Goes by the width, so an edge dragged narrow folds the panel too. */
export const narrow = (px) => px < 160;

/** The width that folds an open panel, or opens a folded one as wide as it was. */
export const nextWidth = (dock, remembered) =>
  narrow(dock.size.px) ? (remembered >= 160 ? remembered : 320) : 44;

export const interval = (visible) => (visible ? 10_000 : 30_000);

const said = (text) => firstLine(text).replace(/^kraft: /, "");

/** Kraft's own sentence about an action, done or refused. */
export const reply = (result) =>
  said(result.code ? result.stderr || result.stdout : result.stdout || result.stderr)
  || `kraft ended with code ${result.code}`;

/** Why the board couldn't be read. `exec` rejects alike for a missing program and for
 *  a timeout; only the time tells them apart. 127 is how `env` says it is missing. */
export function problem({ result, error }, elapsed) {
  if (error && elapsed >= READ_TIMEOUT) return { title: "Kraft didn't answer", detail: "The panel keeps trying." };
  if (error || result.code === 127) {
    return { title: "Can't find the `kraft` command", detail: "Put it on your login shell's PATH." };
  }
  if (!result.code) return { title: "Unexpected answer from kraft", detail: "Update Kraft, then try again." };
  const line = reply(result);
  return line.startsWith("no Kraft server at") ? { title: "Kraft isn't running", detail: line } : { title: line, detail: "" };
}

export const canStart = ({ title }) => title === "Kraft isn't running";

/** The other machine's Kraft that this person's agents are set to use, from `kraft admin
 *  doctor --json`. The panel reads only this machine's, which must not run beside it. */
export function elsewhere(stdout) {
  try {
    const { detail } = JSON.parse(stdout).find((check) => check.name === "mcp server");
    return detail.match(/^uses (https?:\/\/\S+)$/)?.[1] ?? null;
  } catch {
    return null;
  }
}

/** `kraft admin start` in the person's own shell, as if typed there: the server finds the
 *  agents through the PATH it starts with, and Herdr's can be shorter. */
export const START = ["-c", 'exec "${SHELL:-sh}" -ilc "kraft admin start --detach"'];

/** Why it didn't start. The shell, and a note about an old pidfile, may come first. With no
 *  reason to give, Kraft prints the end of its log instead, which holds lines of its own. */
export function notStarted({ stderr }) {
  const [said] = stderr.split(/^kraft: detached start failed:$/m);
  return said.match(/^kraft: ((?!removed a stale pidfile).+)$/m)?.[1]
    ?? said.match(/^refusing to bind .+$/m)?.[0]
    ?? "Kraft didn't start. Run `kraft` in a terminal to see why.";
}

/** Whether a second click is a choice of its own: the list can move between the two clicks
 *  of a double click, and put the button that approves under the pointer. */
export const deliberate = (first, second) => second - first > 500;

import type { ChainNode } from "../../types";
import type { Sel } from "../graph/usePaneSelection";
import { AUTO_REVIEW, ESCALATION, FIX_LOOP, inHandler, ON_FAILURE } from "./nodeGraph";
import { findNode } from "./cursor";
import { stepsOf } from "./paths";

/** Where the item page is: the node view (if any), the selection, its tab and
 *  attempt (spec §6.2), and the document open over it. The URL carries all of them, so Back and shared links land
 *  on them. */
export interface Place {
  node?: string;
  sel: Sel;
  tab?: string;
  attempt?: number;
  /** The fix-loop round a node view shows, 1-based; absent on the newest. The phone's screens carry it from one to the next. */
  round?: number;
  /** The pass of the node a node view shows, 1-based (`WorkerSession.pass`); absent on the newest. Carried as the round is. */
  pass?: number;
  /** The moment the time bar is on (`?at=`): a frame's event number (`seq`). Only the item page's workspace reads it
   *  (`readAt`): `readPlace` never does, so the phone, which has no time bar, neither reads nor writes it. */
  at?: number;
  /** The scope of an open changed-test-scope task, picked: its chip's key (`scopeKey`). Only with that task selected. */
  scope?: string;
  /** The sub-agent an open task's log is filtered to: its id, or "main". Only with that task selected. */
  agent?: string;
  /** The document id open over the page (`?doc=`), so ⌘K and a pasted link land on it. */
  doc?: string;
  /** The search that opened `doc` (`?q=`), highlighted in it. */
  q?: string;
  /** The chat column is open (`?chat=1`). A link to the escalation's thread (`?tab=thread`) opens it too. */
  chat?: boolean;
}

/** A selection's canonical path: `node`, `node.step` or `node.step.task`. */
export function selPath(sel: Sel): string | null {
  if (sel.kind === "chain") return null;
  if (sel.kind === "node") return sel.node;
  if (sel.kind === "step" || (sel.kind === "task" && sel.step === AUTO_REVIEW)) return `${sel.node}.${sel.step}`;
  return `${sel.node}.${sel.step}.${sel.task}`;
}

/** The selection a path names, or null when the chain has no such node, step or task. */
export function pathSel(path: string, nodes: ChainNode[]): Sel | null {
  // A node inside a group is named by its path (`slices.implementation`): its steps and tasks follow that.
  const segs = path.split(".");
  const inner = segs.length > 1 && findNode(nodes, `${segs[0]}.${segs[1]}`) ? 2 : 1;
  const n = segs.slice(0, inner).join(".");
  const [step, task, ...rest] = segs.slice(inner);
  const node = findNode(nodes, n);
  // A fix loop's repair and judge: `<node>.fix_loop.<task>`, the task `<step>.<task>` in a loop of steps.
  if (node?.fix_loop && step === FIX_LOOP && task) return { kind: "task", node: n, step, task: [task, ...rest].join(".") };
  // An on_failure handler's task: `<node>.on_failure.<step>.<task>`, one of the hook points the node lists.
  if (step === ON_FAILURE && node?.on_failure?.includes(path)) return { kind: "task", node: n, step, task: [task, ...rest].join(".") };
  // A step's or a task's own on_failure handler's task: `<node>.<step>[.<task>].on_failure.<step>.<task>`.
  const at = [task, ...rest].indexOf(ON_FAILURE);
  if (node && (at === 0 || at === 1) && rest.length === at + 2) {
    const s = stepsOf(node).steps.find((x) => x.id === step);
    if (s && (at === 0 || s.tasks.some((t) => t.split(".").at(-1) === task))) return { kind: "task", node: n, step, task: [task, ...rest].join(".") };
  }
  if (!node || rest.length) return null;
  if (!step) return { kind: "node", node: n };
  // A gate's reviewer is `<gate>.auto_review`: the chain lists no step there, the frozen chain has its task.
  if (step === AUTO_REVIEW && !task && node.kind === "gate") return { kind: "task", node: n, step, task: step };
  // The escalation task is no step of the chain: it hangs off the node (NodeGraph's side branch).
  if (step === ESCALATION && task === ESCALATION) return { kind: "task", node: n, step, task };
  const s = stepsOf(node).steps.find((x) => x.id === step);
  if (!s) return null;
  if (!task) return { kind: "step", node: n, step };
  return s.tasks.some((t) => t.split(".").at(-1) === task) ? { kind: "task", node: n, step, task } : null;
}

/** Where a stop's "Open <node>" goes: the node, or the task inside it the item stopped on when that is one of its
 *  on_failure handlers' (the node's, a step's or a task's), which the chain does not show. */
export function stopPlace(stop: { node?: string | null; task?: string | null } | null | undefined, node: string, nodes: ChainNode[]): Place {
  const task = stop?.node === node && stop.task?.startsWith(`${node}.`) && inHandler(stop.task) ? pathSel(stop.task, nodes) : null;
  return task ? { node, sel: task } : { sel: { kind: "node", node } };
}

/** Read a URL. An unknown node view falls back to the chain; an unknown `sel`
 *  to the floor (the node in a node view, else the chain). */
export function readPlace(nodeParam: string | undefined, search: URLSearchParams, nodes: ChainNode[]): Place {
  const node = findNode(nodes, nodeParam) ? nodeParam : undefined;
  const floor: Sel = node ? { kind: "node", node } : { kind: "chain" };
  const raw = search.get("sel");
  const sel = (raw && pathSel(raw, nodes)) || floor;
  const count = (k: string) => { const n = Number(search.get(k)); return Number.isInteger(n) && n > 0 ? n : undefined; };
  return { node, sel, tab: search.get("tab") ?? undefined, attempt: count("attempt"), round: node ? count("round") : undefined, pass: node ? count("pass") : undefined, scope: (sel.kind === "task" && search.get("scope")) || undefined, agent: (sel.kind === "task" && search.get("agent")) || undefined, doc: search.get("doc") || undefined, q: (search.get("doc") && search.get("q")) || undefined, chat: search.get("chat") === "1" || search.get("tab") === "thread" || undefined };
}

/** The moment `?at=` names, or undefined when it names none (absent, not a positive whole number). */
export function readAt(search: URLSearchParams): number | undefined {
  const n = Number(search.get("at"));
  return search.get("at") !== null && Number.isInteger(n) && n > 0 ? n : undefined;
}

/** The URL for a place. */
export function placeUrl(id: string, p: Place): string {
  const q = new URLSearchParams();
  const path = selPath(p.sel);
  if (path && path !== p.node) q.set("sel", path);
  if (p.tab) q.set("tab", p.tab);
  if (p.attempt) q.set("attempt", String(p.attempt));
  if (p.round && p.node) q.set("round", String(p.round));
  if (p.pass && p.node) q.set("pass", String(p.pass));
  if (p.at) q.set("at", String(p.at));
  if (p.scope && p.sel.kind === "task") q.set("scope", p.scope);
  if (p.agent && p.sel.kind === "task") q.set("agent", p.agent);
  if (p.doc) q.set("doc", p.doc);
  if (p.doc && p.q) q.set("q", p.q);
  if (p.chat && p.tab !== "thread") q.set("chat", "1");
  const qs = q.toString();
  return `/work-items/${encodeURIComponent(id)}${p.node ? `/nodes/${encodeURIComponent(p.node)}` : ""}${qs ? `?${qs}` : ""}`;
}

/** The same address with the chat column open, for a control outside the workspace (a stop's "Talk to the agent"). */
export function withChat(search: URLSearchParams): URLSearchParams {
  const q = new URLSearchParams(search);
  q.set("chat", "1");
  return q;
}

/** Entering or leaving a node view pushes (Back works); anything else replaces. */
export const pushes = (from: Place, to: Place) => from.node !== to.node;

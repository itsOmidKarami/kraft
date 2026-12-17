import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { create } from "zustand";
import * as api from "../../api";
import type { Policy, Subagent, WorkItemDocument } from "../../types";
import { ITEM_FIT } from "../graph/camera";
import { Inspector } from "../graph/Inspector";
import { StageGraph } from "../graph/StageGraph";
import { ChainStrip } from "../graph/ChainStrip";
import { GateView } from "../graph/GateView";
import { NodeGraph, type NodeSel } from "../graph/NodeGraph";
import { paneReducer, type PaneAction, type PaneState, type Sel } from "../graph/usePaneSelection";
import { useResizable, useWidth } from "../graph/useResizable";
import { AddNodeMenu } from "./draft/AddNodeMenu";
import { DraftScope, useDraft } from "./draft/context";
import { useApplied } from "./draft/useApplied";
import { markNodes, markSteps } from "./draft/draftGraph";
import { useOneOffMarks } from "./oneOffMarks";
import { findNode } from "./cursor";
import { chainGraph, drawnOf } from "./graph";
import { childOf, groupSteps } from "./groupView";
import { DocViewer, docBy } from "./DocViewer";
import { gateView, reviewerSel } from "./gateView";
import { asOfPass, nodeGraph, passList, passShown, roundShown } from "./nodeGraph";
import { isScopeTask, scopesView } from "./scopeView";
import { paneContent } from "./panes/paneContent";
import { pushes, placeUrl, readAt, readPlace, selPath, type Place } from "./url";
import { useDocuments } from "./useDocuments";
import { useEvents } from "./useEvents";
import { runVersion, type ItemDetail } from "./useItem";
import { useSubagentLists } from "./useSubagents";
import { chainName } from "./chainName";
import { ENDED, materialized, producerOf } from "./chainValues";
import { isTextField } from "../keys";
import { MessageSquare } from "../icons";
import { Chat } from "../chat/Chat";
import { itemChatProps } from "../chat/forItem";
import { CHAT_RESERVE, columns } from "../chat/model";
import { PANE } from "../graph/useResizable";
import { momentOf, snapEnd } from "./barLayout";
import { echoOf, followNode, runStart, topOf } from "./follow";
import { LookingContext } from "./looking";
import { useMoment } from "./moment";
import { TimeBar } from "./TimeBar";
import { asOf, frameAt, type Moment } from "./timeline";
import { useTimeline } from "./useTimeline";

const PAGE = "item";
const NO_AGENTS: Record<string, Subagent[]> = {};

/** Whether the pane is open, kept across items for the session (spec §6.2:
 *  a collapse survives moving between items); the page remounts per item. */
export const usePaneMemory = create<{ pane: { open: boolean; userCollapsed: boolean }; setPane: (p: { open: boolean; userCollapsed: boolean }) => void }>((set) => ({
  pane: { open: true, userCollapsed: false },
  setPane: (pane) => set({ pane }),
}));

/** A request to open Config's budget editor: Raise cap, from the banner or the
 *  header (R11a-05), from outside the workspace, the review page's before it
 *  goes to the item page. For one item, taken once, and only within a few
 *  seconds: one the item page never took (a navigation that went elsewhere)
 *  does not open the editor on a later visit (#504 review). */
const useBudgetEditor = create<{ id: string | null; at: number }>(() => ({ id: null, at: 0 }));
const BUDGET_ASK_MS = 5_000;
export const openBudgetEditor = (id: string, at = Date.now()) => useBudgetEditor.setState({ id, at });

/** A request, from an opener outside the workspace (a stop's Talk to the agent), to show the chat: counted, so a click
 *  while the URL already has `?chat=1` still gives the chat its room. */
const useChatAsk = create<{ n: number }>(() => ({ n: 0 }));
export const askChat = () => useChatAsk.setState((s) => ({ n: s.n + 1 }));

/** Opens the pane for what someone asked to see (Open gate, a problem, a new
 *  node): an earlier collapse does not keep it shut. */
export const openPane = () => usePaneMemory.getState().setPane({ open: true, userCollapsed: false });

/** The canvas and its side pane. The URL holds where the person is (node
 *  view, selection, tab, attempt: spec §6.2); this keeps only whether the pane
 *  is open, which survives moving between items within a session. */
export function Workspace({ item: raw, version, reload }: { item: ItemDetail; version: string; reload: () => void }) {
  const draftCtx = useDraft();
  const loaded = useTimeline(raw.id, version);
  const [moment, setMoment] = useState<Moment | null>(null);
  // A pointer is down on the bar: its canvas redraws on every pixel, and what loads or navigates waits for it to settle.
  const [dragging, setDragging] = useState(false);
  // The moment held right now. A ref, because `settle` runs from a pointer-up in the render that did not see the drag's
  // own `move`: the closure's `moment` is the one from before it.
  const momentRef = useRef<Moment | null>(null);
  // The `at` values this page wrote that the address has not shown yet, oldest first (navigation runs in a transition).
  const wrote = useRef<(number | undefined)[]>([]);
  // The bar keeps its layout while someone looks at the past, so blocks do not shift under the pointer: the timeline
  // it had when they first moved it, and when that was. The newest one only counts what came since.
  const [held, setHeld] = useState<{ timeline: Extract<typeof loaded, { state: "ready" }>; end: number } | null>(null);
  const bar = held?.timeline ?? (loaded.state === "ready" ? loaded : null);
  const pastFrame = moment && bar ? frameAt(bar.frames, moment.seq) : undefined;
  const past = useMemo(() => (pastFrame ? asOf(raw, pastFrame) : null), [raw, pastFrame]);
  const looking = !!past;
  // A past moment is looked at, never drafted: the draft's chain and seams are the present's.
  const draft = looking ? null : draftCtx;
  const item = past ?? draft?.shown ?? raw;
  const navigate = useNavigate();
  const { node: nodeParam } = useParams();
  const [search] = useSearchParams();
  const nodes = item.chain_definition.nodes ?? [];
  // The moment is the item page's alone (`?at=`): `readPlace` never reads it, so the phone, which has no bar, never sees it.
  const atParam = readAt(search);
  const place: Place = { ...readPlace(nodeParam, search, nodes), at: atParam };
  const applied = useApplied(item.id, version, place.tab === "config");
  // The sub-agents of the node view's sessions and the selection's: running ones polled, finished ones read once.
  const subagents = useSubagentLists(raw, [place.node, place.sel.kind === "chain" ? undefined : place.sel.node]);
  // The sub-agents are today's (the running ones read from the live item, the finished ones once): none at a past moment, so
  // `?agent=` finds none and the task's own pane stands.
  const subagentsShown = looking ? NO_AGENTS : subagents;
  const { pane: pane_, setPane } = usePaneMemory();
  const [frame, canvasW] = useWidth();
  const size = useResizable(PAGE, canvasW);
  // The chat column, resizable on its own; the graph keeps GRAPH_MIN beside it and the pane's rail.
  const chatSize = useResizable("chat", canvasW, PANE.DEFAULT, CHAT_RESERVE, "Resize the chat");
  const allEvents = useEvents(raw.id, version);
  const events = useMemo(() => (moment ? allEvents.filter((e) => e.seq <= moment.seq) : allEvents), [allEvents, moment]);
  const docs = useDocuments(item.id, runVersion(raw));
  const [artifact, setArtifact] = useState(false);
  const [produced, setProduced] = useState<{ kind: string; path: string } | null>(null);
  // A gate round's whole note, in the drawer; the button that opened it takes focus back on close.
  const [roundNote, setRoundNote] = useState<{ title: string; by: string; content: string } | null>(null);
  const noteButton = useRef<HTMLElement | null>(null);
  const [policy, setPolicy] = useState<Policy | null>(null);
  useEffect(() => void api.getPolicy().then(setPolicy, () => setPolicy(null)), []);
  const [editBudget, setEditBudget] = useState(false);
  const asked = useBudgetEditor((s) => s.id === raw.id && Date.now() - s.at < BUDGET_ASK_MS);
  useEffect(() => {
    if (!asked) return;
    useBudgetEditor.setState({ id: null, at: 0 });
    setEditBudget(true);
  }, [asked]);
  // The selection (its path) whose open frame the person closed: it opens again once they pick anything.
  const [shut, setShutState] = useState<string | null>(null);
  // Esc can come twice before the router renders the first one's move (it navigates in a transition): `back` reads
  // where the last one left the page, not the closure of the render it was bound in.
  const url = placeUrl(item.id, place);
  const live = useRef({ url, place, shut: null as string | null });
  if (live.current.url !== url) live.current = { ...live.current, url, place };
  const setShut = (to: string | null) => {
    live.current.shut = to;
    setShutState(to);
  };
  const [adding, setAdding] = useState<{ at: number; seam: HTMLElement } | null>(null);
  const [now, setNow] = useState(() => Date.now());
  // Every second while an agent or a check runs, so "running 12s" counts; every
  // 30 s otherwise. It read "running 0s" for up to 30 s (R10a-06).
  const ticking = raw.worker_sessions.some((s) => s.status === "running" || s.status === "pending");
  useEffect(() => {
    setNow(Date.now());
    const t = setInterval(() => setNow(Date.now()), ticking ? 1_000 : 30_000);
    return () => clearInterval(t);
  }, [ticking]);
  // At a past moment every clock on the page reads that moment, not today.
  const clock = past && moment ? moment.ms : now;
  // The bar's right edge when nothing is held: an ended item ends at its last event, a running one at now (snapped).
  const endOf = (frames: { atMs: number }[], at: number) => (ENDED.has(raw.display_status ?? "") ? (frames.at(-1)?.atMs ?? at) : snapEnd(at));
  // What a click opened at one moment is not shown at another (the viewers hide while looking): drop it, so it does not
  // pop up when the person comes back to now.
  const closeViewers = () => { setArtifact(false); setProduced(null); setRoundNote(null); };
  // Hold the timeline loaded now on the first look, and look at `m`.
  const look = (m: Moment) => {
    if (!held && loaded.state === "ready") setHeld({ timeline: loaded, end: endOf(loaded.frames, Date.now()) });
    momentRef.current = m;
    setMoment(m);
  };
  const move = (m: Moment) => {
    // The newest frame is the present, and a running item's present is its bar's right end: a press or drag there (the
    // natural "go to now") returns to now, as a key that lands on it does (`stepFrame`), instead of looking at a page that
    // reads as the present. The key and the pointer meet here.
    const newest = bar?.frames.at(-1);
    if (bar && newest && m.seq === newest.seq && m.ms >= (held?.end ?? endOf(bar.frames, now))) return backToNow();
    setDragging(true);
    look(m);
  };
  const toNow = () => { setMoment(null); setHeld(null); setDragging(false); momentRef.current = null; };
  const backToNow = () => {
    // At the present there is nowhere to go back to: End, → on the newest frame and a press at the right end all land here,
    // and in a node view the person opened by hand that must not move them. The ref, not `looking`: a key repeat reads the
    // render before the last one.
    if (momentRef.current == null && live.current.place.at == null) return;
    closeViewers();
    toNow();
    const p = live.current.place;
    if (!p.node) return void (p.at != null && write({ ...p, at: undefined })); // the chain view just drops `at`
    // A node view lands on the node active now: read from the live item and the fresh timeline, never `bar`, which is the
    // held (older) timeline while someone looks. A node today's chain has lost lands on the chain.
    const here = (id: string | null | undefined) => (id && findNode(raw.chain_definition.nodes ?? [], topOf(id)) ? topOf(id) : undefined);
    const newest = loaded.state === "ready" ? loaded.frames.at(-1) : undefined;
    const node = here(raw.pending_gate ?? raw.current_node_id) ?? here(newest && loaded.state === "ready" ? followNode(loaded.timeline, newest, p.node) : undefined) ?? here(p.node);
    // A slice group's body node is its group's: staying inside it is staying.
    const same = node != null && node === topOf(p.node);
    followed.current = !same;
    if (node && !same) setSaid(`Showing ${node}`);
    write({ ...p, node: same ? p.node : node, sel: same ? p.sel : node ? { kind: "node", node } : { kind: "chain" }, tab: same ? p.tab : undefined, pass: undefined, round: undefined, attempt: undefined, at: undefined });
  };
  // The moment in the address, once the timeline is ready and whenever `?at=` changes (Back, Forward, a pasted link).
  useLayoutEffect(() => {
    // An open link's moment waits for the timeline: until then `readPlace` has read today's chain, and a node the chain has
    // lost since would be dropped from a link that names it. (`awaiting`, below, draws nothing meanwhile.)
    if (loaded.state !== "ready") return;
    const { echo, rest } = echoOf(wrote.current, atParam);
    // What nobody on this page wrote (Back, a pasted link) also ends what was in flight: it must not outlive its address.
    wrote.current = echo ? rest : [];
    if (echo) return; // the address shows what this page wrote a beat late: the moment already is it
    const newest = loaded.frames.at(-1);
    if (atParam == null) { if (momentRef.current && !dragging) toNow(); return; }
    const f = frameAt(loaded.frames, atParam);
    // `at` is the present (the newest frame): the page reads as now, so the address does too.
    if (!f || f.seq === newest?.seq) return void write({ ...live.current.place, at: undefined });
    if (momentRef.current?.seq !== f.seq) look(momentOf(f));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [atParam, loaded.state]);
  // The page outside the workspace reads the past item from the store.
  useEffect(() => {
    if (past && moment) useMoment.getState().set(raw.id, past, moment.ms);
    else useMoment.getState().clear();
  }, [past, moment, raw.id]);
  useEffect(() => () => useMoment.getState().clear(), []);

  const state: PaneState = { level: place.node ? "node" : "chain", node: place.node, sel: place.sel, open: pane_.open, userCollapsed: pane_.userCollapsed };
  // Whether it navigated (the address changed). Entering or leaving a node view pushes; anything else replaces, as does `replace`.
  const go = (to: Place, replace?: boolean): boolean => {
    const from = live.current.place;
    const next = placeUrl(item.id, to);
    const changed = next !== placeUrl(item.id, from);
    if (changed) navigate(next, { replace: replace ?? !pushes(from, to) });
    live.current.place = to;
    return changed;
  };
  // Every move the bar makes by itself goes through here: it replaces history, never adds to it, and it notes the `at` it
  // wrote, so the address showing it a beat late is not mistaken for a Back. A note an address never shows (the move kept
  // `at`) ends with the next address the page did not write: the effect above clears what is in flight then.
  const write = (to: Place) => {
    if (go(to, true)) wrote.current.push(to.at);
  };
  // The node the page itself switched to (settle, Back to now): the focus hand-off below must not fire for it.
  const followed = useRef(false);
  const [said, setSaid] = useState("");
  // The moment an attempt was picked by hand at (a pin the person made there); a link's or an earlier moment's is not.
  const [pinnedAt, setPinnedAt] = useState<number | null>(null);
  const settle = (m: Moment) => {
    setDragging(false);
    // No moment held: a drag that ended on the right end already went back to now in `move`, and the pointer-up that follows
    // carries the newest moment. Writing it would navigate a second time (and `?at=` the present, which the effect above takes out).
    if (!momentRef.current || !bar) return;
    const f = frameAt(bar.frames, m.seq);
    const p = live.current.place;
    if (!f || !p.node) return void write({ ...p, at: m.seq }); // the chain view stays the chain view
    const node = followNode(bar.timeline, f, p.node) ?? p.node;
    // A slice group's body node is its group's: the bar moving inside it keeps the body node the person is on.
    const same = topOf(node) === topOf(p.node);
    followed.current = !same;
    if (!same) setSaid(`Showing ${node}`);
    const target = asOf(raw, f);
    const view = findNode(target.chain_definition.nodes ?? [], node);
    const pass = view?.kind === "gate" ? undefined : passShown(target, node);
    const round = view && view.kind !== "gate" ? roundShown(target, view) : undefined;
    // One navigation writes the moment, the node and the pass and round of that node as they stood, so they never disagree
    // (the address carries a round only above the first, and `passShown` has none for a node that ran once). The attempt is
    // dropped: the next moment has its own active attempt, and a pin from the last one must not outlive it.
    write({
      node: same ? p.node : node, sel: same ? p.sel : { kind: "node", node }, tab: same ? p.tab : undefined, attempt: undefined,
      scope: same ? p.scope : undefined, agent: same ? p.agent : undefined, chat: p.chat, doc: p.doc, q: p.q,
      pass, round: round && round > 1 ? round : undefined, at: m.seq,
    });
  };
  const dispatch = (a: PaneAction, extra: Partial<Place> = {}) => {
    const next = paneReducer(state, a);
    setPane({ open: next.open, userCollapsed: next.userCollapsed });
    const moved = JSON.stringify(next.sel) !== JSON.stringify(place.sel) || next.node !== place.node;
    // The pass and the fix-loop round shown are the node view's: they stay while the selection moves inside it, and
    // another node has its own. The chain view has neither: `placeUrl` writes them only with a node.
    const stays = next.node === place.node;
    go({ node: next.level === "node" ? next.node : undefined, sel: next.sel, tab: moved ? undefined : place.tab, attempt: moved ? undefined : place.attempt, round: stays ? place.round : undefined, pass: stays ? place.pass : undefined, chat: place.chat, at: live.current.place.at, ...extra });
  };
  // One Escape for the whole page (WI-1, the prototype's `key()`): what is open over the page takes
  // it first (the review, a picker, the escalation card, the full-screen log, a document: each a
  // dialog or popover that stops it at the document), then the side pane collapses, then a node
  // view goes back to the chain. The pane and the canvases handle it themselves when focus is in
  // them; this is every other place on the page. A text field or an open menu keeps its own.
  const escape = useRef(() => {});
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.isComposing || e.defaultPrevented || isTextField(e.target)) return;
      if (e.target instanceof Element && e.target.closest('[role="menu"], [role="dialog"], .popover')) return;
      escape.current();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // Item settings, Raise cap and the capped Resume land on the chain's Config with the pane open.
  const tabParam = search.get("tab");
  const lastTab = useRef(tabParam);
  useEffect(() => {
    if (tabParam && tabParam !== lastTab.current && !pane_.open) setPane({ open: true, userCollapsed: false });
    lastTab.current = tabParam;
  }, [tabParam, pane_.open]);

  // Entering or leaving a node view swaps the canvas under the focus: hand it to
  // the new canvas's Tab stop, so the keyboard path goes on (R6).
  const areaRef = useRef<HTMLDivElement>(null);
  const lastNode = useRef(place.node);
  useEffect(() => {
    if (lastNode.current === place.node) return;
    lastNode.current = place.node;
    setShut(null);
    // The bar moved the node itself, or the person is on the bar: the canvas must not take the focus (the next arrow key
    // still has to reach the bar).
    const inBar = () => !!document.activeElement?.closest(".timebar");
    // A node the person moved to themselves ends what the page last said it followed: following the same node again must
    // read as a change to a screen reader.
    if (!followed.current) setSaid("");
    const fromBar = followed.current || inBar();
    followed.current = false;
    if (fromBar) return;
    const f = requestAnimationFrame(() => { if (!inBar()) areaRef.current?.querySelector<HTMLElement>('[role="group"] [tabindex="0"]')?.focus(); });
    return () => cancelAnimationFrame(f);
  }, [place.node]);

  const reviewMarks = useOneOffMarks((m) => m.marks);
  const marks = useMemo(() => ({ view: draft?.draft.view ?? null, pending: draft?.draft.pending ?? null, own: new Set(raw.chain_definition.nodes.map((n) => n.id)) }), [draft?.draft.view, draft?.draft.pending, raw]);
  const graph = useMemo(() => {
    const g = chainGraph(item, clock);
    const marked = draft ? { ...g, nodes: markNodes(g.nodes, marks) } : g;
    // While the one-off review is open: the nodes it is about.
    return Object.keys(reviewMarks).length ? { ...marked, nodes: marked.nodes.map((n) => (reviewMarks[n.id] ? { ...n, mark: reviewMarks[n.id] } : n)) } : marked;
  }, [item, clock, draft, marks, reviewMarks]);
  const selectedNode = place.sel.kind === "chain" ? undefined : place.sel.node;
  // The chat is the item's conversation with its escalation agent: shown when the URL opens it.
  // The chat column is the live conversation, composer and all: not at a past moment. The Thread tab shows the turns as they were instead.
  const chatOn = !!place.chat && !looking;
  const cols = columns({ canvas: canvasW, overlay: size.overlay, chat: chatOn ? chatSize.width : null, pane: size.width, paneOpen: pane_.open });
  const { reserve, cover } = cols;
  // Opening the chat where it and the node pane don't both fit gives it the room: the pane folds to its rail. An
  // opening is the URL's on load, a change to `?chat=1`, or any opener clicked while the chat is already open; the
  // pane picked open after that overlays the chat. The decision waits for the canvas's measured width.
  const chatAsks = useChatAsk((s) => s.n);
  const [opened, setOpened] = useState(0);
  const seen = useRef({ chatOn: false, chatAsks, opened });
  const fold = useRef(false);
  useEffect(() => {
    const was = seen.current;
    seen.current = { chatOn, chatAsks, opened };
    if (!chatOn) return void (fold.current = false);
    if (!was.chatOn || was.chatAsks !== chatAsks || was.opened !== opened) fold.current = true;
    if (!fold.current || canvasW <= 0) return;
    fold.current = false;
    if (pane_.open && columns({ canvas: canvasW, overlay: size.overlay, chat: chatSize.width, pane: size.width, paneOpen: true }).paneOverChat) setPane({ open: false, userCollapsed: false });
    // Once per opening; the widths are read as they stand then.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chatOn, chatAsks, opened, canvasW]);
  const openChat = () => {
    setOpened((n) => n + 1);
    go({ ...live.current.place, chat: true });
  };
  const closeChat = () => { const p = live.current.place; go({ ...p, chat: false, tab: p.tab === "thread" ? undefined : p.tab }); };

  const sel = place.sel;
  // A step or task picked from the chain canvas's pane opens its node's view, as
  // Focus does, so the canvas shows where it sits and not only the pane.
  const pick = (to: Sel) => {
    setShut(null);
    dispatch(state.level === "chain" && (to.kind === "step" || to.kind === "task") ? { type: "focus", node: to.node, sel: to } : { type: "pick", sel: to });
  };
  const tab = place.tab ?? "";
  const viewing = findNode(nodes, place.node);
  // The pass of the node and the fix-loop round the canvas shows are in the URL (`?pass=`, `?round=`; neither: the
  // newest), as on the phone, so a link opens on them. An earlier pass is read off the item as that pass left it.
  // At a past moment the pass, round and attempt are those of the moment's frame, never the URL's ("at wins"): the next
  // settle rewrites them, and picking one by hand moves the bar.
  const pickedPass = looking ? undefined : place.pass;
  const pickedRound = looking ? undefined : place.round;
  const pickedAttempt = looking && pinnedAt !== moment?.seq ? undefined : place.attempt;
  // A pick made by hand at a past moment moves the bar to the start of that run: the page then shows it because the frame
  // says so, never because the URL does. (The newest row of a picker is no pick: the frame's own run is already shown.)
  const pickRun = (node: string, pick: { pass?: number; round?: number; gateRun?: number }) => {
    const to = bar && runStart(bar.frames, bar.timeline, node, { pass: pick.pass, round: pick.round, gateRound: pick.gateRun });
    if (!to) return;
    const m = momentOf(to);
    move(m);
    settle(m);
  };
  const passes = viewing && passList(item, viewing.id, pickedPass);
  const shown = viewing ? asOfPass(item, viewing.id, passes?.selected) : item;
  const round = viewing ? roundShown(shown, viewing, pickedRound) : undefined;
  // A changed-test-scope task opens as a frame of its repositories and scopes while it, or one of its scopes, is the selection.
  const scopeAt = (p: Place) => {
    const task = p.sel.kind === "task" ? p.sel : null;
    const path = selPath(p.sel);
    return viewing && task && task.node === viewing.id && path && isScopeTask(item, path) ? { task, path } : null;
  };
  const herePath = selPath(place.sel);
  const scopeTask = scopeAt(place)?.task ?? null;
  const open = !!scopeTask && shut !== herePath;
  const expand = open && herePath ? { step: scopeTask.step, task: scopeTask.task, view: scopesView(shown, herePath, round ?? 1, clock), scope: place.scope } : undefined;
  // Esc steps back one: from a scope to its task, from the open task to its box, then the page's own (the pane, the node view).
  const back = () => {
    const { place: p, shut: s } = live.current;
    const at = scopeAt(p);
    if (p.agent) go({ ...p, agent: undefined });
    else if (p.scope) go({ ...p, scope: undefined });
    else if (at && s !== at.path) setShut(at.path);
    else dispatch({ type: "escape" });
  };
  escape.current = back;
  // The sessions that carried on after the frame: one that ran, or was paused then and resumed later, is compared with
  // today's, not read off its status in the frame alone.
  const wentOn = useMemo(() => {
    if (!looking) return new Set<string>();
    const today = new Map(raw.worker_sessions.map((s) => [s.id, s.status]));
    // Still open in the frame, or in another state today than it was: it did more after this moment.
    return new Set(item.worker_sessions.filter((s) => today.has(s.id) && (today.get(s.id) !== s.status || s.status === "running" || s.status === "pending")).map((s) => s.id));
  }, [looking, item, raw]);
  const pane = paneContent({
    item: shown, version, events, now: clock, policy, graph: graph.nodes, sel, level: state.level, tab, reload, pick, editBudget, setEditBudget, docs, round, scope: place.scope,
    focus: (node) => dispatch({ type: "focus", node }),
    pass: pickedPass,
    // A History row of a gate opens the gate's view on that round: from the chain overview too, which has no `?pass=` of its own.
    setPass: (n) => (looking && selNode ? void (n !== undefined && pickRun(selNode, { gateRun: n })) : go({ ...place, node: selNode, sel: selNode ? { kind: "node", node: selNode } : place.sel, pass: n })),
    attempt: pickedAttempt,
    setAttempt: (attempt) => { setPinnedAt(moment?.seq ?? null); go({ ...place, attempt }); },
    agent: place.agent,
    setAgent: (agent) => go({ ...place, agent }),
    subagents: subagentsShown,
    openAgent: (agent) => go({ ...place, tab: undefined, agent }),
    // The viewers are today's and are not drawn at a past moment: a document's link there opens nothing now, and must not open
    // it later (the address would keep `?doc=`, and the viewer would pop up on Back to now). The two other openers, the gate's
    // Read and a task's `wrote`, are not drawn at a past moment at all (no footer, no frozen chain).
    onDoc: (d: WorkItemDocument) => { if (!looking) go({ ...place, doc: d.document_id, q: undefined }); },
    onArtifact: () => setArtifact(true),
    onProduced: (kind, path) => setProduced({ kind, path }),
    canEdit: draft?.editable,
    looking,
    settled: !dragging,
    wentOn,
    applied,
    openChat,
  });
  const tabs = pane.tabs;
  const footer = looking ? <p role="status" className="item-muted item-looking">You&apos;re looking at the past, so there are no actions here.</p> : pane.footer;
  const plain = viewing && nodeGraph(shown, viewing, clock, events, pickedRound, subagentsShown);
  const inside = plain && draft ? { ...plain, steps: markSteps(plain.steps, viewing.id, marks) } : plain;
  // The sub-agent picked, when its task's box draws it among its marks: a stale id, or "main", marks none.
  const agentOn = (step: string, task: string) => (place.agent && inside?.steps.find((st) => st.id === step)?.tasks.find((t) => t.id === task)?.agents?.some((x) => x.id === place.agent) ? place.agent : undefined);
  const nodeSel = (x: NodeSel): Sel => (x.task ? { kind: "task", node: viewing!.id, step: x.step, task: x.task } : { kind: "step", node: viewing!.id, step: x.step });
  // A slice group's view: a body node's box is that node; a slice's box and the join's are the group's own pane. Opening
  // a body node goes into it, opening a slice goes to its child item.
  const groupNode = (x: NodeSel) => (x.step === "slices" || x.step === "join" ? viewing!.id : `${viewing!.id}.${x.step}`);
  const openInGroup = (x: NodeSel) => {
    const kid = x.step === "slices" && x.task ? childOf(item, Number(x.task)) : undefined;
    if (kid) navigate(`/work-items/${encodeURIComponent(kid.id)}`);
    else if (x.step === "slices" || x.step === "join") dispatch({ type: "expand", sel: { kind: "node", node: groupNode(x) } });
    else dispatch({ type: "focus", node: groupNode(x) });
  };
  const selNode = sel.kind === "chain" ? undefined : sel.node;
  const inGroup = viewing && selNode?.startsWith(`${viewing.id}.`) ? selNode.slice(viewing.id.length + 1) : undefined;

  // A `?at=` link draws no chain and no node from today's item while its timeline is read (a failed read falls through to
  // the page as it is now): it would show today's chain, and drop a node the moment had and today's chain has lost.
  if (atParam != null && loaded.state === "loading") return <div className="item-canvas" ref={frame}><p role="status" className="item-muted item-loading">Loading…</p></div>;

  return (
    // While the chat is open the canvas keeps room for a conversation: the page scrolls instead (item.css).
    // One provider each, whatever the moment: swapping the root's type on the first move would remount the canvas and
    // the bar (a drag would lose its pointer capture, the bar its focus).
    <LookingContext.Provider value={looking}>
    <DraftScope hidden={looking}>
    <div className={`item-canvas${chatOn ? " is-chatting" : ""}`} ref={frame}>
      {/* Said to a screen reader, not drawn: always rendered, so the live region exists before it changes. */}
      <p role="status" className="item-visually-hidden">{said}</p>
      {viewing && <ChainStrip nodes={graph.nodes} viewing={viewing.id} names onOpen={(node) => dispatch({ type: "focus", node })} onBack={() => dispatch({ type: "back" })} />}
      <div className="item-area" ref={areaRef}>
        {viewing?.kind === "gate" ? (
          <GateView {...gateView(item, viewing, clock, sel, { doc: () => setArtifact(true), reject: (to) => dispatch({ type: "focus", node: to }), read: (note, button) => { noteButton.current = button; setRoundNote(note); }, readReview: (doc, button) => { noteButton.current = button; setRoundNote(doc); } }, pickedPass)} right={reserve}
            past={looking}
            onRound={(n) => { if (!looking) go({ ...place, pass: n }); else if (n !== undefined) pickRun(viewing.id, { gateRun: n }); }}
            onGate={() => pick({ kind: "node", node: viewing.id })}
            onReviewer={() => pick(reviewerSel(item, viewing))}
            onBackground={() => dispatch({ type: "background" })}
          />
        ) : viewing?.kind === "group" ? (
          <NodeGraph
            name={viewing.id}
            steps={groupSteps(shown, drawnOf(graph.nodes, viewing.id))}
            reserve={reserve}
            selected={inGroup ? { step: inGroup, task: inGroup } : undefined}
            onSelect={(x) => pick({ kind: "node", node: groupNode(x) })}
            onOpen={openInGroup}
            onExpand={openInGroup}
            onEscape={back}
            onBackground={() => dispatch({ type: "background" })}
          />
        ) : viewing && inside ? (
          <NodeGraph
            name={viewing.id}
            steps={inside.steps}
            side={inside.side}
            loop={inside.loop}
            rounds={inside.rounds}
            onRound={(r) => { if (!looking) go({ ...place, round: r }); else if (r !== undefined) pickRun(viewing.id, { pass: passes?.selected, round: r }); }}
            passes={passes}
            // Another pass has its own rounds: the round picked does not carry over.
            onPass={(n) => { if (!looking) go({ ...place, pass: n, round: undefined }); else if (n !== undefined) pickRun(viewing.id, { pass: n }); }}
            past={looking}
            onFailure={inside.onFailure}
            reserve={reserve}
            selected={sel.kind === "task" || sel.kind === "step" ? { step: sel.step, task: sel.kind === "task" ? sel.task : undefined, agent: sel.kind === "task" ? agentOn(sel.step, sel.task) : undefined } : undefined}
            expand={expand}
            onScope={(key) => { setShut(null); dispatch({ type: "pick", sel: place.sel }, { scope: key, attempt: undefined }); }}
            onCollapse={() => { setShut(herePath); if (place.scope) go({ ...place, scope: undefined }); }}
            onSelect={(x) => pick(nodeSel(x))}
            onAgent={(x) => { setShut(null); dispatch({ type: "pick", sel: nodeSel(x) }, { agent: x.agent, tab: undefined, attempt: undefined }); }}
            onOpen={(x) => { setShut(null); dispatch({ type: "expand", sel: nodeSel(x) }); }}
            onExpand={(x) => { setShut(null); dispatch({ type: "expand", sel: nodeSel(x) }); }}
            onEscape={back}
            onBackground={() => dispatch({ type: "background" })}
          />
        ) : (
          <StageGraph
            name={chainName(item)}
            nodes={graph.nodes}
            arcs={graph.arcs(selectedNode)}
            seams={draft?.seams}
            onSeam={draft ? (at, seam) => setAdding({ at, seam }) : undefined}
            selected={selectedNode}
            // Opens with the whole chain in the visible canvas, or no smaller than the floor, on the node the run stands on.
            fit={ITEM_FIT}
            focus={item.display_status === "done" ? "last" : "current"}
            // A long chain draws under its overview; nodes read by name.
            overview
            names
            reserve={reserve}
            cover={cover}
            onSelect={(node) => pick({ kind: "node", node })}
            onOpen={(node) => dispatch({ type: "expand", sel: { kind: "node", node } })}
            onFocusNode={(node) => dispatch({ type: "focus", node })}
            onEscape={() => dispatch({ type: "escape" })}
            onBackground={() => dispatch({ type: "background" })}
          />
        )}
        <Inspector
          id="item-pane"
          open={pane_.open}
          size={size}
          crumbs={pane.crumbs}
          icon={pane.icon}
          taskKind={pane.taskKind}
          gate={pane.gate}
          title={pane.title}
          sub={pane.sub}
          tabs={tabs}
          // The pane's first tab when the URL names none (Thread, on an escalation).
          tab={tabs?.some((t) => t.value === tab) ? tab : tabs?.[0]?.value}
          // The Thread tab is the chat's: picking it opens the column too, except at a past moment, which has no column.
          onTab={(t) => { if (t === "thread" && !looking) setOpened((n) => n + 1); go({ ...place, tab: t === tabs?.[0]?.value ? undefined : t, ...(t === "thread" && !looking ? { chat: true } : {}) }); }}
          onCollapse={() => dispatch({ type: "collapse" })}
          onExpand={() => dispatch({ type: "expand" })}
          onFocus={state.level === "chain" && sel.kind === "node" ? () => dispatch({ type: "focus", node: sel.node }) : undefined}
          footer={footer}
          right={cols.paneRight}
        >
          {pane.body}
        </Inspector>
        {chatOn && (
          <div className="chat-column" style={{ width: chatSize.width }} onPointerDown={(e) => e.stopPropagation()} onClick={(e) => e.stopPropagation()}>
            {chatSize.handle && <div className="chat-handle" {...chatSize.handle} />}
            <Chat key={raw.id} chat={raw.chat} {...itemChatProps(raw, reload)} onClose={closeChat} />
          </div>
        )}
        {/* The way back to a conversation the item has had, while its column is shut: turns, or only messages refused. Not at a past moment. */}
        {!looking && !chatOn && !!(raw.chat.turns.length || raw.chat.records.length) && (
          <button type="button" className="chat-open" style={{ right: reserve + cover + 12 }} onClick={openChat}><MessageSquare size={13} aria-hidden /> Agent</button>
        )}
      </div>
      {bar && (
        <TimeBar
          timeline={bar.timeline}
          frames={bar.frames}
          moment={moment}
          // A running item's now is snapped to 30 s: its blocks rescale twice a minute, not every second, so they do not shift.
          end={held?.end ?? endOf(bar.frames, now)}
          newEvents={held && loaded.state === "ready" ? loaded.timeline.events_total + loaded.timeline.children_events_total - (held.timeline.timeline.events_total + held.timeline.timeline.children_events_total) : 0}
          onMove={move}
          onSettle={settle}
          onNow={backToNow}
          focus={place.node}
          note={looking && !!nodeParam && !place.node ? `${nodeParam} did not exist at this moment, so this is the chain.` : undefined}
        />
      )}
      {adding && draft && <AddNodeMenu at={adding.at} seam={adding.seam} onClose={() => setAdding(null)} />}
      {!looking && place.doc && <DocViewer source={{ kind: "document", id: place.doc, by: docBy(docs.find((d) => d.document_id === place.doc), item.chain_definition.nodes) }} query={place.q} onClose={() => go({ ...place, doc: undefined, q: undefined })} />}
      {!looking && produced && <DocViewer source={{ kind: "produced", workItemId: item.id, produces: produced.kind, by: produced.path }} onClose={() => setProduced(null)} />}
      {!looking && roundNote && <DocViewer source={{ kind: "text", ...roundNote }} returnTo={() => noteButton.current} onClose={() => setRoundNote(null)} />}
      {!looking && artifact && <DocViewer source={{ kind: "artifact", workItemId: item.id, by: producerOf(materialized(item), item.pending_gate ?? "") ?? undefined }} onClose={() => setArtifact(false)} />}
    </div>
    </DraftScope>
    </LookingContext.Provider>
  );
}

import { doneText } from "./chainValues";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useEffect, useId, useState, type ReactNode } from "react";
import { create } from "zustand";
import * as api from "../../api";
import { ago, elapsed, logLineText, plural, until, usd } from "../../format";
import { countedAgainst } from "../settings/storageWords";
import type { ChainNode, DiffFile, KraftEvent, WorkerSession } from "../../types";
import { Ban, ChevronDown, ChevronRight, CircleCheck, CircleHelp, Clock, Pause, X } from "../icons";
import { Button } from "../ui/Button";
import { act } from "./actions";
import { CHECKOUT_FREES, IN_USE_BY, mrRefText, nameOf, slicesLine, WAITING_FOR_CHECKOUT } from "../board/rowText";
import { admits, neverStarted, RELEASED, spentLine, strandedOneOff } from "./status";
import { actionPath, taskName } from "./paths";
import { standingNode } from "./cursor";
import { pathSel, placeUrl } from "./url";
import { useLogLines } from "./useLogLines";
import { totals } from "./Top";
import { BROKEN_BASE_TEXT, brokenBase, forgeHint, failedFix, failureFacts, headline, hintText, keptLine } from "./cause";
import type { ItemDetail } from "./useItem";
import { sendOnModEnter } from "../keys";
import { useNow } from "../useNow";
import { TALK, CHECK_REPO_SETTINGS, MR_SYNC_STOPPED, REBASE_NEEDS_YOU, REVIEW_THE_CONFLICTS, WAITING_ON_THE_PROVIDER, WAITING_FOR_SLICES, slicesWaitText, waitTitle, ABANDONED, ABANDONED_TEXT, NO_REASON_GIVEN } from "./sharedWords";
import { LinkButton, linkButtonClass } from "../ui/LinkButton";
import { Select } from "../ui/Select";

type Handlers = {
  reload: () => void;
  /** The header's cancel card, and the chat with the escalation agent (the one-message card on a server with no chat). */
  onCancel: () => void;
  onEscalate: () => void;
  onDuplicate: () => void;
  onOpenNode: (node: string) => void;
};
type Action = { label: string; run: () => unknown; primary?: boolean };
type Card = { tone: "bad" | "warn" | "muted" | "neutral"; glyph: ReactNode; title: string; where?: string; text?: string; facts: [string, ReactNode][]; actions: Action[]; node?: string | null; body?: ReactNode; note?: string };

/** `action` where `ok`, the server admitting its door (`admits`), else nothing. */
const when = (ok: boolean, action: Action): Action[] => (ok ? [action] : []);

const str = (v: unknown) => (typeof v === "string" || typeof v === "number" ? String(v) : null);
const list = (v: unknown) => (Array.isArray(v) ? v.map(String) : []);
const pathOf = (task?: string | null) => (task ? task.split(".").join(" › ") : "");

/** One card under the brief for every stop (Decisions §14): glyph and title,
 *  where, a paragraph, up to four facts, actions with the primary first, and
 *  "Open <node> →". Content from `stop` and `stop.facts` only: a fact the
 *  server does not send is left out, never written here. */
export function StateCard({ item, files = null, ...h }: { item: ItemDetail; files?: DiffFile[] | null } & Handlers) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // A failed card's Retry takes a steer, as the pane's Retry did before the card took that over.
  const [steer, setSteer] = useState("");
  const events = useEndEvents(item);
  const now = useNow();
  const navigate = useNavigate();
  const card = cardFor(item, { ...h, now, steer, setSteer, files, logUrl: logLink(item), onRepos: () => navigate(`/settings/repos/${encodeURIComponent(item.repo)}`), onReview: (nodes) => navigate(`/work-items/${encodeURIComponent(item.id)}/review${nodes ? `?nodes=${encodeURIComponent(nodes)}` : ""}`) }, events, async (p) => {
    setBusy(true);
    setError(null);
    const r = await p;
    setBusy(false);
    if (r.ok) h.reload();
    else setError(r.error);
  });
  if (!card) return null;
  return (
    <FoldingCard id={item.id} tone={card.tone} glyph={card.glyph} title={card.title} where={card.where}>
      {card.text && <p className="item-card-text">{card.text}</p>}
      {card.facts.length > 0 && (
        <dl className="item-facts item-card-facts">
          {card.facts.slice(0, 4).map(([k, v]) => (
            <div key={k}><dt>{k}</dt><dd>{v}</dd></div>
          ))}
        </dl>
      )}
      {card.body}
      {error && <p className="item-error" role="alert">{error}</p>}
      <div className="item-actions">
        {card.actions.map((a) => (
          <Button key={a.label} variant={a.primary ? "primary" : "secondary"} disabled={busy} aria-describedby={a.primary && card.note ? `${item.id}-card-note` : undefined} onClick={() => void a.run()}>{a.label}</Button>
        ))}
        {card.node && <LinkButton className="item-card-open" onClick={() => h.onOpenNode(card.node!)}>Open {nameOf(item.chain_definition.nodes, card.node)} →</LinkButton>}
      </div>
      {card.note && <p id={`${item.id}-card-note`} className="item-muted item-card-note">{card.note}</p>}
    </FoldingCard>
  );
}

/** The cards the person folded or opened, kept for the session as the pane is.
 *  Keyed by the card's head, so a new stop, attempt or wait starts from the default again. */
export const useFolded = create<{ choice: ReadonlyMap<string, boolean>; set: (key: string, folded: boolean) => void }>((set) => ({
  choice: new Map(),
  set: (key, folded) => set(({ choice }) => ({ choice: new Map(choice).set(key, folded) })),
}));

/** A card under the brief whose head folds it to one line. Folded by default in
 *  a node's view, as the brief is hidden there: the canvas is what it is for. */
function FoldingCard({ id, tone, glyph, title, where, children }: { id: string; tone: Card["tone"]; glyph: ReactNode; title: string; where?: string; children: ReactNode }) {
  const key = [id, title, where ?? ""].join("\n");
  const { node: nodeView } = useParams();
  const folded = useFolded((s) => s.choice.get(key)) ?? !!nodeView;
  const setFolded = useFolded((s) => s.set);
  const body = useId();
  const Chevron = folded ? ChevronRight : ChevronDown;
  return (
    <section className={`item-card is-${tone}${folded ? " is-folded" : ""}`} aria-label={title}>
      <h2 className="item-card-head">
        <button type="button" className="item-card-fold" aria-expanded={!folded} aria-controls={body} onClick={() => setFolded(key, !folded)}>
          {glyph} <span className="item-card-title">{title}</span>
          {where && <span className="item-card-where">{where}</span>}
          <Chevron size={14} aria-hidden className="item-card-chevron" />
        </button>
      </h2>
      <div id={body} className="item-card-body" hidden={folded}>{children}</div>
    </section>
  );
}

type Run = (p: Promise<{ ok: true } | { ok: false; error: string }>) => Promise<void>;

/** The card's Retry: named by the path it sends, so a stop inside a fix loop
 *  reads "Retry from verification", not "from judge", a task it cannot name. */
function retryFrom(item: ItemDetail, node: ChainNode | undefined, run: Run, steer = "") {
  const task = item.stop?.task;
  const path = node ? actionPath(node, task) : null;
  const label = task ? `Retry from ${taskName(path ?? task)}` : "Retry";
  const target = task ? taskName(path ?? task) : (item.stop?.node ? nameOf(item.chain_definition.nodes, item.stop.node) : "the node");
  return { label, target, primary: true, run: () => run(act.retry(item.id, { ...(path ? { path } : {}), ...(steer.trim() ? { steer: steer.trim() } : {}) })) };
}

/** What the failed card offers besides Escalate, by `failedFix`: a refused forge credential gets words, not a button
 *  (`forgeHint`; the repo's settings hold no token), a stranded claim just a retry, and any other
 *  infrastructure stop, or one naming no cause, a way to the repo's settings. */
function failedActions(item: ItemDetail, retry: ReturnType<typeof retryFrom>, h: { onRepos: () => void }, run: Run) {
  // A `ci.pipeline` wait's red or broken pipeline: re-running it is the way on, and it retries.
  const rerun = admits(item, "rerun_ci", false);
  const retries = [
    ...when(rerun, { label: "Re-run CI", primary: true, run: () => run(act.rerunCi(item.id)) }),
    ...when(admits(item, "retry", true), { ...retry, primary: !rerun }),
  ];
  return failedFix(item) === "repo" ? [...retries, { label: CHECK_REPO_SETTINGS, run: h.onRepos }] : retries;
}

function cardFor(item: ItemDetail, h: Handlers & { now: number; steer: string; setSteer: (s: string) => void; files: DiffFile[] | null; onRepos: () => void; onReview: (nodes?: string) => void; logUrl: string }, events: KraftEvent[], run: Run): Card | null {
  const stop = item.stop;
  const facts = (stop?.facts ?? {}) as Record<string, unknown>;
  const node = standingNode(item.chain_definition.nodes, stop?.node);
  const spent: [string, ReactNode] | null = item.budget_cap ? ["spent", spentLine(item)] : null;
  const where = stop ? [pathOf(stop.task) || (stop.node && nameOf(item.chain_definition.nodes, stop.node)), stop.attempt ? `attempt ${stop.attempt}` : ""].filter(Boolean).join(" · ") : undefined;
  const status = item.display_status;

  if (status === "failed" && stop) {
    const { rows, structured } = failureFacts(item);
    // "Do I lose anything?": the branch and what is on it stay.
    const kept = keptLine(item, h.files?.length);
    const keptFact: [string, ReactNode][] = kept ? [["work kept", kept]] : [];
    // A stop that names no cause says why it failed in the agent's own words: the end of its log.
    // A one-off stopped before its first node says what to do, and has no log.
    const unexplained = !rows.length && !/ — /.test(stop.reason ?? "") && !strandedOneOff(item);
    const retry = retryFrom(item, node, run, h.steer);
    const retries = admits(item, "retry", true);
    return {
      tone: "bad", glyph: <X size={14} aria-hidden />, title: "Failed", where, text: (structured ? headline(stop.reason) : stop.reason) ?? undefined, node: stop.node,
      body: (
        <>
          {forgeHint(item) ? <p className="item-card-text item-card-fix">{hintText(forgeHint(item)!)}</p> : unexplained ? <FailedTail item={item} to={h.logUrl} /> : null}
          {retries && item.steerable !== false && <textarea aria-label="Steer for the retry" className="item-input" rows={2} placeholder="Steer the next attempt (optional)" value={h.steer} onChange={(e) => h.setSteer(e.target.value)} onKeyDown={sendOnModEnter(() => void retry.run(), !!h.steer.trim())} />}
        </>
      ),
      facts: [...keptFact, ...rows.slice(0, 3 - keptFact.length), ...(spent ? [spent] : [])],
      actions: [...failedActions(item, retry, h, run), ...when(admits(item, "escalate", true), { label: TALK, run: h.onEscalate })],
      // What Retry does, in the card's words: the task it restarts. The branch and the spend are already facts above.
      note: retries ? `Restarts ${retry.target}${item.branch ? " on the kept branch" : ""}` : undefined,
    };
  }
  if (status === "waiting" && stop?.kind === "rate_limit") {
    const harness = str(facts.harness);
    const allowed = list(facts.fallback_allowed);
    const fs: [string, ReactNode][] = [];
    if (stop.resume_at) fs.push(["next retry", until(stop.resume_at, h.now)]);
    if (item.rate_limit) fs.push(["retries", `${item.rate_limit.count} of ${item.rate_limit.cap} used (policy: rate-limit retries)`]);
    if (allowed.length) fs.push(["fallback", `${allowed.join(", ")} ${allowed.length === 1 ? "is" : "are"} allowed by the harness list`]);
    return {
      tone: "neutral", glyph: <Clock size={14} aria-hidden />, title: WAITING_ON_THE_PROVIDER, where, node: stop.node,
      text: `${harness ?? "The agent"} hit its rate limit. Kraft retries by itself, so nothing needs doing.`,
      facts: fs,
      // No Retry now and no "use another harness" here: /retry claims only a
      // stopped item and answers a waiting one 409 (R10b-01). Pause is the header's.
      actions: [],
    };
  }
  // `item.status`, not the display status: a slice that needs the person puts the parent under Needs you.
  if (item.status === "waiting" && stop?.kind === "slices")
    return {
      tone: "neutral", glyph: <Clock size={14} aria-hidden />, title: WAITING_FOR_SLICES, where, node: stop.node, text: slicesWaitText(item.slices?.needs_you),
      facts: item.slices ? [["slices", slicesLine(item).replace(/^slices: /, "")]] : [],
      actions: [],
    };
  if (status === "waiting" && stop?.kind === "wait")
    return {
      tone: "neutral", glyph: <Clock size={14} aria-hidden />, title: waitTitle(stop.reason), where, node: stop.node, text: stop.reason ?? undefined,
      facts: stop.resume_at ? [["next check", until(stop.resume_at, h.now)]] : [],
      actions: [],
    };
  if (status === "needs_you" && stop?.kind === "conflict") {
    const unresolved = list(facts.unresolved);
    const resolved = list(facts.resolved);
    return {
      tone: "warn", glyph: <CircleHelp size={14} aria-hidden />, title: REBASE_NEEDS_YOU, where, node: stop.node, text: stop.reason ?? undefined,
      facts: [
        ...(unresolved.length ? [["unresolved", unresolved.join(" · ")] as [string, ReactNode]] : []),
        ...(resolved.length ? [["resolved", resolved.join(" · ")] as [string, ReactNode]] : []),
        ...(spent ? [spent] : []),
      ],
      actions: [
        // Decisions §14: the review page on that node.
        { label: REVIEW_THE_CONFLICTS, primary: true, run: () => h.onReview(stop.node ?? undefined) },
        ...when(admits(item, "escalate", true), { label: "Send back with guidance", run: h.onEscalate }),
      ],
    };
  }
  if (status === "needs_you" && stop?.kind === "mr_closed") {
    const ref = str(facts.ref) ?? (item.mr_ref ? String(item.mr_ref.number) : "");
    const refText = ref ? mrRefText({ number: Number(ref), url: str(facts.url) ?? item.mr_ref?.url ?? null }) : "!";
    const closed = [...events].reverse().find((e) => e.type === "mr_closed");
    const opened = [...events].reverse().find((e) => e.type === "mr_opened");
    const by = str(closed?.payload.by);
    return {
      tone: "warn", glyph: <CircleHelp size={14} aria-hidden />, title: `MR ${refText} was closed on the forge`,
      where: [stop.node && nameOf(item.chain_definition.nodes, stop.node), closed ? `closed ${by ? `by ${by} ` : ""}${ago(closed.created_at)}, not merged` : "not merged"].filter(Boolean).join(" · "),
      node: stop.node,
      text: MR_SYNC_STOPPED,
      facts: [],
      actions: [
        ...when(admits(item, "reopen_mr", true), { label: `Reopen ${refText}`, primary: true, run: () => run(act.reopenMr(item.id)) }),
        ...when(!!opened?.node_id && admits(item, "retry", true), { label: "Open a new MR", run: () => run(act.retry(item.id, { path: opened!.node_id! })) }),
        ...when(admits(item, "cancel", true), { label: "Cancel item…", run: h.onCancel }),
      ],
    };
  }
  // Any other stop that needs you: a stuck fix loop, a question with no text, a kind a later server adds.
  // A gate, a question, a cap and a budget have their banner or question card; this one has its own way on (R11a-01).
  if (status === "needs_you" && stop && !(["gate", "budget", "cap"] as string[]).includes(stop.kind) && !(stop.kind === "question" && item.needs_context_question)) {
    // A fix loop stopped on CI that failed outside the code: re-running it is the way on, and it retries.
    const rerun = admits(item, "rerun_ci", false);
    const findings = judgedFindings(item, events);
    return {
      tone: "warn", glyph: <CircleHelp size={14} aria-hidden />, title: stop.kind === "stuck" ? "Stuck" : "Needs you", where, text: stop.reason ?? undefined, node: stop.node,
      facts: spent ? [spent] : [],
      body: findings.length ? <FindingRows item={item} findings={findings} /> : undefined,
      actions: [
        ...when(rerun, { label: "Re-run CI", primary: true, run: () => run(act.rerunCi(item.id)) }),
        ...when(admits(item, "retry", true), { ...retryFrom(item, node, run), primary: !rerun }),
        ...when(admits(item, "escalate", true), { label: TALK, run: h.onEscalate }),
      ],
    };
  }
  const held = status === "queued" && item.queued?.why === "checkout" ? item.queued : null;
  if (held) {
    // The holder is a fact linking to it, as the Blocked card's items are: not run into the sentence.
    return {
      tone: "neutral", glyph: <Clock size={14} aria-hidden />, title: "Queued", where: WAITING_FOR_CHECKOUT,
      text: CHECKOUT_FREES,
      facts: held.held_by ? [[IN_USE_BY, <Link className={linkButtonClass({ inline: true })} to={`/work-items/${encodeURIComponent(held.held_by)}`}>{held.held_by_title ?? held.held_by}</Link>]] : [],
      actions: [],
    };
  }
  if (status === "queued" && item.queued?.storage) {
    const s = item.queued.storage;
    return {
      tone: "neutral", glyph: <Clock size={14} aria-hidden />, title: "Queued",
      text: `Waiting for space: ${countedAgainst(s.used_bytes, s.limit_bytes)}. It starts when space frees.`,
      facts: [], actions: [],
    };
  }
  if (status === "done") {
    const mr = item.mr_ref;
    const closed = [...events].reverse().find((e) => e.type === "mr_closed");
    const reopened = [...events].reverse().find((e) => e.type === "mr_reopened");
    const mrClosed = !!closed && (!reopened || reopened.seq < closed.seq);
    const total = h.files?.length ? totals(h.files) : null;
    const took = item.running_time ? elapsed(item.running_time.running_s * 1000) : null;
    const facts: [string, ReactNode][] = [
      ...(mr ? [["merge request", <><LinkButton href={mr.url} target="_blank" rel="noreferrer">{mrRefText(mr)}</LinkButton>{mrClosed ? " · closed on the forge" : ""}</>] as [string, ReactNode]] : []),
      ...(h.files?.length ? [["changes", <>{plural(h.files.length, "file")} <span className="item-add">+{total!.add}</span> <span className="item-del">−{total!.del}</span></>] as [string, ReactNode]] : []),
      ...(spent ? [spent] : []),
      ...(took ? [["took", took] as [string, ReactNode]] : []),
    ];
    return {
      tone: "neutral", glyph: <CircleCheck size={14} aria-hidden />, title: "Done",
      text: doneText(item),
      facts,
      actions: when(admits(item, "archive", true), { label: "Archive", run: () => run(act.archive(item.id)) }),
    };
  }
  if (status === "cancelled") {
    const ev = [...events].reverse().find((e) => e.type === "work_item_cancelled");
    const at = str(ev?.payload.node_id) ?? item.current_node_id;
    // An abandon alone (no cancel before it) deleted the worktree and branch: the card says so, and why.
    if (!ev && events.some((e) => e.type === "work_item_abandoned")) {
      return {
        tone: "muted", glyph: <Ban size={14} aria-hidden />, title: ABANDONED, where: at ? `at ${nameOf(item.chain_definition.nodes, at)}` : undefined, node: at,
        text: `${ABANDONED_TEXT} Duplicating it starts a new one with the same title, brief and chain.`,
        facts: [
          ...(spent ? [["spent", usd(item.budget_cap!.spent_usd)] as [string, ReactNode]] : []),
          ["reason", item.ended_reason || NO_REASON_GIVEN],
        ],
        actions: [
          { label: "Duplicate as new item", primary: true, run: h.onDuplicate },
          ...when(admits(item, "archive", true), { label: "Archive", run: () => run(act.archive(item.id)) }),
        ],
      };
    }
    // A cancelled item that never started made nothing: no branch, no
    // worktree, no findings or threads to keep (#1343). `neverStarted()`
    // only matches a paused item, so this reads `started_at` itself: it
    // stays null until the chain's first node starts.
    const neverRan = !item.started_at;
    return {
      tone: "muted", glyph: <Ban size={14} aria-hidden />, title: "Cancelled", where: at ? `at ${nameOf(item.chain_definition.nodes, at)}` : undefined, node: at,
      text: neverRan ? "The run never started, so nothing was made yet. A cancelled item stays cancelled; duplicating it starts a new one with the same title, brief and chain." : "The run stopped. Everything it produced is kept. A cancelled item stays cancelled; duplicating it starts a new one with the same title, brief and chain.",
      facts: [
        ...(neverRan ? [] : [["work kept", "the branch, the worktree until it is archived, findings and threads"] as [string, ReactNode]]),
        ...(spent ? [["spent", usd(item.budget_cap!.spent_usd)] as [string, ReactNode]] : []),
        ["reason", item.ended_reason || str(ev?.payload.reason) || NO_REASON_GIVEN],
      ],
      actions: [
        { label: "Duplicate as new item", primary: true, run: h.onDuplicate },
        ...when(admits(item, "archive", true), { label: "Archive", run: () => run(act.archive(item.id)) }),
      ],
    };
  }
  return null;
}

/** The events a card needs that the detail does not carry (who closed the MR,
 *  which node opened it, the cancel's reason, why it paused, the findings a
 *  judge stopped on): read once, for those cards only. */
function useEndEvents(
  item: ItemDetail,
  wants = item.display_status === "cancelled" || item.display_status === "done" || item.stop?.kind === "mr_closed" || item.stop?.kind === "stuck",
): KraftEvent[] {
  const [events, setEvents] = useState<KraftEvent[]>([]);
  useEffect(() => {
    if (!wants) return setEvents([]);
    api.getEvents(item.id).then(setEvents, () => setEvents([]));
  }, [item.id, wants, item.updated_at]);
  return events;
}

/** What the item still comes after, each a link to its page, for as long as
 *  one of them is unfinished. Unblock is offered where `/unblock` takes it (a
 *  blocked or paused item) and drops the unfinished ones. A blocked item with
 *  none left stays blocked until the scheduler's next pass, and says so. */
export function ComesAfterCard({ item, reload }: { item: ItemDetail; reload: () => void }) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const deps = item.dependencies ?? [];
  const waits = deps.filter((d) => !d.met).length;
  const blocked = item.display_status === "blocked";
  if (!waits && !blocked) return null;
  const unblock = async () => {
    setBusy(true);
    setError(null);
    const r = await act.unblock(item.id);
    setBusy(false);
    if (r.ok) reload();
    else setError(r.error);
  };
  return (
    <FoldingCard id={item.id} tone="neutral" glyph={<Clock size={14} aria-hidden />} title={blocked ? "Blocked" : "Comes after"} where={waits ? `waiting on ${plural(waits, "item")}` : RELEASED.where}>
      <p className="item-card-text">{!waits ? RELEASED.text : blocked ? "Kraft starts it when they complete." : "Started before they complete, it is blocked until they do."}</p>
      <dl className="item-facts item-card-facts">
        {deps.map((d) => (
          <div key={d.id}><dt>{d.status.replace("_", " ")}</dt><dd><Link className={linkButtonClass({ inline: true })} to={`/work-items/${encodeURIComponent(d.id)}`}>{d.title}</Link></dd></div>
        ))}
      </dl>
      {error && <p className="item-error" role="alert">{error}</p>}
      {waits > 0 && (blocked || item.display_status === "paused") && admits(item, "unblock", true) && (
        <div className="item-actions">
          <Button disabled={busy} onClick={unblock}>Unblock</Button>
        </div>
      )}
    </FoldingCard>
  );
}

/** The paused card (Decisions §6 Steer and pause, prototype lines 85–90): a
 *  steer, its target when more than one agent task is paused, and Resume. A
 *  never-started item gets the not-started card instead: nothing ran, so
 *  there is nothing to resume or steer; Start is the main button. */
export function PausedCard({ item, reload }: { item: ItemDetail; reload: () => void }) {
  const paused = item.worker_sessions.filter((s) => s.status === "paused" && s.hook_point.split(".").length === 3);
  const [steer, setSteer] = useState(item.pending_steer_context ?? "");
  const [target, setTarget] = useState<string>("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const broken = brokenBase(useEndEvents(item, item.display_status === "paused"));
  if (item.display_status !== "paused") return null;
  if (neverStarted(item)) return <NotStartedCard item={item} />;
  const resumes = admits(item, "resume", true);
  // No agent task paused at this node: the server refuses a steer, so offer plain Resume only.
  const steerable = item.steerable !== false;
  // One primary: Resume until a steer is typed, then Resume with steer.
  const steered = steerable && !!steer.trim();
  const what = item.current_node_id ? ` at ${nameOf(item.chain_definition.nodes, item.current_node_id)}` : "";
  const resume = async (withSteer: boolean) => {
    setBusy(true);
    setError(null);
    const s = withSteer ? steer.trim() : "";
    const r = target && s ? await act.resume(item.id, null, { [target]: s }) : await act.resume(item.id, s || null);
    setBusy(false);
    if (r.ok) reload();
    else setError(r.error);
  };
  return (
    <FoldingCard id={item.id} tone="neutral" glyph={<Pause size={14} aria-hidden />} title="Paused" where={what.trim()}>
      {broken && (
        <>
          <p className="item-card-text">{BROKEN_BASE_TEXT}</p>
          <dl className="item-facts item-card-facts">
            <div><dt>broken by</dt><dd><Link className={linkButtonClass({ inline: true })} to={`/work-items/${encodeURIComponent(broken.by)}`}>{broken.by}</Link></dd></div>
            {broken.bead && <div><dt>follow-up</dt><dd>{broken.bead}</dd></div>}
          </dl>
        </>
      )}
      {steerable && <textarea aria-label="Steer" className="item-input" rows={2} placeholder="Steer the next agent (optional)" value={steer} onChange={(e) => setSteer(e.target.value)} onKeyDown={sendOnModEnter(() => resume(true), !busy && !!steer.trim())} />}
      {steerable && paused.length > 1 && (
        <label className="item-check">
          steer goes to
          <Select className="item-select" value={target} onChange={(e) => setTarget(e.target.value)}>
            <option value="">every paused task</option>
            {paused.map((s) => <option key={s.id} value={s.hook_point}>{taskName(s.hook_point)}</option>)}
          </Select>
        </label>
      )}
      {error && <p className="item-error" role="alert">{error}</p>}
      <div className="item-actions">
        {resumes && <Button variant="primary" disabled={busy} onClick={() => resume(steered)}>{steered ? "Resume with steer" : "Resume"}</Button>}
      </div>
    </FoldingCard>
  );
}

/** Words only: Start is the header's main button (the peek's footer), as Resume is for a paused item. */
function NotStartedCard({ item }: { item: ItemDetail }) {
  const first = item.chain_definition.nodes[0]?.id;
  return (
    <section className="item-card is-neutral" aria-label="Not started">
      <h2 className="item-card-head"><Clock size={14} aria-hidden /> <span className="item-card-title">Not started</span></h2>
      <p className="item-muted">Nothing has run, and nothing spends tokens until you start it.{first ? ` Start runs it from ${first}.` : ""}</p>
    </section>
  );
}

/** Where "Open the full log" goes: the failed task's pane on its Log tab, or the node's when the task is not in the chain. */
type Finding = { severity: string; message: string; file?: string | null; line?: number | null; source_plugin?: string | null };

/** The findings the fix-loop judge stopped on, when this stop is its verdict:
 *  the node's latest, whose reasoning the reason carries. Any other stop, a
 *  stall or a cap, would read an older verdict's findings as its own. */
export function judgedFindings(item: ItemDetail, events: KraftEvent[]): Finding[] {
  const stop = item.stop;
  const verdict = events.filter((e) => e.type === "judge_verdict" && e.payload.node_id === stop?.node).at(-1)?.payload;
  const said = str(verdict?.reasoning);
  if (verdict?.verdict !== "stop_needs_human" || !said || !(stop?.reason ?? "").includes(said)) return [];
  return Array.isArray(verdict.findings) ? (verdict.findings as Finding[]) : [];
}

/** One row per finding: its severity, what it says (a failed command's runs to lines), where, and the log of the
 *  task that found it: `source_plugin`, the task's path, as a job's label is a failed command's own text. */
function FindingRows({ item, findings }: { item: ItemDetail; findings: Finding[] }) {
  return (
    <ul className="item-card-findings" aria-label="Findings">
      {findings.map((f, i) => {
        const sel = f.source_plugin ? pathSel(f.source_plugin, item.chain_definition.nodes) : null;
        return (
          <li key={i}>
            <span className="item-card-severity">{f.severity}</span> <span className="item-card-finding-text">{f.message}</span>
            {f.file && <code className="item-card-finding-at">{f.line ? `${f.file}:${f.line}` : f.file}</code>}
            {sel && <Link className={linkButtonClass({ inline: true })} aria-label={`log: ${f.message.split("\n")[0]}`} to={placeUrl(item.id, { sel, tab: "log" })}>log</Link>}
          </li>
        );
      })}
    </ul>
  );
}

function logLink(item: ItemDetail): string {
  const stop = item.stop;
  const sel = stop?.task ? pathSel(stop.task, item.chain_definition.nodes) : null;
  if (sel) return placeUrl(item.id, { sel, tab: "log" });
  return placeUrl(item.id, { sel: stop?.node ? { kind: "node", node: stop.node } : { kind: "chain" } });
}

/** The session the failed stop is about: the stop's task, else the node's newest, an escalation turn apart. */
function failedSession(item: ItemDetail): WorkerSession | null {
  const stop = item.stop;
  if (!stop?.node) return null;
  const onNode = item.worker_sessions.filter((s) => s.node_id === stop.node && !/(^|\.)escalation$/.test(s.hook_point));
  const ofTask = stop.task ? onNode.filter((s) => s.hook_point === stop.task) : [];
  return [...(ofTask.length ? ofTask : onNode)].sort((a, b) => a.created_at.localeCompare(b.created_at)).at(-1) ?? null;
}

const TAIL = 5;

/** The end of the failed task's log, for a stop that names no cause: what the agent last said, and the way to the rest. */
function FailedTail({ item, to }: { item: ItemDetail; to: string }) {
  const session = failedSession(item);
  if (!session) return <p className="item-muted">No session log to show for this stop.</p>;
  return <Tail itemId={item.id} session={session} to={to} />;
}

function Tail({ itemId, session, to }: { itemId: string; session: WorkerSession; to: string }) {
  const { lines, error } = useLogLines(itemId, session.id, session.status === "running");
  const last = (lines ?? []).filter((l) => !l.truncated).map(logLineText).filter((t) => t.trim()).slice(-TAIL);
  return (
    <div className="item-tail">
      {error ? <p className="item-muted">{error}</p>
        : !lines ? <p className="item-muted">Reading the log…</p>
        : !last.length ? <p className="item-muted">The log is empty.</p>
        : <ul className="item-tail-lines" aria-label="Last lines of the log">{last.map((t, i) => <li key={i}>{t}</li>)}</ul>}
      <Link className={linkButtonClass()} to={to}>Open the full log →</Link>
    </div>
  );
}

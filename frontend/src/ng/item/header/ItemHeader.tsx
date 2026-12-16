import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { elapsedBetween } from "../../../format";
import { useGroupCount } from "../../board/counts";
import { Clock, EllipsisVertical } from "../../icons";
import { HeaderActions } from "../../shell/HeaderActions";
import { Menu, type MenuItem } from "../../ui/Menu";
import { Popover } from "../../ui/Popover";
import { showToast } from "../../ui/Toast";
import { act } from "../actions";
import { useDraft } from "../draft/context";
import { DraftState, ReviewButton } from "../draft/DraftBar";
import { standingNode } from "../cursor";
import { retryBody } from "../paths";
import { placeUrl } from "../url";
import { archivable, bodyOffers, headerState, menuDoors, neverStarted, type PanelItem } from "../status";
import type { ItemDetail } from "../useItem";
import { OneOffReview } from "../OneOffReview";
import { CancelCard } from "./CancelCard";
import { CompleteCard, PauseConfirm } from "./Dialogs";
import { MainButton, PANEL_LABEL } from "./MainButton";
import { IN_YOUR_CHECKOUT, PAUSE_THIS_ITEM } from "../../board/sharedWords";
import { REMOVE_FROM_QUEUE_TITLE } from "../sharedWords";
import { withBase } from "../../base";
import { Badge } from "../../ui/Badge";
import { hint } from "../../ui/Tooltip";

const ENDED = new Set(["done", "cancelled", "archived"]);

/** Duplicate (B3): file the copy, open it, and say if it looks like a duplicate of another open item. */
export function useDuplicate(id: string, onError: (e: string) => void) {
  const navigate = useNavigate();
  return async () => {
    const r = await act.duplicate(id);
    if (!r.ok) return onError(r.error);
    if (r.body.duplicate_warning) showToast(r.body.duplicate_warning, 6000);
    navigate(`/work-items/${encodeURIComponent(r.body.id)}`);
  };
}

type Props = {
  item: ItemDetail;
  reload: () => void;
  /** Select the chain and open its Config tab (Item settings). */
  onSettings: () => void;
  /** Raise cap: the Config tab with the budget editor open on a budget stop. Item settings when absent. */
  onRaise?: () => void;
  /** Open gate: the gate's pane on the item page. The review page's gate view when absent. */
  onGate?: (gate: string) => void;
  /** Answer: the question card's answer box. The item page when absent. */
  onAnswer?: () => void;
  /** Outside triggers for the cancel card (the MR-closed state card's Cancel item…). */
  cancelOpen?: boolean;
  onCancelOpen?: (open: boolean) => void;
  /** Talk to the agent: the item page's chat column. The item page, its chat open, when absent. */
  onTalk?: () => void;
  /** The item page, whose banner or state card carries the primary action: the header then shows state and the ⋮ only. */
  bodyActs?: boolean;
  /** The page shows a past moment: the elapsed clock and the badge as they were, a ⋮ with only Copy ID and Copy link, and no action. */
  looking?: boolean;
};

/** The right side of the item page's header row (Decisions §1, §14): others
 *  need you, elapsed, the badge, the main button with its panel, and ⋮. */
export function ItemHeader({ item, reload, onSettings, onRaise, onGate, onAnswer, cancelOpen, onCancelOpen, onTalk, bodyActs, looking }: Props) {
  const group = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();
  // The board's Needs you count, this item left out.
  const others = useGroupCount("needs", item.id);
  const state = headerState(item);
  // Its main button gone, the panel's doors (Talk to the agent, Mark complete…, Cancel…) move to the ⋮.
  const hs = bodyActs && bodyOffers(item, state.main) ? { ...state, main: null } : state;
  const [pausing, setPausing] = useState(false);
  const [completing, setCompleting] = useState(false);
  const [localCancel, setLocalCancel] = useState(false);
  const cancelling = cancelOpen ?? localCancel;
  const setCancelling = onCancelOpen ?? setLocalCancel;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ended = ENDED.has(item.display_status ?? "");
  const gone = item.worktree_exists === false;
  // The elapsed clock ticks as the pane's does: every second while an agent or a check runs, else every 30 s (R11b-11).
  const ticking = !ended && item.worker_sessions.some((s) => s.status === "running" || s.status === "pending");
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    setNow(Date.now());
    const t = setInterval(() => setNow(Date.now()), ticking ? 1_000 : 30_000);
    return () => clearInterval(t);
  }, [ticking]);

  const run = async (p: Promise<{ ok: boolean; error?: string }>) => {
    setBusy(true);
    setError(null);
    const r = await p;
    setBusy(false);
    if (!r.ok) setError((r as { error: string }).error);
    else reload();
    return r.ok;
  };

  const draft = useDraft();
  const node = standingNode(item.chain_definition.nodes, item.stop?.node ?? item.current_node_id);
  // Start is a resume from node zero: a never-started item has no current node.
  const startRun = () => void run(act.resume(item.id));
  // An item with a one-off chain reads it first, however the page last saw it (a draft applied since may have changed it):
  // the review starts it at once when nothing needs approving, else Approve and start approves, then resumes.
  // "pressed": a Start someone clicked, which starts at once when the read finds nothing to approve; "link": an address, which never does.
  const [reviewing, setReviewing] = useState<false | "pressed" | "link">(false);
  const [reading, setReading] = useState(false);
  const start = () => (item.one_off ? setReviewing("pressed") : startRun());
  // Start never applies a draft, so with one it asks first: Apply and start, or start without it.
  const asksFirst = () => hs.main === "start" && !!draft?.ops.some((o) => !o.passed);
  // A Start pressed elsewhere (the board's peek) found a draft or a one-off chain and came here, carrying
  // `{ start: true }` in router state, to ask the same question once the draft is read. `?start=1`, an
  // address anyone can send, still opens the question, but only on an item whose main way on is Start,
  // and nothing it opens starts without a click here.
  const location = useLocation();
  const [params] = useSearchParams();
  const pressed = (location.state as { start?: boolean } | null)?.start === true;
  const askedHere = pressed || params.get("start") === "1";
  const draftStatus = draft?.draft.status;
  useEffect(() => {
    if (!askedHere || (draft && draftStatus === "loading")) return;
    const search = new URLSearchParams(params);
    search.delete("start");
    const q = search.toString();
    navigate({ pathname: location.pathname, search: q ? `?${q}` : "", hash: location.hash }, { replace: true, state: { ...(location.state as object | null), start: undefined } });
    if (hs.main !== "start") return;
    if (draft && asksFirst()) draft.setReviewing(true, start);
    else if (item.one_off) setReviewing(pressed ? "pressed" : "link");
    // Once per arrival: the param and the state are gone after this.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [askedHere, draftStatus]);
  // The draft this page read can be stale: one made in another tab or from the CLI since
  // would be started past. Start reads it again first, as the peek and the phone do (R10b-07).
  const startFresh = async () => {
    if (!draft) return start();
    setBusy(true);
    const a = await draft.draft.reload();
    setBusy(false);
    if (a.status === 404) return start();
    const ops = a.status === 200 ? (a.body as { ops?: { passed?: boolean }[] }).ops : undefined;
    if (!Array.isArray(ops)) return setError("Could not read this item's draft, so it was not started: try again.");
    if (ops.some((o) => !o.passed)) return draft.setReviewing(true, start);
    start();
  };
  // Once a card's action is done the card is gone, and the button in it that had the
  // focus with it: the focus goes to the main button, which is the next way on (R12b-08).
  const toMain = () => requestAnimationFrame(() => group.current?.querySelector<HTMLElement>(".item-main-action, .icon-btn")?.focus());
  const queued = item.display_status === "queued";
  const itemUrl = `/work-items/${encodeURIComponent(item.id)}`;
  const onMain = () => {
    if (hs.main === "pause") return setPausing(true);
    if (hs.main === "raise") return (onRaise ?? onSettings)();
    if (hs.main === "gate") {
      const gate = item.pending_gate ?? item.stop?.node ?? "";
      return onGate ? onGate(gate) : navigate(`${itemUrl}/review?gate=${encodeURIComponent(gate)}`);
    }
    if (hs.main === "answer") return onAnswer ? onAnswer() : navigate(itemUrl);
    if (hs.main === "conflicts") return navigate(`${itemUrl}/review${item.stop?.node ? `?nodes=${encodeURIComponent(item.stop.node)}` : ""}`);
    if (hs.main === "reopen") return void run(act.reopenMr(item.id));
    if (hs.main === "rerun") return void run(act.rerunCi(item.id));
    if (asksFirst()) return draft!.setReviewing(true, start);
    if (hs.main === "start") return void startFresh();
    // Only an item that never started can need its chain approved: a resume goes straight to the server.
    if (hs.main === "resume") return startRun();
    if (hs.main === "retry") return void run(act.retry(item.id, retryBody(node, item.stop)));
    if (hs.main === "archive") return void run(act.archive(item.id));
    return void run(act.restore(item.id));
  };
  const onItem = (it: PanelItem) => {
    if (it === "escalate") (onTalk ?? (() => navigate(placeUrl(item.id, { sel: { kind: "chain" }, chat: true }))))();
    else if (it === "complete") setCompleting(true);
    else if (it === "cancel") setCancelling(true);
    else void run(act.archive(item.id));
  };
  const duplicate = useDuplicate(item.id, setError);
  const copy = (text: string, what: string) => navigator.clipboard?.writeText(text).then(() => showToast(`Copied ${what}`), () => {});

  const menu: MenuItem[] = [
    { label: "Review changes", onSelect: () => navigate(`/work-items/${encodeURIComponent(item.id)}/review`) },
    { label: "Item settings", onSelect: onSettings },
    { label: "Open worktree in editor", onSelect: () => void run(act.openWorktree(item.id)), ...(gone && { disabled: true, sub: neverStarted(item) ? "not started yet" : ended ? "worktree removed" : "worktree removed · Retry recreates it" }) },
    { label: "Copy ID", onSelect: () => copy(item.id, "ID") },
    // R21: copied links stay on the shipped path until cutover.
    { label: "Copy link", onSelect: () => copy(`${window.location.origin}${withBase(`/work-items/${item.id}`)}`, "link") },
    ...menuDoors(item).map((): MenuItem => ({ label: "Duplicate as new item", onSelect: duplicate })),
    // No main button (the server admits none of its ways on): the panel's doors, which would be under it, stay reachable here.
    ...(hs.main ? [] : hs.panel.filter((it) => it !== "archive" || archivable(item)).map((it): MenuItem => ({ label: PANEL_LABEL[it], onSelect: () => onItem(it) }))),
  ];

  const endedAt = ended ? (item.ended_at ?? item.updated_at) : null;
  // At a past moment the header says what was true then and offers nothing to do: the elapsed time runs to the moment
  // (`updated_at` is the frame's time), and the ⋮ keeps only the two copies.
  if (looking) {
    return (
      <HeaderActions>
        <span className="item-elapsed" title={`Since ${new Date(item.started_at ?? item.created_at).toLocaleString()}`}>
          <Clock size={12} aria-hidden /> {elapsedBetween(item.started_at ?? item.created_at, endedAt, Date.parse(item.updated_at))}
        </span>
        <Badge tone={hs.tone} mono>{hs.badge}</Badge>
        <Menu label="Item menu" trigger={<EllipsisVertical size={16} aria-hidden />} items={menu.filter((m) => m.label.startsWith("Copy "))} />
      </HeaderActions>
    );
  }
  return (
    <>
    <DraftState />
    <HeaderActions>
      <ReviewButton />
      {others > 0 && (
        <Link className="item-others" to="/">
          <span className="item-dot" aria-hidden /> {others} {others === 1 ? "other needs" : "others need"} you
        </Link>
      )}
      <span className="item-elapsed" title={`Since ${new Date(item.started_at ?? item.created_at).toLocaleString()}`}>
        <Clock size={12} aria-hidden /> {elapsedBetween(item.started_at ?? item.created_at, endedAt, now)}
      </span>
      {/* Focusable, so the checkout's path in its tip reaches a keyboard as well as a pointer. */}
      {item.in_place && <Badge className="item-inplace" role="note" tabIndex={0} {...hint(item.worktree_path ?? item.repo)}>{IN_YOUR_CHECKOUT}</Badge>}
      <Badge tone={hs.tone} mono>{item.display_status === "running" && <span className="run-dot" aria-hidden />}{hs.badge}</Badge>
      {/* Without a main button the group anchors the cards (pause, cancel) itself. */}
      <div className="item-main-group" ref={hs.main ? undefined : group}>
        {hs.main && <MainButton main={hs.main} panel={hs.panel} archivable={archivable(item)} queued={queued} busy={busy || reading} onMain={onMain} onItem={onItem} groupRef={group} />}
        <Menu label="Item menu" trigger={<EllipsisVertical size={16} aria-hidden />} items={menu} />
      </div>
      {error && !pausing && <span className="item-error item-header-error" role="alert">{error}</span>}
      <Popover anchor={group} open={pausing} notch onClose={() => setPausing(false)} role="dialog" label={queued ? REMOVE_FROM_QUEUE_TITLE : PAUSE_THIS_ITEM}>
        <PauseConfirm queued={queued} busy={busy} error={error} onClose={() => setPausing(false)} onPause={async () => { if (await run(act.pause(item.id))) { setPausing(false); toMain(); } }} />
      </Popover>
      {reviewing && <OneOffReview itemId={item.id} fromLink={reviewing === "link"} onReading={setReading} onClose={() => { setReviewing(false); setReading(false); }} onApproved={() => { setReviewing(false); startRun(); }} />}
      {cancelling && <CancelCard id={item.id} neverStarted={neverStarted(item)} anchor={group} onClose={() => setCancelling(false)} onDone={() => { setCancelling(false); reload(); toMain(); }} />}
      {completing && <CompleteCard id={item.id} anchor={group} onClose={() => setCompleting(false)} onDone={() => { setCompleting(false); reload(); toMain(); }} />}
    </HeaderActions>
    </>
  );
}

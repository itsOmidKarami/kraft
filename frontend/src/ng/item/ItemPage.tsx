import { useEffect, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { Skeleton } from "../board/Skeleton";
import { Placeholder } from "../shell/Placeholder";
import { usePageItem } from "../shell/pageItem";
import { Banner, QuestionCard } from "./Banner";
import { ItemDraftProvider } from "./draft/context";
import { useSelect } from "./draft/select";
import { LeaveGuard } from "./draft/LeaveDialog";
import { ReviewDialog } from "./draft/ReviewDialog";
import { ItemHeader, useDuplicate } from "./header/ItemHeader";
import { ENDED } from "./chainValues";
import { ComesAfterCard, PausedCard, StateCard } from "./StateCard";
import { Brief, DiffLine, Title, useDiffFiles } from "./Top";
import { ESCALATION } from "./nodeGraph";
import { reviewedBelow } from "./status";
import { placeUrl, stopPlace, withChat } from "./url";
import { askChat, openBudgetEditor, Workspace } from "./Workspace";
import { openLimitEditor } from "./RaiseLimit";
import { runVersion, useItem, type ItemDetail } from "./useItem";
import "./item.css";

/** `/work-items/:id[/nodes/:node]`: one item, its chain and the pane (W5). */
export function ItemPage() {
  const { id = "" } = useParams();
  const loaded = useItem(id);
  const setPageItem = usePageItem((s) => s.set);
  const item = loaded.state === "ready" ? loaded.item : null;
  useEffect(() => {
    setPageItem(item);
    return () => setPageItem(null);
  }, [item, setPageItem]);
  if (loaded.state === "loading") return <div className="item-page"><Skeleton label="Loading the work item" /></div>;
  if (loaded.state === "missing")
    return <Placeholder label="Work item not found" note={`There is no work item ${id}. It may have been removed.`} />;
  return (
    <ItemDraftProvider item={loaded.item} reload={loaded.reload}>
      <Item item={loaded.item} version={loaded.version} reload={loaded.reload} />
      <ReviewDialog />
      <LeaveGuard />
    </ItemDraftProvider>
  );
}

function Item({ item, version, reload }: { item: ItemDetail; version: string; reload: () => void }) {
  const navigate = useNavigate();
  const { node: nodeView } = useParams();
  const [cancelling, setCancelling] = useState(false);
  const [escalating, setEscalating] = useState(false);
  const [cardError, setCardError] = useState<string | null>(null);
  const duplicate = useDuplicate(item.id, setCardError);
  // Read once for the diff line and the failed card's "work kept".
  // A joined slice's own worktree is gone, but the server reads its commits on its parent's branch.
  const files = useDiffFiles(item.id, runVersion(item), item.worktree_exists === false && !item.parent_id);
  const openGate = useSelect(item.id);
  const openNode = (node: string) => navigate(placeUrl(item.id, stopPlace(item.stop, node, item.chain_definition.nodes)));
  const settings = () => navigate(placeUrl(item.id, { sel: { kind: "chain" }, tab: "config" }));
  // Raise cap (the banner's and the header's) opens the banner's editor on a stop that names its limit (R12b-06),
  // and the budget editor on a budget stop, as the peek's does (R11a-05).
  const raise = () => {
    if (item.stop?.limit) return openLimitEditor(item.id);
    if (item.stop?.kind === "budget") openBudgetEditor(item.id);
    settings();
  };
  const [search, setSearch] = useSearchParams();
  // The chat column, where the server sends one; an older server keeps the escalation's own pane and its one-message card.
  // The ask counts each opening: a click while the URL already has `?chat=1` still gives the chat its room.
  const chatOpen = () => { askChat(); setSearch(withChat(search)); };
  const talk = () => (item.chat ? chatOpen() : setEscalating(true));
  const threadOf = () => (item.chat ? chatOpen() : item.stop?.node && navigate(placeUrl(item.id, { node: item.stop.node, sel: { kind: "task", node: item.stop.node, step: ESCALATION, task: ESCALATION } })));
  // The header's Answer: the question card's box when it is on the page, else the thread the question is in.
  const answer = () => {
    const box = document.querySelector<HTMLTextAreaElement>('textarea[aria-label="Your answer"]');
    if (box) return box.focus();
    threadOf();
  };
  return (
    <div className="item-page">
      <ItemHeader item={item} reload={reload} onSettings={settings} onRaise={raise} onGate={openGate} onAnswer={answer} cancelOpen={cancelling} onCancelOpen={setCancelling} escalateOpen={escalating} onEscalateOpen={(open) => (open ? talk() : setEscalating(false))} bodyActs />
      <div className="item-top">
        <Title id={item.id} title={item.title} onSaved={reload} />
        {!nodeView && <Brief id={item.id} brief={item.description ?? ""} ended={ENDED.has(item.display_status ?? "")} onSaved={reload} />}
        <DiffLine id={item.id} version={runVersion(item)} files={files} review={!reviewedBelow(item)} />
      </div>
      <Banner item={item} onRaise={raise} reload={reload} onTalk={item.chat ? talk : undefined} />
      <StateCard item={item} files={files} reload={reload} onCancel={() => setCancelling(true)} onEscalate={talk} onDuplicate={duplicate} onOpenNode={openNode} />
      {cardError && <p className="item-error" role="alert">{cardError}</p>}
      <ComesAfterCard item={item} reload={reload} />
      <PausedCard item={item} reload={reload} />
      <QuestionCard item={item} compact={!!nodeView} reload={reload} onOpenThread={threadOf} />
      <Workspace item={item} version={version} reload={reload} />
    </div>
  );
}

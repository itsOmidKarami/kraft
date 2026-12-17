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
import { reviewedBelow } from "./status";
import { placeUrl, stopPlace, withChat } from "./url";
import { usePastItem } from "./moment";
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

function Item({ item: live, version, reload }: { item: ItemDetail; version: string; reload: () => void }) {
  // The past item the time bar is on, while it is on one of this page's item: the page outside the workspace is
  // looking only, and drawn from it. Everything that acts on the present (the banner, the cards, the diff line) is out.
  const past = usePastItem(live.id);
  const item = past ?? live;
  const navigate = useNavigate();
  const { node: nodeView } = useParams();
  const [cancelling, setCancelling] = useState(false);
  const [cardError, setCardError] = useState<string | null>(null);
  const duplicate = useDuplicate(item.id, setCardError);
  // Read once for the diff line and the failed card's "work kept".
  // A joined slice's own worktree is gone, but the server reads its commits on its parent's branch.
  const files = useDiffFiles(live.id, runVersion(live), live.worktree_exists === false && !live.parent_id);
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
  // Talking to the agent, and the escalation's thread, are the chat column. The ask counts each opening: a click while
  // the URL already has `?chat=1` still gives the chat its room.
  const talk = () => { askChat(); setSearch(withChat(search)); };
  // The header's Answer: the question card's box when it is on the page, else the thread the question is in.
  const answer = () => {
    const box = document.querySelector<HTMLTextAreaElement>('textarea[aria-label="Your answer"]');
    if (box) return box.focus();
    talk();
  };
  return (
    <div className="item-page">
      <ItemHeader item={item} reload={reload} onSettings={settings} onRaise={raise} onGate={openGate} onAnswer={answer} cancelOpen={cancelling} onCancelOpen={setCancelling} onTalk={talk} bodyActs looking={!!past} />
      <div className="item-top">
        <Title id={item.id} title={item.title} onSaved={reload} readOnly={!!past} />
        {!nodeView && <Brief id={item.id} brief={item.description ?? ""} ended={ENDED.has(item.display_status ?? "")} readOnly={!!past} onSaved={reload} />}
        {!past && <DiffLine id={item.id} version={runVersion(item)} files={files} review={!reviewedBelow(item)} />}
      </div>
      {!past && (
        <>
          <Banner item={item} onRaise={raise} reload={reload} onTalk={talk} />
          {item.agent_sandbox_warning && <p className="item-warn" role="note">{item.agent_sandbox_warning}</p>}
          <StateCard item={item} files={files} reload={reload} onCancel={() => setCancelling(true)} onEscalate={talk} onDuplicate={duplicate} onOpenNode={openNode} />
          {cardError && <p className="item-error" role="alert">{cardError}</p>}
          <ComesAfterCard item={item} reload={reload} />
          <PausedCard item={item} reload={reload} />
          <QuestionCard item={item} compact={!!nodeView} reload={reload} onOpenThread={talk} />
        </>
      )}
      <Workspace key={live.id} item={live} version={version} reload={reload} />
    </div>
  );
}

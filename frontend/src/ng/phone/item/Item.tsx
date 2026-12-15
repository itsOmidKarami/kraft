import { useNow } from "../../useNow";
import { Navigate, useParams, useSearchParams } from "react-router-dom";
import { useEvents } from "../../item/useEvents";
import { useItem } from "../../item/useItem";
import { ItemMissing } from "../nav/NotFound";
import { ScreenHeader } from "../nav/ScreenHeader";
import { Doc } from "../doc/Doc";
import { Composer, isComposeKind } from "./Composer";
import { ItemScreen } from "./ItemScreen";
import { ChatScreen } from "./ChatScreen";

/** `/work-items/:id`: the item screen, or a composer (`?compose=`) or the agent chat (`?chat=1`) over it. */
export function Item() {
  const { id = "" } = useParams();
  const [params] = useSearchParams();
  const loaded = useItem(id);
  const version = loaded.state === "ready" ? loaded.version : "";
  const events = useEvents(id, version);
  const now = useNow();
  if (params.get("doc")) return <Doc id={params.get("doc")!} />;
  // A spec or plan attached at intake, read from Kraft's copy: before start nothing has indexed it.
  if (params.get("attached")) return <Doc url={`/work-items/${encodeURIComponent(id)}/attachments/${encodeURIComponent(params.get("attached")!)}`} />;
  if (loaded.state === "loading")
    return (
      <>
        <ScreenHeader />
        <div className="ph-content ph-skeleton" aria-busy="true"><span /><span /><span /></div>
      </>
    );
  if (loaded.state === "missing") return <ItemMissing />;
  const compose = params.get("compose");
  // The chat replaced the escalate composer: its old address goes there.
  if (compose === "escalate") return <Navigate to={`/work-items/${encodeURIComponent(id)}?chat=1`} replace />;
  if (params.get("chat") === "1") return <ChatScreen item={loaded.item} reload={loaded.reload} />;
  if (isComposeKind(compose)) return <Composer item={loaded.item} kind={compose} reload={loaded.reload} />;
  return <ItemScreen item={loaded.item} events={events} reload={loaded.reload} now={now} />;
}

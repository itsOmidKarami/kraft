import { useInRouterContext, useNavigate } from "react-router-dom";
import { shortId } from "../../format";
import { useStore } from "../../store";
import type { WorkItem } from "../../types";

/** The items whose agent is waiting on the person: the detail's chat once it has been read, else the list's state. */
const asking = (it: WorkItem) => (it.chat?.state ?? it.chat_state) === "asking";

/** One toast per item whose chat is `asking`, which stays until the ask is answered or runs out: no timer, no dismiss,
 *  and not counted against `MAX_TOASTS`, because the person is needed until they answer. It is not a `showToast` call
 *  (those go after a few seconds): it reads the store, so it goes when the state does. Mounted in both toasters, where
 *  `kind` picks their markup. Without a router there is nowhere to open the chat, so it shows nothing. */
export function AskToasts({ kind }: { kind: "desk" | "phone" }) {
  return useInRouterContext() ? <Toasts kind={kind} /> : null;
}

function Toasts({ kind }: { kind: "desk" | "phone" }) {
  const rows = useStore((s) => s.workItems);
  const navigate = useNavigate();
  const cls = kind === "phone" ? "ph-toast" : "toast";
  const act = kind === "phone" ? "ph-toast-action" : "toast-action";
  return (
    <>
      {Object.values(rows).filter(asking).map((it) => (
        <div key={it.id} className={`${cls} ${cls}-ask`}>
          <span>The agent is asking you · {it.title || it.bead_id || shortId(it.id)}</span>
          <button type="button" className={act} onClick={() => navigate(`/work-items/${encodeURIComponent(it.id)}?chat=1`)}>Open the chat</button>
        </div>
      ))}
    </>
  );
}

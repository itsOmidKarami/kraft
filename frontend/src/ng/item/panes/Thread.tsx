import { localTime } from "../../../format";
import type { ChatTurn } from "../../../types";
import { Button } from "../../ui/Button";

/** The escalation's Thread tab: the conversation is the chat column beside the graph, which picking the tab opens
 *  (`Workspace`); this stays in the pane meanwhile. */
export function ChatPointer({ onOpen }: { onOpen: () => void }) {
  return (
    <>
      <p className="item-muted">The escalation's thread is the chat with the agent, in its own column beside the chain.</p>
      <div className="item-actions"><Button onClick={onOpen}>Open the chat</Button></div>
    </>
  );
}

export const THREAD_LEFT_OUT = "Questions the agent put to you, costs and messages that never became a turn are not shown at a past moment: the log does not date them.";

/** The escalation's turns up to the moment, from the chat the item holds today. A turn is dated by its start (`at`), and one
 *  with no date is left out; its answer shows only when its session had ended in the frame (`ended`), else it is "not
 *  answered yet", never today's answer. Read-only: the live conversation is the chat column's, which a past moment has none of. */
export function PastThread({ turns, until, ended }: { turns: ChatTurn[]; until: number; ended: (sessionId: string) => boolean }) {
  const seen = turns.filter((t) => Date.parse(t.at) <= until);
  return (
    <>
      {seen.length === 0 ? <p className="item-muted">No turns yet at this moment.</p> : (
        <ol className="ip-thread">
          {seen.map((t) => (
            <li key={`${t.thread}-${t.turn}`}>
              <p className="ip-thread-who">{t.auto ? "Kraft" : "You"} · thread {t.thread} turn {t.turn} · {localTime(t.at)}</p>
              <p>{t.message}</p>
              {t.session_id == null ? null : ended(t.session_id) ? (t.answer ? <p className="ip-thread-answer">{t.answer}</p> : null) : <p className="item-muted">The agent had not answered yet.</p>}
            </li>
          ))}
        </ol>
      )}
      <p className="item-muted">{THREAD_LEFT_OUT}</p>
    </>
  );
}

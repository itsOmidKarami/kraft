import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import type { ChatAsk } from "../../types";
import { useModal } from "../../useModal";
import { Button } from "../ui/Button";
import { LinkButton } from "../ui/LinkButton";
import { answerable, countdown, decidedWord } from "./ask";
import type { Outcome } from "./Chat";

type Props = {
  ask: ChatAsk;
  now: number;
  /** This browser's id (`device.ts`): a decided card says whether it was this device that answered. */
  device: string;
  /** The phone: the arguments and the two answers are in a full-screen sheet, not in the conversation. */
  phone?: boolean;
  answer: (ask: ChatAsk, allow: boolean) => Promise<Outcome>;
  /** Read the chat again: a refused answer (the ask was decided meanwhile) shows the card as it stands. */
  reload: () => void;
};

/** A line for a screen reader, said once when a pending ask appears in the open chat (the toast steps aside there, so
 *  nothing else tells a reader that the agent is waiting). The polite region is on the page empty and gets its words
 *  after, which is what makes a reader speak them; it never holds the countdown, so no tick says it again. */
function useAnnounced(pending: boolean, line: string) {
  const [said, setSaid] = useState("");
  useEffect(() => { if (pending) setSaid(line); }, [pending]); // eslint-disable-line react-hooks/exhaustive-deps
  return said;
}

/** One tool call the agent asked to run. The headline is Kraft's resolved tool name and not the agent's own title,
 *  and the arguments are the exact text the answer is bound to, shown as plain text and never as markup. */
export function AskCard({ ask, now, device, phone, answer, reload }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sheet, setSheet] = useState(false);
  // `now` is this browser's clock: a skewed one reads the wrong time left, and a refused answer (409) reloads the real state.
  const open = answerable(ask, now);
  const tools = ask.tools.join(", ");
  const announced = useAnnounced(open, `The agent asks to use ${tools}`);
  const respond = async (allow: boolean) => {
    setBusy(true);
    setError(null);
    const r = await answer(ask, allow);
    // After a success the buttons stay off: the card is still pending until the reload brings the decided ask, and
    // a second click in that gap would send a second answer and be refused with a 409.
    if (!r.ok) { setBusy(false); setError(r.error); }
    else setSheet(false);
    // A refusal (409) means the ask was decided meanwhile: the reload shows the card as it stands, and says by whom.
    reload();
  };
  if (!open) {
    return (
      <article className="chat-ask is-decided" aria-label={`Request to use ${tools}`}>
        <p className="chat-ask-head"><span className="chat-ask-tool">{tools}</span> <span className="chat-ask-verdict">{decidedWord(ask, device, now)}</span></p>
        <pre className="chat-ask-input" tabIndex={0} aria-label="Arguments">{ask.input}</pre>
      </article>
    );
  }
  const buttons = (
    <div className="chat-acts">
      <Button variant="primary" disabled={busy} onClick={() => respond(true)}>Allow once</Button>
      <Button disabled={busy} onClick={() => respond(false)}>Deny</Button>
    </div>
  );
  return (
    <article className="chat-ask is-pending" aria-label={`Request to use ${tools}`}>
      <span className="board-visually-hidden" role="status">{announced}</span>
      <p className="chat-ask-head">The agent asks to use <span className="chat-ask-tool">{tools}</span><span className="chat-ask-time" aria-hidden="true">{countdown(ask.expires_at, now)} left</span></p>
      <p className="chat-line">{ask.why}</p>
      {phone ? (
        <div className="chat-acts"><Button variant="primary" onClick={() => setSheet(true)}>Review and answer</Button></div>
      ) : (
        <>
          <pre className="chat-ask-input" tabIndex={0} aria-label="Arguments">{ask.input}</pre>
          {buttons}
        </>
      )}
      {error && <p className="chat-error" role="alert">{error}</p>}
      {sheet && (
        <Sheet tools={tools} why={ask.why} left={countdown(ask.expires_at, now)} onClose={() => setSheet(false)}>
          <pre className="chat-ask-input is-full" tabIndex={0} aria-label="Arguments">{ask.input}</pre>
          {buttons}
          {error && <p className="chat-error" role="alert">{error}</p>}
        </Sheet>
      )}
    </article>
  );
}

/** The phone's sheet over the whole screen: Escape or Close leaves it, and the arguments have the room. */
function Sheet({ tools, why, left, onClose, children }: { tools: string; why: string; left: string; onClose: () => void; children: React.ReactNode }) {
  const ref = useModal<HTMLDivElement>(onClose);
  return createPortal(
    <div ref={ref} role="dialog" aria-modal="true" aria-label={`Request to use ${tools}`} tabIndex={-1} className="chat-sheet">
      <div className="chat-sheet-head">
        <p className="chat-ask-head">The agent asks to use <span className="chat-ask-tool">{tools}</span><span className="chat-ask-time" aria-hidden="true">{left} left</span></p>
        <LinkButton onClick={onClose}>Close</LinkButton>
      </div>
      <p className="chat-line">{why}</p>
      {children}
    </div>,
    document.body,
  );
}

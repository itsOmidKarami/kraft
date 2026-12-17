import type { ReactNode } from "react";

/** What a pane needs to read an attempt at a past moment: whether the page looks at one, whether the bar has settled (a
 *  drag loads nothing), and the sessions of the frame that carried on after it. */
export type Past = { looking?: boolean; settled?: boolean; wentOn?: ReadonlySet<string> };
export const WENT_ON = "This attempt carried on after this moment. Its Input, Output and Log are shown in full, as they are now.";
export const RUN_WENT_ON = "This run carried on after this moment. Its Log is shown in full, as it is now.";

/** A body that reads the attempt's own files or log: at a past moment it waits for the bar to settle, then says when the
 *  attempt went on, and shows the attempt whole. */
export function pastBody(p: Past, sessionId: string, body: ReactNode, line = WENT_ON): ReactNode {
  if (!p.looking) return body;
  if (p.settled === false) return <p role="status" className="item-muted">Loading…</p>;
  return <>{p.wentOn?.has(sessionId) && <p className="item-muted">{line}</p>}{body}</>;
}

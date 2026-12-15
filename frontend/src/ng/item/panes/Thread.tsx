import { Button } from "../../ui/Button";

/** The escalation task's Thread tab: the conversation itself is the chat column beside the graph, so the tab
 *  opens it. Selecting the tab opens it too (`Workspace`); this is what stays in the pane meanwhile. */
export function Thread({ onOpen }: { onOpen: () => void }) {
  return (
    <>
      <p className="item-muted">The escalation's thread is the chat with the agent, in its own column beside the chain.</p>
      <div className="item-actions"><Button onClick={onOpen}>Open the chat</Button></div>
    </>
  );
}

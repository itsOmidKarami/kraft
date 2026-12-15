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

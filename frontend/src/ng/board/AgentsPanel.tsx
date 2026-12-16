import { useState } from "react";
import { Link } from "react-router-dom";
import type { RoleRequest } from "../../types";
import { asking, harnessWords, KIND_WORDS } from "../agents/agentsWords";
import { RoleRequestDialog } from "../agents/RoleRequestDialog";
import { useAgents } from "../agents/useAgents";
import { Button } from "../ui/Button";
import "../agents/agents.css";

/** The board's line while an agent waits on a person for a role: each request, a Review button, and Settings › Agents. */
export function AgentsPanel() {
  const { requests, reload } = useAgents();
  const [open, setOpen] = useState<RoleRequest | null>(null);
  if (!requests.length) return null;
  return (
    <div className="ng-offline ng-offline-warn ng-offline-tall" role="status">
      <span className="ng-offline-mark" aria-hidden>!</span>
      <div className="ng-offline-text">
        <strong>{asking(requests.length)}</strong>
        <ul className="ag-panel-list">
          {requests.map((r) => (
            <li key={r.id}>
              <span><strong>{r.name}</strong> {harnessWords(r.harness)} · {KIND_WORDS[r.kind]}</span>
              <Button onClick={() => setOpen(r)} aria-label={`Review ${r.name}`}>Review</Button>
            </li>
          ))}
        </ul>
        <Link to="/settings/agents">Settings › Agents</Link>
      </div>
      {open && <RoleRequestDialog request={open} onClose={() => setOpen(null)} onDecided={reload} />}
    </div>
  );
}

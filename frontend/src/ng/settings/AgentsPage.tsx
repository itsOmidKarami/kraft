import { useState } from "react";
import { ago } from "../../format";
import type { Grant, RoleRequest } from "../../types";
import { revoke } from "../agents/actions";
import { ANY_SESSION, decidesWord, harnessWords, KIND_WORDS, SCOPE_WORDS } from "../agents/agentsWords";
import { RoleRequestDialog } from "../agents/RoleRequestDialog";
import { useAgents } from "../agents/useAgents";
import { detailOf } from "../http";
import { Badge } from "../ui/Badge";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Block } from "./parts";
import "../agents/agents.css";
import "./settings.css";

/** Settings › Agents: the role requests waiting on a person, and the grants made, each revocable. */
export function AgentsPage() {
  const { requests, grants, error, reload } = useAgents();
  const [open, setOpen] = useState<RoleRequest | null>(null);
  const [revoking, setRevoking] = useState<Grant | null>(null);
  const [revokeError, setRevokeError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const doRevoke = async (g: Grant) => {
    setBusy(true);
    const a = await revoke(g.id);
    setBusy(false);
    if (a.status !== 200) return setRevokeError(detailOf(a.body));
    setRevoking(null);
    reload();
  };
  return (
    <div className="ng-settings">
      <div className="set-page is-cards">
        <div className="set-title">
          <h1>Agents</h1>
          <p className="lede">Coding agents that asked Kraft for a role, and the roles you granted. An agent says which harness it is; Kraft can't check.</p>
        </div>
        {error && <p className="set-error" role="alert">{error}</p>}
        <Block id="set-ag-requests" title="Waiting for you" card aside={String(requests.length)}>
          {requests.length === 0 ? (
            <p className="set-hint">No agent is asking for a role.</p>
          ) : (
            <ul className="ag-panel-list" aria-label="Role requests">
              {requests.map((r) => (
                <li key={r.id}>
                  <span><strong>{r.name}</strong> {harnessWords(r.harness)} · {KIND_WORDS[r.kind]} · {ago(r.created_at)}</span>
                  <Button onClick={() => setOpen(r)} aria-label={`Review ${r.name}`}>Review</Button>
                </li>
              ))}
            </ul>
          )}
        </Block>
        <Block id="set-ag-grants" title="Grants" card aside={String(grants.length)}>
          {grants.length === 0 ? (
            <p className="set-hint">No grants.</p>
          ) : (
            <div className="set-wk-scroll">
              <table className="set-wk-table" aria-label="Grants">
                <thead>
                  <tr>
                    <th scope="col">Name</th>
                    <th scope="col">Harness</th>
                    <th scope="col">Session</th>
                    <th scope="col">Role</th>
                    <th scope="col">Gates</th>
                    <th scope="col">Scope</th>
                    <th scope="col" className="is-num">Uses</th>
                    <th scope="col"><span className="adr-sr">Actions</span></th>
                  </tr>
                </thead>
                <tbody>
                  {grants.map((g) => (
                    <tr key={g.id}>
                      <td className="set-mono">{g.name}</td>
                      <td className="is-dim">{harnessWords(g.harness)}</td>
                      <td className="set-mono is-dim">{g.session ?? ANY_SESSION}</td>
                      <td className="is-dim">{KIND_WORDS[g.kind]}, {decidesWord(g.decides)}{g.unsandboxed && <> <Badge tone="warn">unsandboxed</Badge></>}</td>
                      <td className="set-mono is-dim">{g.gates?.join(", ") ?? "—"}</td>
                      <td className="is-dim">{SCOPE_WORDS[g.scope]}</td>
                      <td className="is-num is-dim">{g.uses}</td>
                      <td className="is-act"><Button onClick={() => { setRevokeError(null); setRevoking(g); }} aria-label={`Revoke ${g.name}`}>Revoke</Button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Block>
        <p className="set-hint set-wk-note">
          The terminal does the same with <code className="set-mono">kraft agent</code>.
        </p>
      </div>
      {open && <RoleRequestDialog request={open} onClose={() => setOpen(null)} onDecided={reload} />}
      {revoking && (
        <Dialog
          title={`Revoke ${revoking.name}?`}
          onClose={() => setRevoking(null)}
          footer={
            <>
              <Button onClick={() => setRevoking(null)} disabled={busy}>Cancel</Button>
              <Button variant="danger" disabled={busy} onClick={() => void doRevoke(revoking)}>Revoke</Button>
            </>
          }
        >
          <p>Nothing goes to {revoking.name} under this grant from now on.</p>
          {revokeError && <p className="set-error" role="alert">{revokeError}</p>}
        </Dialog>
      )}
    </div>
  );
}

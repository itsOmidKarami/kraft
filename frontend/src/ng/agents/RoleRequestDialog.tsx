import { useState } from "react";
import type { RoleRequest } from "../../types";
import { detailOf } from "../http";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { approve, reject } from "./actions";
import { ApproveForm, defaultChoice } from "./ApproveForm";
import { useRoleRequest } from "./useAgents";

/** Approve or reject one role request, on a computer. A refusal's words stay inside the dialog. */
export function RoleRequestDialog({ request: listed, onClose, onDecided }: { request: RoleRequest; onClose: () => void; onDecided: () => void }) {
  const r = useRoleRequest(listed);
  const [choice, setChoice] = useState(() => defaultChoice(listed));
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const decide = async (call: () => ReturnType<typeof approve>) => {
    setBusy(true);
    const a = await call();
    setBusy(false);
    if (a.status !== 200) return setError(detailOf(a.body));
    onDecided();
    onClose();
  };
  return (
    <Dialog
      title={`Approve ${r.name}?`}
      onClose={onClose}
      dirty={busy}
      footer={
        <>
          <Button onClick={onClose} disabled={busy}>Cancel</Button>
          <Button variant="danger" disabled={busy} onClick={() => void decide(() => reject(r.id, note))}>Reject</Button>
          <Button variant="primary" disabled={busy} onClick={() => void decide(() => approve(r.id, choice))}>Approve</Button>
        </>
      }
    >
      <ApproveForm request={r} value={choice} onChange={setChoice} />
      <label className="field">
        <span className="field-label">Note for the agent, if you reject</span>
        <textarea className="ag-note" rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
      </label>
      {error && <p className="set-error" role="alert">{error}</p>}
    </Dialog>
  );
}

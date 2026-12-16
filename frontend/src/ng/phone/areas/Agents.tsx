import { useState } from "react";
import { ago } from "../../../format";
import type { Grant, RoleRequest } from "../../../types";
import { approve, reject, revoke } from "../../agents/actions";
import { ANY_SESSION, decidesWord, harnessWords, KIND_WORDS, SCOPE_WORDS } from "../../agents/agentsWords";
import { ApproveForm, defaultChoice, type ApproveChoice } from "../../agents/ApproveForm";
import { useAgents, useRoleRequest } from "../../agents/useAgents";
import { detailOf, type Answer } from "../../http";
import { Button } from "../../ui/Button";
import { showToast } from "../../ui/Toast";
import { ConfirmSheet, EditSheet, useSheet } from "../nav/Sheet";
import { AreaScreen } from "./AreaScreen";
import { Group, type RowSpec } from "./kit";

/** The approve sheet for one request: the shared form, read with its detail. */
function ApproveSheet({ request: listed, busy, error, onApprove, onReject, onClose }: { request: RoleRequest; busy: boolean; error: string | null; onApprove: (c: ApproveChoice) => void; onReject: () => void; onClose: () => void }) {
  const r = useRoleRequest(listed);
  const [choice, setChoice] = useState(() => defaultChoice(listed));
  return (
    <ConfirmSheet title={`Approve ${r.name}?`} busy={busy} error={error} confirm={{ label: "Approve", run: () => onApprove(choice) }} onClose={onClose}>
      <ApproveForm request={r} value={choice} onChange={setChoice} />
      <Button className="ph-btn" variant="danger" disabled={busy} onClick={onReject}>Reject…</Button>
    </ConfirmSheet>
  );
}

/** `/settings/agents`: the role requests waiting on you, each approved or rejected from a sheet, and the grants, each revocable. */
export function AgentsScreen() {
  const { requests, grants, error, reload } = useAgents();
  const sheet = useSheet();
  const [req, setReq] = useState<RoleRequest | null>(null);
  const [grant, setGrant] = useState<Grant | null>(null);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const run = async (call: Promise<Answer>, done: string) => {
    setBusy(true);
    const a = await call;
    setBusy(false);
    if (a.status !== 200) return setRefused(detailOf(a.body));
    sheet.close();
    showToast(done);
    reload();
  };
  const openSheet = (id: string) => {
    setRefused(null);
    sheet.open(id);
  };
  const reqRows = requests.map((r): RowSpec => ({ key: r.id, label: r.name, mono: true, value: KIND_WORDS[r.kind], sub: `${harnessWords(r.harness)} · ${ago(r.created_at)}`, onClick: () => { setReq(r); openSheet("approve"); } }));
  const grantRows = grants.map((g): RowSpec => ({
    key: g.id,
    label: g.name,
    mono: true,
    value: SCOPE_WORDS[g.scope],
    sub: `${harnessWords(g.harness)} · ${g.session ?? ANY_SESSION} · ${KIND_WORDS[g.kind]}, ${decidesWord(g.decides)}${g.gates ? ` · ${g.gates.join(", ")}` : ""} · ${g.uses} uses`,
    chips: g.unsandboxed ? [{ label: "unsandboxed", tone: "warn" }] : undefined,
    onClick: () => { setGrant(g); openSheet("revoke"); },
  }));
  return (
    <AreaScreen title="Agents" sub="Coding agents that asked Kraft for a role, and the roles you granted." yaml={false}>
      {error && <p className="ph-error" role="alert">{error}</p>}
      <Group title="Waiting for you" rows={reqRows} foot={requests.length ? undefined : "No agent is asking for a role."} />
      <Group title="Grants" rows={grantRows} foot={grants.length ? undefined : "No grants."} />
      {req && sheet.is("approve") && (
        <ApproveSheet request={req} busy={busy} error={refused} onApprove={(c) => void run(approve(req.id, c), `Approved ${req.name}.`)} onReject={() => { setRefused(null); sheet.swap("reject"); }} onClose={sheet.close} />
      )}
      {req && sheet.is("reject") && (
        <EditSheet title={`Reject ${req.name}?`} text="A note the agent reads, if you want to give one." multiline submitLabel="Reject" busy={busy} error={refused} onSubmit={(note) => void run(reject(req.id, note), `Rejected ${req.name}.`)} onClose={sheet.close} />
      )}
      {grant && sheet.is("revoke") && (
        <ConfirmSheet title={`Revoke ${grant.name}?`} text="Nothing goes to it under this grant from now on." busy={busy} error={refused} confirm={{ label: "Revoke", danger: true, run: () => void run(revoke(grant.id), `Revoked ${grant.name}.`) }} onClose={sheet.close} />
      )}
    </AreaScreen>
  );
}

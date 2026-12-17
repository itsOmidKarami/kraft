import { useId } from "react";
import type { RoleRequest, Scope } from "../../types";
import { COORDINATOR_WARNING, DECIDES_CANNOT, harnessWords, KIND_WORDS, OTHER_WORK, SANDBOX_WARNING, SCOPE_WORDS, WHO_WORDS } from "./agentsWords";
import "./agents.css";

export type ApproveChoice = { scope: Scope; who: "session" | "agent"; decides: boolean; gates: string[] };

/** The narrowest grant: once (a coordinator's narrowest scope), this session, advises, every gate asked. */
export const defaultChoice = (r: RoleRequest): ApproveChoice => ({ scope: r.kind === "coordinator" ? r.scopes[0] : "once", who: "session", decides: false, gates: r.gates ?? [] });

/** What a person grants of a role request. It narrows what the agent asked and never widens it: only the scopes
 *  the request allows, "decides" only when asked, and the asked gates can only be unticked. One form for the
 *  desktop dialog and the phone sheet. */
export function ApproveForm({ request: r, value, onChange }: { request: RoleRequest; value: ApproveChoice; onChange: (v: ApproveChoice) => void }) {
  const name = useId();
  const set = (p: Partial<ApproveChoice>) => onChange({ ...value, ...p });
  const unsandboxed = r.unsandboxed?.[value.scope] ?? [];
  return (
    <div className="ag-form">
      <p className="ag-who">
        <strong>{r.name}</strong> {harnessWords(r.harness)} and asks for the {KIND_WORDS[r.kind]} role{r.session ? <> in session <code>{r.session}</code></> : null}.
      </p>
      <blockquote className="ag-reason">{r.reason}</blockquote>
      {r.other_work && <p className="ag-warn" role="note">{OTHER_WORK}</p>}
      {r.kind === "coordinator" && <p className="ag-warn" role="note">{COORDINATOR_WARNING}</p>}
      <fieldset className="ag-set">
        <legend>Scope</legend>
        {r.scopes.map((s) => (
          <label key={s} className="ag-opt">
            <input type="radio" name={`${name}-scope`} value={s} checked={value.scope === s} onChange={() => set({ scope: s })} /> {SCOPE_WORDS[s]}
          </label>
        ))}
      </fieldset>
      {unsandboxed.length > 0 && <p className="ag-warn" role="note">{SANDBOX_WARNING(unsandboxed)}</p>}
      <fieldset className="ag-set">
        <legend>For</legend>
        {(["session", "agent"] as const).map((w) => (
          <label key={w} className="ag-opt">
            <input type="radio" name={`${name}-who`} value={w} checked={value.who === w} onChange={() => set({ who: w })} /> {WHO_WORDS[w]}
          </label>
        ))}
      </fieldset>
      {r.kind !== "coordinator" && (
        <label className="ag-opt">
          <input type="checkbox" checked={value.decides} disabled={!r.decides} onChange={(e) => set({ decides: e.target.checked })} /> Decides, not only advises
          {!r.decides && <span className="ag-hint"> (the agent didn't ask to decide)</span>}
        </label>
      )}
      {r.gates && r.gates.length > 0 && (
        <fieldset className="ag-set">
          <legend>Gates</legend>
          {r.gates.map((g) => {
            const m = r.gate_matches?.find((x) => x.pattern === g);
            return (
              <div key={g} className="ag-gate">
                <label className="ag-opt">
                  <input type="checkbox" checked={value.gates.includes(g)} onChange={() => set({ gates: value.gates.includes(g) ? value.gates.filter((x) => x !== g) : r.gates!.filter((x) => x === g || value.gates.includes(x)) })} /> <code>{g}</code>
                </label>
                {m && (
                  <ul className="ag-matches" aria-label={`${g} matches today`}>
                    {m.chains.length === 0 && <li className="ag-hint">matches no gate today</li>}
                    {m.chains.map((c) => (
                      <li key={`${c.chain}:${c.gate}`}>
                        <code>{c.chain}:{c.gate}</code>
                        {!c.decides_effective && <span className="ag-hint"> — {DECIDES_CANNOT(`${c.chain}:${c.gate}`)}</span>}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            );
          })}
        </fieldset>
      )}
    </div>
  );
}

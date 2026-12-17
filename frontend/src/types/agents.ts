/** `/api/agents` (`kraft.api.routes.agents`, `kraft.store.roles`): role requests and the grants a person made of them. */
export type RoleKind = "gate_review" | "questions" | "coordinator";
export type Scope = "once" | "item" | "repo" | "all";

export interface Grant {
  id: string;
  request_id: string;
  name: string;
  harness: string;
  session: string | null;
  kind: RoleKind;
  gates: string[] | null;
  scope: Scope;
  work_item_id: string | null;
  repo: string | null;
  decides: boolean;
  granted_at: string;
  revoked_at: string | null;
  uses: number;
  /** A repo the grant reaches runs unsandboxed. */
  unsandboxed: boolean;
}

/** What one gate pattern matches today, and whether a deciding agent can clear each gate. */
export interface GateMatch {
  pattern: string;
  chains: { chain: string; gate: string; decides_effective: boolean }[];
}

export interface RoleRequest {
  id: string;
  name: string;
  harness: string;
  session: string | null;
  kind: RoleKind;
  gates: string[] | null;
  repo: string | null;
  work_item_id: string | null;
  /** The agent's own words: plain text, never markup. */
  reason: string;
  /** The agent asked to decide, not only advise. */
  decides: boolean;
  status: "pending" | "approved" | "rejected" | "withdrawn";
  created_at: string;
  decided_at: string | null;
  note: string | null;
  grant: Grant | null;
  /** The scopes a person may grant, narrowest first. */
  scopes: Scope[];
  /** The detail route's only (`GET /agents/role-requests/{id}`). */
  gate_matches?: GateMatch[];
  /** Per scope, the repos it reaches that run unsandboxed; the detail route's only. */
  unsandboxed?: Partial<Record<Scope, string[]>>;
  /** The asking session has made Kraft calls that aren't a role's own; the detail route's only. */
  other_work?: boolean;
}

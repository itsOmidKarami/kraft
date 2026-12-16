import type { Grant, RoleRequest } from "../../types";

/** A pending gate_review request as `GET /agents/role-requests/{id}` answers it; not a test file itself. */
export const roleRequest = (over: Partial<RoleRequest> = {}): RoleRequest => ({
  id: "rr_000000000001", name: "reviewer", harness: "claude-code", session: "s-1", kind: "gate_review", gates: ["default:plan_approval", "*:spec_approval"],
  repo: "/code/kraft", work_item_id: null, reason: "I review plans for this repo.", decides: true, status: "pending", created_at: "2026-12-15T09:00:00Z",
  decided_at: null, note: null, grant: null, scopes: ["once", "repo"],
  gate_matches: [
    { pattern: "default:plan_approval", chains: [{ chain: "default", gate: "plan_approval", decides_effective: false }] },
    { pattern: "*:spec_approval", chains: [{ chain: "default", gate: "spec_approval", decides_effective: true }, { chain: "quick-task", gate: "spec_approval", decides_effective: true }] },
  ],
  unsandboxed: { once: [], repo: [] },
  ...over,
});

export const grant = (over: Partial<Grant> = {}): Grant => ({
  id: "gr_000000000001", request_id: "rr_000000000001", name: "reviewer", harness: "claude-code", session: "s-1", kind: "gate_review", gates: ["default:plan_approval"],
  scope: "repo", work_item_id: null, repo: "/code/kraft", decides: false, granted_at: "2026-12-15T09:05:00Z", revoked_at: null, uses: 3, unsandboxed: false, ...over,
});

import type { KraftEvent } from "../../types";

export type ReviewKind = "approve" | "reject" | "ready" | "undecided";

/** Each outcome's word and tone, the same in every view. Never "passed": the item page already says that of an agent clearing a gate. */
export const OUTCOME: Record<ReviewKind, { word: string; tone: "green" | "red" | "amber" }> = {
  approve: { word: "approve", tone: "green" },
  reject: { word: "reject", tone: "red" },
  ready: { word: "ready for you", tone: "green" },
  undecided: { word: "could not decide", tone: "amber" },
};

/** The agent reviewer's latest outcome at a gate since it was last requested, from its own events (never invented): an older round's verdict does not hide this one's.
 *  `by` names an outside agent's recommendation under its grant, null for Kraft's own reviewer. */
export function reviewOutcome(events: KraftEvent[], gate: string): { kind: ReviewKind; note: string; by: string | null } | null {
  for (let i = events.length - 1; i >= 0; i--) {
    const e = events[i];
    if ((e.payload.gate ?? e.node_id) !== gate) continue;
    if (e.type === "gate_requested") return null;
    // Kraft's own reviewer: `by: agent` with no outside `agent`.
    if ((e.type === "gate_approved" || e.type === "gate_rejected") && e.payload.by === "agent" && !e.payload.agent)
      return { kind: e.type === "gate_approved" ? "approve" : "reject", note: String(e.payload.note ?? e.payload.reason ?? e.payload.summary ?? "").trim(), by: null };
    if (e.type === "gate_auto_review_skipped" && (e.payload.reason === "passed" || e.payload.reason === "undecided"))
      return { kind: e.payload.reason === "passed" ? "ready" : "undecided", note: String(e.payload.note ?? "").trim(), by: agentName(e.payload.agent) };
  }
  return null;
}

const agentName = (agent: unknown): string | null =>
  agent && typeof agent === "object" && typeof (agent as { name?: unknown }).name === "string" ? (agent as { name: string }).name : null;

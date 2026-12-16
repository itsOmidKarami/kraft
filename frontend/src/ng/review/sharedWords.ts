import type { AgentRecord, ThreadLabel } from "../../types";

/** Wording that the desktop and phone trees both show: one source, imported by each. */
export const LINES_COMMENTED_ON = "Lines commented on";
export const ON_THE_WHOLE_CHANGE = "On the whole change";

/** A thread's label as a count line says it: lowercase, hyphenated. Not `LABELS` (the composer's "Must fix") nor `TAG`
 *  (the tag's "MUST FIX"), both in `review/Thread.tsx`: those are other places' words on purpose. */
export const LABEL_WORD: Record<ThreadLabel, string> = { must_fix: "must-fix", question: "question", nit: "nit" };

/** A harness slug in words: "claude-code" is Claude Code, any other slug title-cased. */
export const harnessName = (slug: string): string => (slug === "claude-code" ? "Claude Code" : slug.split("-").map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(" "));

/** A recorded agent, in `kraft.identity.describe`'s words: it says who it is, and Kraft can't check. */
export function agentWho(a: AgentRecord): string {
  const harness = harnessName(a.harness);
  return a.name ? `${a.name} (says it is ${harness})` : `an assistant that says it is ${harness}`;
}

/** " by <who>" for an event whose payload names an agent, else "". */
export function byAgent(p: Record<string, unknown>): string {
  const a = p.agent;
  return a && typeof a === "object" && typeof (a as AgentRecord).harness === "string" ? ` by ${agentWho(a as AgentRecord)}` : "";
}

import { plural } from "../../format";
import type { RoleKind, Scope } from "../../types";
import { harnessName } from "../review/sharedWords";

/** Wording the approval form, the board panel, Settings › Agents and the phone screen share. */
export const KIND_WORDS: Record<RoleKind, string> = { gate_review: "gate review", questions: "questions", coordinator: "coordinator" };
export const SCOPE_WORDS: Record<Scope, string> = { once: "once", item: "this work item", repo: "this repo", all: "every repo" };
export const WHO_WORDS = { session: "this session only", agent: "this agent, in any session" } as const;

/** The harness as the agent says it, which Kraft can't check. */
export const harnessWords = (slug: string): string => `says it is ${harnessName(slug)}`;
export const asking = (n: number): string => `${plural(n, "agent")} ${n === 1 ? "asks" : "ask"} for a role`;
export const DECIDES_CANNOT = (gate: string): string => `${gate} is checks_first: a deciding agent only recommends there`;
export const SANDBOX_WARNING = (repos: string[]): string => `This scope reaches repos that run unsandboxed: ${repos.join(", ")}.`;
export const COORDINATOR_WARNING = "This session acts as you through Kraft: it may file, steer and decide.";
export const ANY_SESSION = "any session";
export const decidesWord = (decides: boolean): string => (decides ? "decides" : "advises");

/** A session that also makes Kraft calls no role needs: its asks share a context with other work (edge case 8). */
export const OTHER_WORK = "This session also does other work.";

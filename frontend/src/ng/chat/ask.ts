import type { ChatAsk } from "../../types";

/** Whether a card still takes an answer: the server says `pending`, and its time has not run out. A pending ask
 *  past its time reads as expired, as the server reads it. */
export const answerable = (a: ChatAsk, now: number) => a.state === "pending" && Date.parse(a.expires_at) > now;

/** What a pending card has left, `4:32`: whole seconds, never below `0:00`. */
export function countdown(expiresAt: string, now: number): string {
  const left = Math.max(0, Math.ceil((Date.parse(expiresAt) - now) / 1000));
  return `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
}

/** How a card that is no longer asking reads: who decided it, and where. `device` is this browser's id. The words
 *  for a decision nobody made say why, and an ask that ran out of time says what to do about it. */
export function decidedWord(a: ChatAsk, device: string, now: number): string {
  if (a.state === "pending") return answerable(a, now) ? "" : "Refused: nobody answered. Reply to ask again.";
  const where = a.device == null ? "" : a.device === device ? " by this device" : " by another device";
  switch (a.decided_by) {
    case "person": return a.state === "allowed" ? `Allowed once${where}` : `Denied${where}`;
    case "timeout": return "Refused: nobody answered. Reply to ask again.";
    case "restart": return "Refused: Kraft restarted";
    case "stop": return "Stopped by you";
    case "turn": return "Refused: the turn ended";
    case "withdrawn": return "The agent withdrew the request";
    case "lost": return "Refused: Kraft could not reach the agent";
    case "policy": return "Refused by the policy";
    default: return a.state === "allowed" ? "Allowed once" : "Refused";
  }
}

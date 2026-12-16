import { jsonBody, request } from "../http";
import type { ApproveChoice } from "./ApproveForm";

/** The writes `/api/agents` takes; each answers `{status, body}`, a refusal's words in `detailOf(body)`. */
const at = (rid: string) => `/agents/role-requests/${encodeURIComponent(rid)}`;
export const approve = (rid: string, choice: ApproveChoice) => request(`${at(rid)}/approve`, jsonBody("POST", choice));
export const reject = (rid: string, note: string) => request(`${at(rid)}/reject`, jsonBody("POST", note.trim() ? { note: note.trim() } : {}));
export const revoke = (gid: string) => request(`/agents/grants/${encodeURIComponent(gid)}/revoke`, jsonBody("POST"));

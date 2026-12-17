import type { Frame, Timeline } from "./timeline";
import type { ItemDetail } from "./useItem";

/** Test data, not a test file: the fields of a real `GET /work-items/{id}`
 *  answer the item page's Config rows read, for a `default`-chain item filed
 *  and not started, after
 *  `PATCH {"policy": {"total_time_cap_minutes": 300, "budget_usd": 1.5, "paths": {"plan.main.author": {"time_cap_minutes": 20}, "verification": {"max_attempts": 5}}}, "agent_overrides": {"model": "opus"}, "node_overrides": {"verification": {"effort": "low"}}}`
 *  on a dev instance. Taken as the API sent it: a fixture written by hand
 *  once let a JSON-text `agent_overrides` pass for an object. */
export const API_ITEM = {
  "current_node_id": null,
  "display_status": "paused",
  "agent_overrides": {
    "model": "opus"
  },
  "node_overrides": {
    "verification": {
      "effort": "low"
    }
  },
  "policy_override": {
    "budget_usd": 1.5,
    "total_time_cap_minutes": 300,
    "paths": {
      "plan.main.author": {
        "time_cap_minutes": 20
      },
      "verification": {
        "max_attempts": 5
      }
    }
  },
  "materialized_chain": "{\"chain\":{\"id\":\"default\",\"description\":null,\"nodes\":[{\"tasks\":[{\"id\":\"author\",\"scope\":\"once\",\"steering\":[\"project-standards\"],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"icon\":null,\"kind\":\"agent\",\"harness\":\"claude\",\"prompt\":\"Produce the work item's specification.\",\"skill\":\"kraft:spec\",\"produces\":\"spec\",\"profile\":null,\"model\":null,\"effort\":null,\"inputs\":[],\"fallback\":null}],\"steps\":null,\"id\":\"spec\",\"kind\":\"exec\",\"on_failure\":null,\"fix_loop\":null,\"escalation\":null,\"on_base_changed\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null},{\"id\":\"spec_approval\",\"kind\":\"gate\",\"message\":\"Review and approve the specification.\",\"artifact\":\"spec\",\"artifact_required\":false,\"reject_to\":\"spec\",\"timeout\":null,\"auto_review\":null,\"chain_finalized\":false,\"policy\":null,\"skippable\":true},{\"tasks\":[{\"id\":\"author\",\"scope\":\"once\",\"steering\":[],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"icon\":null,\"kind\":\"agent\",\"harness\":\"claude\",\"prompt\":\"Produce an executable implementation plan from the approved spec.\",\"skill\":\"kraft:plan\",\"produces\":\"plan\",\"profile\":null,\"model\":null,\"effort\":null,\"inputs\":[],\"fallback\":null}],\"steps\":null,\"id\":\"plan\",\"kind\":\"exec\",\"on_failure\":null,\"fix_loop\":null,\"escalation\":null,\"on_base_changed\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null},{\"id\":\"plan_approval\",\"kind\":\"gate\",\"message\":\"Review and approve the implementation plan.\",\"artifact\":\"plan\",\"artifact_required\":false,\"reject_to\":\"plan\",\"timeout\":null,\"auto_review\":null,\"chain_finalized\":false,\"policy\":null,\"skippable\":true},{\"tasks\":[{\"id\":\"revise\",\"scope\":\"once\",\"steering\":[],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"icon\":null,\"kind\":\"agent\",\"harness\":\"claude\",\"prompt\":\"Decide whether the rest of this chain still fits the approved spec and plan, and propose the smallest change set if it does not.\",\"skill\":\"kraft:chain-review\",\"produces\":\"chain_revision\",\"profile\":null,\"model\":null,\"effort\":null,\"inputs\":[],\"fallback\":null}],\"steps\":null,\"id\":\"chain_revision\",\"kind\":\"exec\",\"on_failure\":null,\"fix_loop\":null,\"escalation\":null,\"on_base_changed\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null},{\"id\":\"chain_revision_approval\",\"kind\":\"gate\",\"message\":\"Review the proposed change to the rest of this chain.\",\"artifact\":\"chain_revision\",\"artifact_required\":false,\"reject_to\":\"chain_revision\",\"timeout\":null,\"auto_review\":null,\"chain_finalized\":false,\"policy\":null,\"skippable\":true},{\"tasks\":[{\"id\":\"implement\",\"scope\":\"once\",\"steering\":[],\"on_failure\":null,\"policy\":{\"allowed_harnesses\":null,\"token_budget\":null,\"budget_usd\":null,\"allowed_tools\":null,\"deny_tools\":null,\"grants\":null,\"sandbox\":null,\"time_cap_minutes\":120,\"total_time_cap_minutes\":null},\"skippable\":true,\"icon\":null,\"kind\":\"agent\",\"harness\":\"claude\",\"prompt\":\"Implement the approved plan.\",\"skill\":null,\"produces\":null,\"profile\":\"strong\",\"model\":null,\"effort\":null,\"inputs\":[],\"fallback\":null}],\"steps\":null,\"id\":\"implementation\",\"kind\":\"exec\",\"on_failure\":null,\"fix_loop\":null,\"escalation\":null,\"on_base_changed\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null},{\"tasks\":null,\"steps\":[{\"id\":\"tests\",\"tasks\":[{\"id\":\"test_changed_scopes\",\"scope\":\"each_repository\",\"steering\":[],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"icon\":null,\"kind\":\"builtin\",\"ref\":\"kraft.verify_changed_test_scopes\",\"execution\":\"sequential\"}],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null},{\"id\":\"review\",\"tasks\":[{\"id\":\"code_review\",\"scope\":\"once\",\"steering\":[],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"icon\":null,\"kind\":\"agent\",\"harness\":\"claude\",\"prompt\":\"Review this work item's change for defects its passing tests do not catch.\",\"skill\":\"kraft:code-review\",\"produces\":null,\"profile\":null,\"model\":null,\"effort\":null,\"inputs\":[\"review_package\",\"carried_findings\",\"previous_review\"],\"fallback\":null}],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null}],\"id\":\"verification\",\"kind\":\"exec\",\"on_failure\":null,\"fix_loop\":{\"tasks\":[{\"id\":\"repair\",\"scope\":\"once\",\"steering\":[],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"icon\":null,\"kind\":\"agent\",\"harness\":\"claude\",\"prompt\":\"Fix the failing tests and the review findings this node's verification reported.\",\"skill\":null,\"produces\":null,\"profile\":\"strong\",\"model\":null,\"effort\":null,\"inputs\":[],\"fallback\":null}],\"steps\":null,\"judge\":{\"id\":\"judge\",\"scope\":\"once\",\"steering\":[],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"icon\":null,\"kind\":\"agent\",\"harness\":\"claude\",\"prompt\":\"Decide whether another repair attempt is justified.\",\"skill\":\"kraft:fix-loop-judge\",\"produces\":null,\"profile\":\"strong\",\"model\":null,\"effort\":null,\"inputs\":[\"review_package\"],\"fallback\":null},\"max_attempts\":2},\"escalation\":null,\"on_base_changed\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null},{\"tasks\":[{\"id\":\"author\",\"scope\":\"once\",\"steering\":[],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"icon\":null,\"kind\":\"agent\",\"harness\":\"claude\",\"prompt\":\"Write the work brief a human reads before approving the draft merge request.\",\"skill\":\"kraft:work-brief\",\"produces\":\"work_brief\",\"profile\":null,\"model\":null,\"effort\":null,\"inputs\":[],\"fallback\":null}],\"steps\":null,\"id\":\"work_brief\",\"kind\":\"exec\",\"on_failure\":null,\"fix_loop\":null,\"escalation\":null,\"on_base_changed\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null},{\"id\":\"local_review\",\"kind\":\"gate\",\"message\":\"Approve creating a draft merge request.\",\"artifact\":\"work_brief\",\"artifact_required\":false,\"reject_to\":\"implementation\",\"timeout\":null,\"auto_review\":null,\"chain_finalized\":false,\"policy\":null,\"skippable\":true},{\"tasks\":[{\"id\":\"author\",\"scope\":\"once\",\"steering\":[],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"icon\":null,\"kind\":\"agent\",\"harness\":\"claude\",\"prompt\":\"Write the merge request's title, labels, reviewers and description, following this repository's own rules for them.\",\"skill\":\"kraft:mr-metadata\",\"produces\":\"mr_meta\",\"profile\":null,\"model\":null,\"effort\":null,\"inputs\":[],\"fallback\":null}],\"steps\":null,\"id\":\"describe_merge_request\",\"kind\":\"exec\",\"on_failure\":null,\"fix_loop\":null,\"escalation\":null,\"on_base_changed\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null},{\"tasks\":null,\"steps\":[{\"id\":\"rebase\",\"tasks\":[{\"id\":\"rebase\",\"scope\":\"once\",\"steering\":[],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"icon\":null,\"kind\":\"builtin\",\"ref\":\"kraft.mr_rebase\",\"execution\":\"sequential\"}],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null},{\"id\":\"open\",\"tasks\":[{\"id\":\"open\",\"scope\":\"each_repository\",\"steering\":[],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"icon\":null,\"kind\":\"forge\",\"target\":\"mr.open_draft\",\"wait\":null}],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null}],\"id\":\"draft_merge_request\",\"kind\":\"exec\",\"on_failure\":null,\"fix_loop\":null,\"escalation\":null,\"on_base_changed\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null},{\"tasks\":null,\"steps\":[{\"id\":\"ci\",\"tasks\":[{\"id\":\"await_ci\",\"scope\":\"each_repository\",\"steering\":[],\"on_failure\":null,\"policy\":{\"allowed_harnesses\":null,\"token_budget\":null,\"budget_usd\":null,\"allowed_tools\":null,\"deny_tools\":null,\"grants\":null,\"sandbox\":null,\"time_cap_minutes\":null,\"total_time_cap_minutes\":90},\"skippable\":true,\"icon\":null,\"kind\":\"forge\",\"target\":\"mr.ci\",\"wait\":{\"polling\":{\"initial_interval\":\"30s\",\"max_interval\":\"5m\"}}}],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null},{\"id\":\"automated_review\",\"tasks\":[{\"id\":\"await_review\",\"scope\":\"each_repository\",\"steering\":[],\"on_failure\":null,\"policy\":{\"allowed_harnesses\":null,\"token_budget\":null,\"budget_usd\":null,\"allowed_tools\":null,\"deny_tools\":null,\"grants\":null,\"sandbox\":null,\"time_cap_minutes\":null,\"total_time_cap_minutes\":30},\"skippable\":true,\"icon\":null,\"kind\":\"forge\",\"target\":\"mr.automated_review\",\"wait\":{\"polling\":{\"initial_interval\":\"30s\",\"max_interval\":\"5m\"}}}],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null}],\"id\":\"merge_request_feedback\",\"kind\":\"exec\",\"on_failure\":{\"tasks\":null,\"steps\":[{\"id\":\"repair\",\"tasks\":[{\"id\":\"repair_feedback\",\"scope\":\"once\",\"steering\":[],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"icon\":null,\"kind\":\"agent\",\"harness\":\"claude\",\"prompt\":\"Repair what fails the merge request's checks from outside the code, such as a missing or wrong label. A code failure is the fix loop's, which runs after you.\",\"skill\":\"kraft:mr-metadata-repair\",\"produces\":null,\"profile\":\"strong\",\"model\":null,\"effort\":null,\"inputs\":[],\"fallback\":null}],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null},{\"id\":\"sync\",\"tasks\":[{\"id\":\"sync_mr\",\"scope\":\"each_repository\",\"steering\":[],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"icon\":null,\"kind\":\"forge\",\"target\":\"mr.sync\",\"wait\":null}],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null}]},\"fix_loop\":{\"tasks\":null,\"steps\":[{\"id\":\"repair\",\"tasks\":[{\"id\":\"repair\",\"scope\":\"once\",\"steering\":[],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"icon\":null,\"kind\":\"agent\",\"harness\":\"claude\",\"prompt\":\"Resolve the current CI failures and actionable merge-request feedback.\",\"skill\":null,\"produces\":null,\"profile\":\"strong\",\"model\":null,\"effort\":null,\"inputs\":[],\"fallback\":null}],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null},{\"id\":\"sync\",\"tasks\":[{\"id\":\"sync\",\"scope\":\"each_repository\",\"steering\":[],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"icon\":null,\"kind\":\"forge\",\"target\":\"mr.sync\",\"wait\":null}],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null}],\"judge\":{\"id\":\"judge\",\"scope\":\"once\",\"steering\":[],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"icon\":null,\"kind\":\"agent\",\"harness\":\"claude\",\"prompt\":\"Decide whether another repair attempt is justified.\",\"skill\":\"kraft:fix-loop-judge\",\"produces\":null,\"profile\":\"strong\",\"model\":null,\"effort\":null,\"inputs\":[\"review_package\"],\"fallback\":null},\"max_attempts\":3},\"escalation\":null,\"on_base_changed\":{\"restart_from\":\"verification\",\"on_conflict\":null},\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null},{\"tasks\":[{\"id\":\"author\",\"scope\":\"once\",\"steering\":[],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"icon\":null,\"kind\":\"agent\",\"harness\":\"claude\",\"prompt\":\"Write the work-item summary and review brief.\",\"skill\":\"kraft:review-brief\",\"produces\":\"review_brief\",\"profile\":null,\"model\":null,\"effort\":null,\"inputs\":[],\"fallback\":null}],\"steps\":null,\"id\":\"work_item_summary\",\"kind\":\"exec\",\"on_failure\":null,\"fix_loop\":null,\"escalation\":null,\"on_base_changed\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null},{\"id\":\"final_review\",\"kind\":\"gate\",\"message\":\"Review the complete work item and merge-request summary.\",\"artifact\":\"review_brief\",\"artifact_required\":false,\"reject_to\":\"implementation\",\"timeout\":null,\"auto_review\":null,\"chain_finalized\":true,\"policy\":null,\"skippable\":true},{\"tasks\":[{\"id\":\"ready\",\"scope\":\"each_repository\",\"steering\":[],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"icon\":null,\"kind\":\"forge\",\"target\":\"mr.mark_ready\",\"wait\":null}],\"steps\":null,\"id\":\"mark_ready\",\"kind\":\"exec\",\"on_failure\":null,\"fix_loop\":null,\"escalation\":null,\"on_base_changed\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null},{\"tasks\":[{\"id\":\"await\",\"scope\":\"each_repository\",\"steering\":[],\"on_failure\":null,\"policy\":{\"allowed_harnesses\":null,\"token_budget\":null,\"budget_usd\":null,\"allowed_tools\":null,\"deny_tools\":null,\"grants\":null,\"sandbox\":null,\"time_cap_minutes\":null,\"total_time_cap_minutes\":10080},\"skippable\":true,\"icon\":null,\"kind\":\"forge\",\"target\":\"mr.external_approval\",\"wait\":{\"polling\":{\"initial_interval\":\"5m\",\"max_interval\":\"1h\"}}}],\"steps\":null,\"id\":\"external_approval\",\"kind\":\"exec\",\"on_failure\":null,\"fix_loop\":null,\"escalation\":null,\"on_base_changed\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null},{\"tasks\":[{\"id\":\"merge\",\"scope\":\"each_repository\",\"steering\":[],\"on_failure\":null,\"policy\":null,\"skippable\":true,\"icon\":null,\"kind\":\"forge\",\"target\":\"mr.merge\",\"wait\":null}],\"steps\":null,\"id\":\"merge\",\"kind\":\"exec\",\"on_failure\":null,\"fix_loop\":null,\"escalation\":null,\"on_base_changed\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null},{\"tasks\":[{\"id\":\"await\",\"scope\":\"each_repository\",\"steering\":[],\"on_failure\":null,\"policy\":{\"allowed_harnesses\":null,\"token_budget\":null,\"budget_usd\":null,\"allowed_tools\":null,\"deny_tools\":null,\"grants\":null,\"sandbox\":null,\"time_cap_minutes\":null,\"total_time_cap_minutes\":90},\"skippable\":true,\"icon\":null,\"kind\":\"forge\",\"target\":\"mr.post_merge_ci\",\"wait\":{\"polling\":{\"initial_interval\":\"30s\",\"max_interval\":\"5m\"}}}],\"steps\":null,\"id\":\"post_merge_ci\",\"kind\":\"exec\",\"on_failure\":null,\"fix_loop\":null,\"escalation\":null,\"on_base_changed\":null,\"policy\":null,\"skippable\":true,\"read_only\":false,\"icon\":null}],\"policy\":null},\"target\":{\"kind\":\"repository\",\"repository\":\"target\",\"workspace\":null,\"root\":null,\"members\":[],\"mounts\":{},\"include_root\":false,\"root_pointer_policy\":\"ignore\",\"base_branch\":null},\"policy\":{\"timeout_minutes\":null,\"max_attempts\":null,\"allowed_harnesses\":null,\"token_budget\":null,\"allowed_tools\":null,\"maxima\":{\"work_item\":{\"time_cap_minutes\":null,\"total_time_cap_minutes\":null,\"token_budget\":null,\"budget_usd\":null},\"nodes\":{\"time_cap_minutes\":null,\"total_time_cap_minutes\":null,\"token_budget\":null,\"budget_usd\":null},\"steps\":{\"time_cap_minutes\":null,\"total_time_cap_minutes\":null,\"token_budget\":null,\"budget_usd\":null},\"tasks\":{\"time_cap_minutes\":null,\"total_time_cap_minutes\":null,\"token_budget\":null,\"budget_usd\":null},\"allowed_tools\":null,\"allowed_harnesses\":null,\"timeout_minutes\":null,\"max_attempts\":null},\"budget_usd\":null,\"deny_tools\":[],\"grants\":[],\"sandbox\":null,\"time_cap_minutes\":null,\"total_time_cap_minutes\":null,\"cap_defaults\":{\"work_item\":{\"time_cap_minutes\":null,\"total_time_cap_minutes\":null,\"token_budget\":null,\"budget_usd\":null},\"nodes\":{\"time_cap_minutes\":null,\"total_time_cap_minutes\":null,\"token_budget\":null,\"budget_usd\":null},\"steps\":{\"time_cap_minutes\":null,\"total_time_cap_minutes\":null,\"token_budget\":null,\"budget_usd\":null},\"tasks\":{\"time_cap_minutes\":null,\"total_time_cap_minutes\":null,\"token_budget\":null,\"budget_usd\":null}},\"escalation_harness\":\"claude\",\"escalation_grants\":[\"git-commit\",\"git-rebase\",\"git-push\"]},\"steering\":{\"project-standards\":\"Keep changes focused. Run the relevant checks before finishing.\\n\"},\"repository_steering\":{}}"
} as unknown as Partial<ItemDetail>;

/** What the server resolves for those paths on that item
 *  (`MaterializedChain.policy_at`, the item's own policy applied), and the
 *  fix-loop attempts `walk._item_cap` gives `verification`. */
export const SERVER_CAPS: Record<string, Record<string, number | null>> = {
  "plan.main.author": {
    "time_cap_minutes": 20,
    "total_time_cap_minutes": 300,
    "budget_usd": 1.5,
    "token_budget": null
  },
  "implementation.main.implement": {
    "time_cap_minutes": 120,
    "total_time_cap_minutes": 300,
    "budget_usd": 1.5,
    "token_budget": null
  },
  "verification": {
    "time_cap_minutes": null,
    "total_time_cap_minutes": 300,
    "budget_usd": 1.5,
    "token_budget": null
  },
  "verification.tests.test_changed_scopes": {
    "time_cap_minutes": null,
    "total_time_cap_minutes": 300,
    "budget_usd": 1.5,
    "token_budget": null
  }
};
export const SERVER_ATTEMPTS = { verification: 5 };

/** A timeline as the server answers it (`GET /work-items/{id}/timeline`), for the Playwright contract suite and the demo,
 *  which have no server. Typed against `./timeline`, so `tsc` holds it to the shape; no vitest import, so they can load it.
 *  Ten frames over 10½ hours ending at `now` (the first with every key, the rest only the keys that changed, as the server
 *  sends them): a long visit with an inner mark and a quiet piece, a pause that folds, a gate that waited for you, a
 *  send-back, a retry and a visit still open. It ends at `now` and not at a fixed date, so an open visit is not stretched
 *  across the weeks between a date written here and the clock the page runs on. `nodes` are the item's own exec nodes. */
export function richTimeline(now: number, chain: { template_id: string; nodes: { id: string; kind?: string }[] }, nodes: string[] = chain.nodes.filter((n) => n.kind !== "gate").map((n) => n.id)): Timeline {
  const t0 = Math.floor(now / 60_000) * 60_000 - 630 * 60_000;
  const at = (min: number) => new Date(t0 + min * 60_000).toISOString();
  const spanOf = (a: number, b: number | null, sa: number, sb: number | null) => ({ start: at(a), end: b == null ? null : at(b), start_seq: sa, end_seq: sb, start_index: sa, end_index: sb });
  const [plan, work, check] = [nodes[0] ?? "plan", nodes[1] ?? nodes[0] ?? "plan", nodes[2] ?? nodes[1] ?? nodes[0] ?? "plan"];
  const sess = (status: string) => ({ id: "s1", node_id: work, hook_point: `${work}.work.code`, round: 1, attempt: 1, status, pass: 1, skipped: false });
  const frameOf = (seq: number, min: number, type: string, over: Partial<Frame> = {}): Frame => ({
    seq, index: seq, at: at(min), type, status: "active", stop_kind: null, current_node_id: work, active_node_id: work, retry_at: null, archived_at: null,
    takeover: null, paused_by_parent: false, queued: null, display_status: "running", stop: null, pending_gate: null,
    summary: { nodes_done: 0, nodes_total: nodes.length, gates_passed: 0, step: null }, ...over,
  });
  const frames: Frame[] = [
    frameOf(1, 0, "node_started", { current_node_id: plan, active_node_id: plan, gate_rounds: {}, node_passes: {}, skipped_paths: [], worker_sessions: [], chain, node_overrides: {}, policy_override: null, agent_overrides: null }),
    frameOf(2, 20, "node_started"),
    frameOf(3, 30, "worker_session_started", { worker_sessions: [sess("running")] }),
    frameOf(4, 120, "paused", { status: "paused", display_status: "paused", worker_sessions: [sess("done")] }),
    frameOf(5, 510, "resumed", { current_node_id: check, active_node_id: check }),
    frameOf(6, 540, "gate_opened", { status: "needs_human", display_status: "needs_you", pending_gate: `${check}_gate` }),
    frameOf(7, 550, "node_started"),
    frameOf(8, 560, "retried"),
    frameOf(9, 600, "node_started", { current_node_id: check, active_node_id: check }),
    frameOf(10, 625, "worker_session_started", { worker_sessions: [{ ...sess("running"), id: "s2", node_id: check, hook_point: `${check}.checks.lint` }] }),
  ];
  const seg = (kind: "working" | "you", a: number, b: number | null, sa: number, sb: number | null) => ({ kind, ...spanOf(a, b, sa, sb) });
  return {
    last_seq: 10, events_total: 10, children_events_total: 0,
    visits: [
      { node_id: plan, number: 1, of: 1, send_back: false, open: false, ...spanOf(0, 20, 1, 2), segments: [seg("working", 0, 20, 1, 2)], marks: [], idle: [] },
      { node_id: work, number: 1, of: 2, send_back: false, open: false, ...spanOf(20, 120, 2, 4), segments: [seg("working", 20, 120, 2, 4)],
        marks: [{ session_id: "s1", node_id: work, hook_point: `${work}.work.code`, round: 1, attempt: 1, status: "done", ...spanOf(30, 60, 3, 3) }],
        idle: [{ ...spanOf(70, 110, 3, 4), seconds: 2400 }] },
      { node_id: check, number: 1, of: 2, send_back: false, open: false, ...spanOf(510, 550, 5, 7), segments: [seg("working", 510, 540, 5, 6), seg("you", 540, 550, 6, 7)], marks: [], idle: [] },
      { node_id: work, number: 2, of: 2, send_back: true, open: false, ...spanOf(550, 600, 7, 9), segments: [seg("working", 550, 600, 7, 9)], marks: [], idle: [] },
      { node_id: check, number: 2, of: 2, send_back: false, open: true, ...spanOf(600, null, 9, null), segments: [seg("working", 600, null, 9, null)], marks: [], idle: [] },
    ],
    quiet: [{ kind: "paused", ...spanOf(120, 510, 4, 5), seconds: 23_400 }],
    ticks: [
      { seq: 3, index: 3, at: at(40), node_id: work, task: 1, total: 2, title: "write the change" },
      { seq: 3, index: 3, at: at(90), node_id: work, task: 2, total: 2, title: "write its tests" },
    ],
    frames,
    gaps: [{ kind: "chain_not_recorded", note: "The chain before this was not recorded.", ...spanOf(0, 20, 1, 2) }],
    changes: [{ kind: "fork", seq: 8, index: 8, at: at(560) }],
  };
}

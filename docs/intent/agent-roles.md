# Agent roles

An agent asks Kraft for a role; a person approves it into a grant, or rejects
it; grants route work to agents and a person can revoke them. A Kraft MCP
session that asked for a role calls nothing through that MCP server but reads
and its own role's tools.

## REQ a-worker-never-asks-for-a-role
IF a call carrying a Kraft worker's session asks for a role, THEN the system SHALL refuse it, whatever else the call says.
enforced-by: tests/api/test_agents.py::test_only_an_agent_asks_for_a_role[worker]
origin: src/kraft/api/routes/agents.py §_not_a_worker

## REQ only-an-agent-asks-for-a-role
IF a call that names no harness asks for a role, THEN the system SHALL refuse it.
enforced-by: tests/api/test_agents.py::test_only_an_agent_asks_for_a_role[no-harness], tests/api/test_agents.py::test_only_an_agent_asks_for_a_role[person]
origin: src/kraft/api/routes/agents.py §ask_for_role

## REQ a-name-stays-with-its-harness
IF an agent asks for a role under a name a live grant holds for another harness, THEN the system SHALL refuse the request.
enforced-by: tests/store/test_roles.py::test_a_role_request_answers_by_its_rules[name-under-another-harness]
origin: src/kraft/store/roles.py §create_role_request

## REQ asking-again-waits-an-hour-after-a-rejection
IF an agent asks again for a role of the same name, harness and kind within an hour of a person rejecting it, THEN the system SHALL refuse the request and say when it may ask again.
enforced-by: tests/store/test_roles.py::test_a_role_request_answers_by_its_rules[asked-within-an-hour-of-rejection], tests/store/test_roles.py::test_a_role_request_answers_by_its_rules[asked-an-hour-after-rejection]
origin: src/kraft/store/roles.py §create_role_request

## REQ pending-requests-are-bounded
The system SHALL hold at most three pending role requests per harness and session, per name and harness for a caller that gives no session, and SHALL answer a repeated request of the same name, harness, session and kind with the pending one.
enforced-by: tests/store/test_roles.py::test_a_role_request_answers_by_its_rules[fourth-pending], tests/store/test_roles.py::test_a_role_request_answers_by_its_rules[duplicate-returns-first], tests/store/test_roles.py::test_a_role_request_answers_by_its_rules[no-session-duplicate-returns-first], tests/store/test_roles.py::test_a_role_request_answers_by_its_rules[no-session-fourth-pending-of-name]
origin: src/kraft/store/roles.py §create_role_request

## REQ a-pending-request-is-withdrawn-after-a-day
WHEN a role request has been pending for 24 hours, the system SHALL read it as withdrawn and leave it off the pending list.
enforced-by: tests/store/test_roles.py::test_a_pending_request_reads_withdrawn_after_a_day
origin: src/kraft/store/roles.py §_request

## REQ a-held-grant-is-returned-without-a-new-request
WHEN an agent asks for a role a live grant already covers for its name, harness and session, the system SHALL answer with that grant and file no new request; a session grant SHALL cover only its own session.
enforced-by: tests/store/test_roles.py::test_a_role_request_answers_by_its_rules[held-agent-grant], tests/store/test_roles.py::test_a_role_request_answers_by_its_rules[held-session-grant], tests/store/test_roles.py::test_a_role_request_answers_by_its_rules[old-session-grant-not-held]
origin: src/kraft/store/roles.py §create_role_request

## REQ only-a-person-decides-a-role
IF a call the system doesn't read as a person's approves or rejects a role request, THEN the system SHALL refuse it.
enforced-by: tests/api/test_agents.py::test_only_a_person_decides_a_role_request[assistant-approve], tests/api/test_agents.py::test_only_a_person_decides_a_role_request[agent-header-approve], tests/api/test_agents.py::test_only_a_person_decides_a_role_request[worker-approve], tests/api/test_agents.py::test_only_a_person_decides_a_role_request[assistant-reject]
origin: src/kraft/api/routes/agents.py §_a_person

## REQ a-decision-narrows-never-widens
WHEN a person approves a role request, the system SHALL refuse a scope, a gate or `decides` the agent didn't ask for.
enforced-by: tests/store/test_roles.py::test_a_decision_narrows_never_widens[scope-wider-than-asked], tests/store/test_roles.py::test_a_decision_narrows_never_widens[decides-not-asked], tests/store/test_roles.py::test_a_decision_narrows_never_widens[gate-not-asked], tests/store/test_roles.py::test_a_decision_narrows_never_widens[no-gates-left], tests/store/test_roles.py::test_a_decision_narrows_never_widens[gates-for-questions], tests/store/test_roles.py::test_a_decision_narrows_never_widens[coordinator-once], tests/store/test_roles.py::test_a_decision_narrows_never_widens[not-pending], tests/store/test_roles.py::test_a_decision_narrows_never_widens[expired], tests/store/test_roles.py::test_a_decision_narrows_never_widens[unknown-request], tests/store/test_roles.py::test_a_decision_narrows_never_widens[narrowed-gates], tests/store/test_roles.py::test_a_decision_narrows_never_widens[agent-grant-has-no-session], tests/store/test_roles.py::test_a_decision_narrows_never_widens[session-grant-keeps-session], tests/store/test_roles.py::test_a_decision_narrows_never_widens[decides-when-asked], tests/store/test_roles.py::test_a_decision_narrows_never_widens[reject-with-note]
origin: src/kraft/store/roles.py §decide_role_request

## REQ the-final-review-is-never-granted
IF a role request names a gate that a chain in the template library marks as its final review, THEN the system SHALL refuse the request.
enforced-by: tests/api/test_agents.py::test_a_final_review_gate_is_never_granted[chain-gate], tests/api/test_agents.py::test_a_final_review_gate_is_never_granted[star-gate]
origin: src/kraft/api/routes/agents.py §_final_named

## REQ a-grant-matches-by-pattern-scope-and-listening
The system SHALL match a grant to a gate only when one of its patterns names the item's chain and gate, its scope covers the item and its repos, and its holder is listening.
enforced-by: tests/store/test_roles_match.py::test_a_gate_pattern_matches[star], tests/store/test_roles_match.py::test_a_gate_pattern_matches[star-chain], tests/store/test_roles_match.py::test_a_gate_pattern_matches[other-gate], tests/store/test_roles_match.py::test_a_gate_pattern_matches[null-chain-is-default], tests/store/test_roles_match.py::test_a_gate_pattern_matches[repo-library-chain], tests/store/test_roles_match.py::test_a_gate_pattern_matches[colon-chain-differs], tests/store/test_roles_match.py::test_a_grant_covers_by_scope[all], tests/store/test_roles_match.py::test_a_grant_covers_by_scope[item-same], tests/store/test_roles_match.py::test_a_grant_covers_by_scope[item-slice-child], tests/store/test_roles_match.py::test_a_grant_covers_by_scope[item-other], tests/store/test_roles_match.py::test_a_grant_covers_by_scope[repo-single], tests/store/test_roles_match.py::test_a_grant_covers_by_scope[repo-multi-repo-item], tests/store/test_roles_match.py::test_a_grant_covers_by_scope[once-unused], tests/store/test_roles_match.py::test_a_grant_covers_by_scope[once-bound-same-gate-next-round], tests/store/test_roles_match.py::test_a_grant_covers_by_scope[once-bound-other-gate], tests/store/test_roles_match.py::test_a_grant_covers_by_scope[once-bound-other-item], tests/store/test_roles_match.py::test_a_grant_covers_by_scope[questions-once-spent], tests/store/test_roles_match.py::test_a_grant_covers_by_scope[revoked], tests/store/test_roles_match.py::test_a_grant_covers_by_scope[kind-mismatch], tests/store/test_roles_match.py::test_a_grant_covers_by_scope[session-grant-not-listening], tests/store/test_roles_match.py::test_a_grant_covers_by_scope[agent-grant-any-session-listening]
origin: src/kraft/store/roles.py §match_grant

## REQ the-most-recently-heard-grant-wins
WHEN several grants match, the system SHALL choose the one whose holder it heard from most recently, then a deciding grant over an advising one, then the oldest.
enforced-by: tests/store/test_roles_match.py::test_match_grant_picks_by_listening_then_decides_then_age[most-recently-heard], tests/store/test_roles_match.py::test_match_grant_picks_by_listening_then_decides_then_age[decides-over-advises-when-heard-equal], tests/store/test_roles_match.py::test_match_grant_picks_by_listening_then_decides_then_age[oldest-when-tied]
origin: src/kraft/store/roles.py §match_grant

## REQ a-revoked-grant-matches-nothing
WHEN a grant is revoked, the system SHALL match nothing to it and leave it off the grants list.
enforced-by: tests/store/test_roles_match.py::test_a_grant_covers_by_scope[revoked], tests/store/test_roles.py::test_revoking_a_grant[ok]
origin: src/kraft/store/roles.py §revoke_grant

## REQ a-role-session-writes-nothing-through-kraft
WHILE a Kraft MCP session has asked for a role, the system SHALL refuse it every tool but reads and its own role's.
enforced-by: tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[add_review_comment], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[add_worker], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[approve_gate], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[cancel_work_item], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[complete_work_item], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[create_work_item], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[edit_worker], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[ensure_repo], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[escalate_work_item], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[pause_work_item], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[permission_request], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[raise_budget], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[reject_gate], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[remove_worker], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[reopen_thread], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[reply_to_thread], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[report_progress], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[rerun_failed_ci], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[resolve_thread], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[resume_work_item], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[retry_work_item], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[rotate_worker_token], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[set_agent_overrides], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[set_attachments], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[set_chain], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[set_mr_labels], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[set_node_overrides], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[set_work_item_policy], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[skip_work_item], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[submit_review], tests/test_mcp_roles.py::test_a_role_session_is_refused_every_other_tool[unblock_work_item]
origin: src/kraft/mcp.py §_role_refusal

## REQ a-coordinator-grant-lifts-role-mode-on-what-it-covers
WHILE a role session holds a live coordinator grant, the system SHALL let through the calls its scope covers and refuse the rest.
enforced-by: tests/test_mcp_roles.py::test_a_coordinator_grant_lifts_role_mode_on_what_it_covers[all-any-item], tests/test_mcp_roles.py::test_a_coordinator_grant_lifts_role_mode_on_what_it_covers[item-same], tests/test_mcp_roles.py::test_a_coordinator_grant_lifts_role_mode_on_what_it_covers[item-slice-child], tests/test_mcp_roles.py::test_a_coordinator_grant_lifts_role_mode_on_what_it_covers[item-other], tests/test_mcp_roles.py::test_a_coordinator_grant_lifts_role_mode_on_what_it_covers[repo-same], tests/test_mcp_roles.py::test_a_coordinator_grant_lifts_role_mode_on_what_it_covers[repo-other], tests/test_mcp_roles.py::test_a_coordinator_grant_lifts_role_mode_on_what_it_covers[create-under-repo], tests/test_mcp_roles.py::test_a_coordinator_grant_lifts_role_mode_on_what_it_covers[create-under-item], tests/test_mcp_roles.py::test_a_coordinator_grant_lifts_role_mode_on_what_it_covers[revoked-coordinator], tests/test_mcp_roles.py::test_a_coordinator_grant_lifts_role_mode_on_what_it_covers[session-grant-this-session], tests/test_mcp_roles.py::test_a_coordinator_grant_lifts_role_mode_on_what_it_covers[session-grant-other-session], tests/test_mcp_roles.py::test_a_coordinator_grant_lifts_role_mode_on_what_it_covers[gate-review-grant-lifts-nothing]
origin: src/kraft/mcp.py §_coordinator_covers

## REQ a-role-request-page-names-no-reason
WHEN an agent asks for a role, the page the system sends SHALL name its harness and kind and SHALL NOT carry its reason.
enforced-by: tests/api/test_agents.py::test_a_new_request_pages_with_harness_and_kind[reason-never-paged]
origin: src/kraft/api/routes/agents.py §ask_for_role

## REQ role-request-pages-within-a-minute-are-one
WHEN agents ask for roles within a minute of a page, the system SHALL send no second page.
enforced-by: tests/test_notify_roles.py::test_role_request_notices_within_a_minute_share_one_page
origin: src/kraft/notify.py §send_notice

## REQ only-a-person-revokes-a-grant
IF a call the system doesn't read as a person's revokes a grant, THEN the system SHALL refuse it and leave the grant held.
enforced-by: tests/api/test_agents.py::test_only_a_person_revokes_a_grant[worker], tests/api/test_agents.py::test_only_a_person_revokes_a_grant[agent], tests/api/test_agents.py::test_only_a_person_revokes_a_grant[assistant]
origin: src/kraft/api/routes/agents.py §revoke_grant

## REQ a-role-session-takes-only-its-own-grant
WHEN a Kraft MCP session in role mode reads a role request, the system SHALL keep its grant only when the grant is for this session's name and harness and, for a session grant, this session, and SHALL leave the session's identity unchanged.
enforced-by: tests/test_mcp_roles.py::test_reading_a_role_request_takes_only_this_sessions_grant[own-agent-grant], tests/test_mcp_roles.py::test_reading_a_role_request_takes_only_this_sessions_grant[own-session-grant], tests/test_mcp_roles.py::test_reading_a_role_request_takes_only_this_sessions_grant[other-session], tests/test_mcp_roles.py::test_reading_a_role_request_takes_only_this_sessions_grant[other-name], tests/test_mcp_roles.py::test_reading_a_role_request_takes_only_this_sessions_grant[other-harness]
origin: src/kraft/mcp.py §_take

## REQ the-header-names-the-asking-session
IF a role request's body names a session other than the one its `X-Kraft-Agent` header names, THEN the system SHALL refuse it.
enforced-by: tests/api/test_agents.py::test_the_header_session_wins_over_the_body[body-contradicts-header], tests/api/test_agents.py::test_the_header_session_wins_over_the_body[body-agrees], tests/api/test_agents.py::test_the_header_session_wins_over_the_body[body-only]
origin: src/kraft/api/routes/agents.py §ask_for_role

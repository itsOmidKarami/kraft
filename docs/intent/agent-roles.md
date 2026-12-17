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

## REQ a-gate-goes-to-a-listening-grantee-only
WHEN an item reaches a gate that a grant names, on a chain and in repos its scope covers, the system SHALL give the gate to the grant's agent as an ask only while one of its sessions is listening, and SHALL otherwise do what it does with no grant.
enforced-by: tests/test_role_asks.py::test_open_gate_ask[listening-grantee-gets-it], tests/test_role_asks.py::test_open_gate_ask[not-listening-todays-behaviour], tests/test_role_asks.py::test_open_gate_ask[grant-names-another-gate], tests/test_role_asks.py::test_open_gate_ask[chain-qualified-id-must-match], tests/test_role_asks.py::test_open_gate_ask[revoked], tests/test_role_asks.py::test_open_gate_ask[multi-repo-needs-every-repo], tests/test_role_asks.py::test_open_gate_ask[a-gate-with-no-reviewer-is-askable]
origin: src/kraft/role_asks.py §open_gate_ask

## REQ one-role-ask-per-gate-request
WHEN a gate request already has an ask, open or handed back, the system SHALL open no second ask for it and SHALL run no Kraft reviewer on it.
enforced-by: tests/test_role_asks.py::test_second_call_reuses_the_ask[review-gates-again], tests/test_role_asks.py::test_second_call_reuses_the_ask[auto-check-due], tests/test_role_asks.py::test_no_krafts_review_after_a_hand_back
origin: src/kraft/executor/gates.py §review_gates

## REQ a-held-page-is-sent-on-every-hand-back
WHEN an ask is not taken for 5 minutes, its holder stops listening for 5 minutes, its grant is revoked, it passes its deadline, its agent declines it, or a guard refuses its verdict, the system SHALL record one `agent_role_ask_handed_to_person`; and WHEN a held gate page has no ask 60 seconds after it, the system SHALL send it.
enforced-by: tests/test_role_asks_tick.py::test_tick_hands_back[not-taken], tests/test_role_asks_tick.py::test_tick_hands_back[stopped-listening], tests/test_role_asks_tick.py::test_tick_hands_back[restart-five-minutes-after-boot], tests/test_role_asks_tick.py::test_tick_hands_back[deadline-hands-back-and-stays-open], tests/test_role_asks_tick.py::test_tick_hands_back[revoked], tests/test_role_asks_tick.py::test_held_without_an_ask_is_released, tests/api/test_agents_inbox.py::test_decline_hands_back, tests/api/test_agents_inbox.py::test_revoking_a_grant_hands_back_its_asks
origin: src/kraft/role_asks.py §tick

## REQ a-role-ask-closes-when-its-gate-moves-on
WHEN a person decides an ask's gate, the item is cancelled, abandoned or stopped, or the gate is asked again, the system SHALL close the ask without paging anyone.
enforced-by: tests/test_role_asks_tick.py::test_tick_hands_back[person-decided], tests/test_role_asks_tick.py::test_tick_hands_back[abandoned], tests/test_role_asks_tick.py::test_tick_hands_back[cancelled], tests/test_role_asks_tick.py::test_tick_hands_back[asked-again], tests/test_role_asks_tick.py::test_tick_hands_back[its-own-verdict-closes-approved]
origin: src/kraft/role_asks.py §_gate_ended

## REQ a-role-ask-verdict-applies-only-while-current
IF an agent's verdict on an ask arrives after a person decided the gate, after a run boundary, after the grant was revoked, after the gate's document changed, or on a closed ask, THEN the system SHALL refuse it inside the write that would apply it and answer with the reason.
enforced-by: tests/api/test_gates_ask.py::test_an_ask_verdict[a-person-decided-first], tests/api/test_gates_ask.py::test_an_ask_verdict[moved-since-the-request], tests/api/test_gates_ask.py::test_an_ask_verdict[revoked], tests/api/test_gates_ask.py::test_an_ask_verdict[document-changed], tests/api/test_gates_ask.py::test_an_ask_verdict[closed-ask], tests/api/test_gates_ask.py::test_an_ask_verdict[ask-is-about-another-gate], tests/store/test_gates.py::test_a_verdict_writes_only_over_its_own_request[guard-refuses-in-the-write], tests/store/test_gates.py::test_a_verdict_writes_only_over_its_own_request[guard-refuses-a-rejection], tests/api/test_gates_ask.py::test_the_guard_runs_inside_the_verdicts_write[approve-revoked-inside-the-write], tests/api/test_gates_ask.py::test_the_guard_runs_inside_the_verdicts_write[approve-document-edited-inside-the-write], tests/api/test_gates_ask.py::test_the_guard_runs_inside_the_verdicts_write[reject-revoked-inside-the-write]
origin: src/kraft/role_asks.py §verdict_guard

## REQ an-approve-that-cannot-clear-is-a-recommendation
WHEN an agent approves an ask under an advising grant, at a `checks_first` gate, or with a must-fix thread open, the system SHALL leave the gate pending, record the approve as a recommendation and hand the gate back to the person.
enforced-by: tests/api/test_gates_ask.py::test_an_ask_verdict[advising-approve-recommends], tests/api/test_gates_ask.py::test_an_ask_verdict[checks-first-approve-recommends], tests/api/test_gates_ask.py::test_an_ask_verdict[must-fix-open-recommends]
origin: src/kraft/api/routes/gates.py §_ask_verdict

## REQ a-worker-has-no-inbox
IF a call carrying a Kraft worker's session reads an inbox, reads or declines an ask, answers one, or opens the event stream as an agent, THEN the system SHALL refuse it and SHALL NOT count it as listening.
enforced-by: tests/api/test_agents_inbox.py::test_the_inbox_door[worker-refused-inbox], tests/api/test_agents_inbox.py::test_the_inbox_door[worker-refused-get-ask], tests/api/test_agents_inbox.py::test_the_inbox_door[worker-refused-decline], tests/api/test_gates_ask.py::test_an_ask_verdict[worker-refused], tests/api/test_sessions_ws_agents.py::test_the_event_stream_by_caller[worker-with-identity-refused], tests/api/test_agents_inbox.py::test_any_call_with_an_identity_counts_as_listening[inbox-worker-is-not-heard]
origin: src/kraft/api/routes/agents.py §_an_agent

## REQ get-ask-fences-every-field-it-did-not-write
WHEN an agent reads an ask, the system SHALL put every text field but its own instructions and reply inside a fence with a fresh nonce, and SHALL record the ask as taken.
enforced-by: tests/api/test_agents_inbox.py::test_get_ask_takes_it_and_fences_every_field_but_the_constants
origin: src/kraft/role_asks.py §ask_view

## REQ an-outside-review-note-is-fenced-and-capped
WHEN an outside agent's rejection note reaches the re-run, the system SHALL name the agent, mark the note as its opinion, strip control characters, cap it at 8 KB and fence it with a fresh nonce, on the direct, held and resumed doors alike.
enforced-by: tests/executor/test_prompts.py::test_steer_prefix_names_the_notes_author[outside-agent], tests/executor/test_prompts.py::test_an_outside_agents_text_is_fenced_stripped_and_capped[control-chars], tests/executor/test_prompts.py::test_an_outside_agents_text_is_fenced_stripped_and_capped[over-8kb], tests/executor/test_prompts.py::test_an_outside_agents_text_is_fenced_stripped_and_capped[fence-in-the-note], tests/api/test_gates_ask.py::test_an_outside_agents_rejection_steers_as_outside_review, tests/store/test_gates.py::test_a_rejection_held_for_the_checkout_queues_its_steer_source[an-outside-agents-rejection-is-outside-review], tests/store/test_gates.py::test_an_outside_agents_rejection_note_is_its_own_steer_source[an-outside-agents-note-is-its-opinion]
origin: src/kraft/executor/prompts.py §outside_review_prompt

## REQ any-identified-call-counts-as-listening
WHILE a `/ws/events` stream carrying an agent session's identity is open, and for 2 minutes after any call carrying it, the system SHALL count that session as listening.
enforced-by: tests/api/test_agents_inbox.py::test_any_call_with_an_identity_counts_as_listening[inbox-identified], tests/api/test_agents_inbox.py::test_any_call_with_an_identity_counts_as_listening[get-ask-identified], tests/api/test_agents_inbox.py::test_any_call_with_an_identity_counts_as_listening[decline-identified], tests/api/test_agents_inbox.py::test_any_call_with_an_identity_counts_as_listening[verdict-identified], tests/api/test_agents_inbox.py::test_any_call_with_an_identity_counts_as_listening[list-work-items-identified], tests/api/test_sessions_ws_agents.py::test_an_open_watcher_is_listening_and_closing_ends_it[watcher], tests/test_role_asks.py::test_listening[inbox-call-listens-two-minutes], tests/test_role_asks.py::test_listening[then-stops]
origin: src/kraft/role_asks.py §note_caller

## REQ an-agent-stream-carries-only-its-own-asks
WHEN an agent session follows the event stream, the system SHALL send it only its own asks' events and role decisions, in replay and live.
enforced-by: tests/api/test_sessions_ws_agents.py::test_the_event_stream_by_caller[agent-sees-only-its-asks], tests/api/test_sessions_ws_agents.py::test_replay_is_filtered, tests/api/test_sessions_ws_agents.py::test_a_nameless_stream_gets_its_sessions_asks_and_listens, tests/api/test_sessions_ws_agents.py::test_a_role_decision_reaches_only_that_sessions_connections, tests/api/test_sessions_ws_agents.py::test_live_frames_by_caller[agent-gets-only-its-decisions]
origin: src/kraft/api/routes/sessions.py §ws_events

## REQ a-final-review-never-goes-to-an-agent
The system SHALL NOT give a chain's final review to an agent as an ask, SHALL NOT hold its page for one, and IF an agent's verdict on an ask names a final review, THEN the system SHALL refuse it and hand the gate back to the person, whatever the agent's grant names.
enforced-by: tests/test_role_asks.py::test_open_gate_ask[a-final-review-never-goes-to-an-agent], tests/test_role_asks.py::test_holds_page[a-final-review-is-never-held], tests/api/test_gates_ask.py::test_an_ask_verdict_on_a_final_review_is_refused
origin: src/kraft/role_asks.py §open_gate_ask

## REQ question-stop-goes-to-a-listening-questions-grantee
WHEN a work item stops on a question with asking on, and an agent holding a `questions` grant that covers it is listening, the system SHALL open one ask for that question and hold its `work_item_needs_human` page, opening the ask with the grant the hold found; a cap, failure or any other stop SHALL NOT go to an agent.
enforced-by: tests/test_role_asks_questions.py::test_a_question_stop_opens_an_ask_only_for_a_listening_questions_grantee[listening-questions-grant], tests/test_role_asks_questions.py::test_a_question_stop_opens_an_ask_only_for_a_listening_questions_grantee[grant-not-listening], tests/test_role_asks_questions.py::test_a_question_stop_opens_an_ask_only_for_a_listening_questions_grantee[gate-review-grant-only], tests/test_role_asks_questions.py::test_a_question_stop_opens_an_ask_only_for_a_listening_questions_grantee[cap-stop-not-question], tests/test_role_asks_questions.py::test_a_question_stop_opens_an_ask_only_for_a_listening_questions_grantee[no-auto-gate], tests/test_role_asks_questions.py::test_a_question_stop_opens_an_ask_only_for_a_listening_questions_grantee[ask-already-open], tests/test_role_asks_questions.py::test_a_held_page_opens_its_ask_even_if_the_grantee_left
origin: src/kraft/role_asks.py §question_grantee

## REQ agent-answer-applies-only-to-the-question-still-asked
WHEN an agent answers a question ask, the system SHALL apply it only while the ask is open and the asking session's, its grant still holds (and decides, for a resume), no review rewind is pending, and the item is still stopped on that question, checking again inside the claim's write and on a queued answer's replay; a refused answer SHALL NOT be queued, the ask timers SHALL leave an answer the item holds to its replay, and a replay the door refuses SHALL hand the question to the person.
enforced-by: tests/api/test_agents_answer.py::test_an_answer_is_refused_unless_every_guard_holds[worker-header], tests/api/test_agents_answer.py::test_an_answer_is_refused_unless_every_guard_holds[another-agent], tests/api/test_agents_answer.py::test_an_answer_is_refused_unless_every_guard_holds[grant-revoked], tests/api/test_agents_answer.py::test_an_answer_is_refused_unless_every_guard_holds[session-grant-other-session], tests/api/test_agents_answer.py::test_an_answer_is_refused_unless_every_guard_holds[item-paused], tests/api/test_agents_answer.py::test_an_answer_is_refused_unless_every_guard_holds[stopped-on-a-new-question], tests/api/test_agents_answer.py::test_an_answer_whose_question_changed_during_the_wait_is_refused_not_queued[a-new-question], tests/api/test_agents_answer.py::test_an_answer_whose_question_changed_during_the_wait_is_refused_not_queued[a-person-steers], tests/api/test_agents_answer.py::test_an_answer_whose_question_changed_during_the_wait_is_refused_not_queued[the-grant-is-revoked], tests/api/test_agents_answer.py::test_an_answer_is_refused_unless_every_guard_holds[agent-grant-other-session], tests/api/test_agents_answer.py::test_an_answer_is_refused_unless_every_guard_holds[pending-rewind], tests/api/test_agents_answer.py::test_an_answer_is_refused_unless_every_guard_holds[advising-grant-through-resume], tests/api/test_agents_answer.py::test_a_queued_answer_replays_through_the_question_guards[grant-revoked-while-queued], tests/api/test_agents_answer.py::test_a_queued_answer_replays_through_the_question_guards[door-refuses-on-replay], tests/store/test_work_items_questions.py::test_a_claim_expecting_a_question_refuses_once_it_changed[stopped-on-a-new-question]
origin: src/kraft/role_asks.py §question_refusal

## REQ deciding-answer-resumes-as-the-agent
WHEN an agent answers a question under a deciding grant, the system SHALL resume the item recorded `by: agent` with the agent and the ask, and SHALL carry the answer to Kraft's coding agent named as that agent's, fenced, stripped of control characters and cut at 16 KB on a character, past the fix-loop judge.
enforced-by: tests/api/test_agents_answer.py::test_a_deciding_answer_resumes_the_item_as_the_agent, tests/api/test_agents_answer.py::test_a_resume_through_an_ask_is_cut_like_an_answer, tests/executor/test_prompts.py::test_steer_prefix_names_the_notes_author[outside-answer], tests/executor/test_prompts.py::test_an_outside_agents_text_is_fenced_stripped_and_capped[answer-over-16kb], tests/executor/test_prompts.py::test_an_outside_agents_text_is_fenced_stripped_and_capped[answer-control-chars], tests/executor/test_prompts.py::test_an_outside_agents_text_is_fenced_stripped_and_capped[answer-with-a-fence], tests/store/test_work_items_questions.py::test_a_stamped_steer_keeps_its_source[stamped]
origin: src/kraft/api/routes/lifecycle.py §resume_work_item

## REQ advising-answer-waits-for-the-person
WHEN an agent answers a question under an advising grant, the system SHALL NOT resume the item, SHALL page the person with the answer (after the deadline's page too), and SHALL show it on the item only while that question is still the one the item is stopped on.
enforced-by: tests/api/test_agents_answer.py::test_an_advising_answer_waits_for_the_person, tests/api/test_agents_answer.py::test_an_advising_answer_after_the_deadline_still_reaches_the_person, tests/api/test_agents_answer.py::test_the_detail_carries_an_advised_answer_for_the_current_question_only[advised-current], tests/api/test_agents_answer.py::test_the_detail_carries_an_advised_answer_for_the_current_question_only[advised-then-new-question]
origin: src/kraft/role_asks.py §agent_answer

## REQ a-sent-advised-answer-stays-the-agents
WHEN a person sends an advising agent's answer unedited for the question still asked, the system SHALL record the resume as the person's and SHALL carry the answer to Kraft's coding agent as that agent's; an edited answer SHALL be the person's.
enforced-by: tests/api/test_agents_answer.py::test_a_person_sending_an_advised_answer_keeps_it_the_agents[sent-as-advised], tests/api/test_agents_answer.py::test_a_person_sending_an_advised_answer_keeps_it_the_agents[edited-before-sending], tests/api/test_agents_answer.py::test_a_person_sending_an_advised_answer_keeps_it_the_agents[cut-ending-in-whitespace], tests/api/test_agents_answer.py::test_a_person_sending_an_advised_answer_keeps_it_the_agents[carriage-returns]
origin: src/kraft/api/routes/lifecycle.py §_answer_stamp

## REQ agent-answers-capped-per-node-per-run
The system SHALL apply at most 3 agent answers on a node in one run, counting past an agent's own resume, and SHALL leave the next question on that node to the person, opening no ask and counting no grant use for it.
enforced-by: tests/test_role_asks_questions.py::test_agent_answers_count_per_node_per_run[three-agent-answers-on-implementation], tests/test_role_asks_questions.py::test_agent_answers_count_per_node_per_run[agent-resume-is-not-a-boundary], tests/test_role_asks_questions.py::test_the_fourth_question_on_a_node_goes_to_the_person
origin: src/kraft/role_asks.py §agent_answers_this_run

## REQ persons-steer-closes-the-question-ask
WHEN a person steers, resumes or retries an item an agent holds a question ask on, the system SHALL close the ask `person_decided` without paging, and SHALL refuse the agent's later answer.
enforced-by: tests/api/test_agents_answer.py::test_a_person_acting_first_closes_the_question_ask[steer], tests/api/test_agents_answer.py::test_a_person_acting_first_closes_the_question_ask[resume], tests/api/test_agents_answer.py::test_a_person_acting_first_closes_the_question_ask[retry]
origin: src/kraft/role_asks.py §close_open_question_asks

## REQ a-question-ask-closes-once-its-question-is-gone
WHEN the item an open question ask is about is paused, ended, resumed or stopped on a new question, the system SHALL close the ask `stopped` without paging; WHILE the item is queued or blocked holding the agent's answer, the system SHALL keep it open.
enforced-by: tests/test_role_asks_questions.py::test_a_question_ask_closes_stopped_once_its_question_is_gone[paused], tests/test_role_asks_questions.py::test_a_question_ask_closes_stopped_once_its_question_is_gone[abandoned], tests/test_role_asks_questions.py::test_a_question_ask_closes_stopped_once_its_question_is_gone[escalation-resumed], tests/test_role_asks_questions.py::test_a_question_ask_closes_stopped_once_its_question_is_gone[a-new-question], tests/test_role_asks_questions.py::test_a_question_ask_closes_stopped_once_its_question_is_gone[queued]
origin: src/kraft/role_asks.py §_question_ended

## REQ a-channel-stream-listens
WHILE an agent session's channel event stream is open, the system SHALL count that session as listening, SHALL hand an ask it gave that session back to the person when nobody calls get_ask within 5 minutes, and SHALL give an agent grant's ask to a session that called Kraft over one whose stream is all it has open.
enforced-by: tests/test_role_asks.py::test_an_agent_identity_without_a_session_hears_its_freshest_session[a-caller-beats-a-bare-stream], tests/api/test_sessions_ws_agents.py::test_a_channel_only_session_gets_the_ask_and_the_backstop_hands_it_back[session-grant], tests/api/test_sessions_ws_agents.py::test_a_channel_only_session_gets_the_ask_and_the_backstop_hands_it_back[agent-grant], tests/api/test_sessions_ws_agents.py::test_an_open_watcher_is_listening_and_closing_ends_it[channel]
origin: src/kraft/api/routes/sessions.py §ws_events

## REQ channel-push-carries-only-kraft-strings
WHEN Kraft pushes a pointer into a channel session, the system SHALL send only Kraft's own strings (kind, ids, deadline), with meta keys of letters, digits and underscores.
enforced-by: tests/test_channel.py::test_pointer[ask-started-with-item-text], tests/test_channel.py::test_pointer[ask-started]
origin: src/kraft/channel.py §pointer

## REQ a-channel-pushes-only-its-sessions-new-asks
WHEN kraft agent channel follows the event stream, the system SHALL push only asks Kraft gave the channel's own session after the channel started.
enforced-by: tests/test_channel.py::test_the_channel_follows_a_real_kraft_as_its_own_session, tests/test_channel.py::test_pointer[another-sessions-ask]
origin: src/kraft/channel.py §follow

## REQ role-decision-needs-a-browser-session
IF a role request is approved or rejected on a sign-in session that is not a browser's, THEN the system SHALL refuse it and leave the request pending.
enforced-by: tests/api/test_session_kind.py::test_only_a_browser_session_decides_a_role_request[console-approves], tests/api/test_session_kind.py::test_only_a_browser_session_decides_a_role_request[unknown-approves], tests/api/test_session_kind.py::test_only_a_browser_session_decides_a_role_request[mcp-approves], tests/api/test_session_kind.py::test_only_a_browser_session_decides_a_role_request[mcp-rejects]
origin: src/kraft/api/routes/agents.py §_from_a_browser

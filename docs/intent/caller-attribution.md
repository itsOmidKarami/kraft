# Caller attribution

Who a call is recorded as: a person, an assistant (an MCP session or a coding
agent's shell) or a Kraft worker.

## REQ shell-agent-gate-decision-is-the-assistants

WHEN a gate is decided by a `kraft` call made from a coding agent's shell, the system SHALL record the decision as made by an assistant, with the harness the call names.
enforced-by: tests/api/test_gates.py::test_a_gate_decision_records_its_caller[agent-shell-approve], tests/api/test_gates.py::test_a_gate_decision_records_its_caller[agent-shell-reject], tests/client/test_transport.py::test_agent_shell_environments_tag_the_call[claude-code-child-session], tests/api/test_caller_recorded.py::test_a_gate_decision_records_the_callers_agent[agent-header-approve]
origin: src/kraft/api/deps.py §caller

## REQ explicit-client-outranks-shell-detection

WHERE `KRAFT_CLIENT` is set, the `kraft` client SHALL send its value as the caller's client whether or not an agent's shell is detected, and SHALL NOT send an agent header from shell detection.
enforced-by: tests/client/test_transport.py::test_an_explicit_kraft_client_outranks_shell_detection[cli], tests/client/test_transport.py::test_an_explicit_kraft_client_outranks_shell_detection[mcp]
origin: src/kraft/client/transport.py §_caller_headers

## REQ refused-person-only-call-does-not-name-the-override

IF a person-only call is refused because its caller is an assistant, THEN the refusal message SHALL NOT name `KRAFT_CLIENT` or any way to be recorded as a person.
enforced-by: tests/api/test_lifecycle.py::test_a_refused_person_only_call_does_not_name_the_override[retry-sandbox-from-config], tests/api/test_lifecycle.py::test_a_refused_person_only_call_does_not_name_the_override[chain-draft], tests/api/test_lifecycle.py::test_a_refused_person_only_call_does_not_name_the_override[repo-forge-account], tests/api/test_work_items_node_overrides.py::test_a_node_extra_prompt_is_a_persons_to_set[create-shell-agent], tests/api/test_work_items_node_overrides.py::test_a_node_extra_prompt_is_a_persons_to_set[patch-shell-agent], tests/api/test_retry_paths.py::test_a_retry_that_changes_more_than_a_tasks_model_is_a_persons[shell-agent-prompt], tests/api/test_repos_held.py::test_turning_a_repo_on_is_a_persons_call[shell-agent-enables], tests/api/test_agents.py::test_only_a_person_decides_a_role_request[assistant-approve], tests/api/test_agents.py::test_only_a_person_decides_a_role_request[agent-header-approve], tests/api/test_agents.py::test_only_a_person_decides_a_role_request[worker-approve], tests/api/test_agents.py::test_only_a_person_decides_a_role_request[assistant-reject]
origin: src/kraft/api/routes/lifecycle.py §_reread_before_retry

## REQ plain-terminal-sends-no-client

IF no agent's shell is detected and `KRAFT_CLIENT` and `KRAFT_AGENT` are unset, THEN the `kraft` client SHALL NOT send a client header or an agent header.
enforced-by: tests/client/test_transport.py::test_a_plain_terminal_sends_no_client_header
origin: src/kraft/client/transport.py §_caller_headers

## REQ shell-agent-call-names-its-harness

WHEN a `kraft` call is made from a detected agent's shell and `KRAFT_CLIENT` is unset, the `kraft` client SHALL send `X-Kraft-Agent` naming that harness's slug.
enforced-by: tests/client/test_transport.py::test_agent_shell_environments_tag_the_call[claude-code-child-session]
origin: src/kraft/client/transport.py §_caller_headers

## REQ kraft-agent-variable-is-the-agent-header

WHERE `KRAFT_AGENT` is set to a well-formed value, the `kraft` client SHALL send its value as `X-Kraft-Agent`.
enforced-by: tests/client/test_transport.py::test_kraft_agent_is_sent_as_it_is[alone], tests/client/test_transport.py::test_kraft_agent_is_sent_as_it_is[with-cli-client], tests/client/test_transport.py::test_kraft_agent_is_sent_as_it_is[in-a-shell]
origin: src/kraft/client/transport.py §_caller_headers

## REQ mcp-server-names-its-clients-harness

WHEN an MCP client calls a Kraft tool and `KRAFT_AGENT` is unset, the MCP server SHALL set `KRAFT_AGENT` to the slug of the client's `clientInfo.name`, on both protocol eras.
enforced-by: tests/test_mcp_identity.py::test_a_tool_call_names_the_clients_harness[claude-code-2025-initialize], tests/test_mcp_identity.py::test_a_tool_call_names_the_clients_harness[claude-code-2026-meta], tests/test_mcp_identity.py::test_a_tool_call_names_the_clients_harness[hostile-name-2025-initialize], tests/test_mcp_identity.py::test_a_tool_call_names_the_clients_harness[hostile-name-2026-meta]
origin: src/kraft/mcp.py §_learns_the_harness

## REQ worker-session-outranks-agent-header

IF a call carries `X-Kraft-Session-Id`, THEN the system SHALL record it as `by: agent` with no `agent`, whatever `X-Kraft-Agent` it carries.
enforced-by: tests/api/test_deps_caller.py::test_the_caller_is_read_from_its_headers[worker-with-agent], tests/api/test_deps_caller.py::test_the_caller_is_read_from_its_headers[worker-with-malformed-agent], tests/api/test_caller_recorded.py::test_a_gate_decision_records_the_callers_agent[worker-with-agent-header-approve]
origin: src/kraft/api/deps.py §caller

## REQ malformed-agent-header-is-refused

IF `X-Kraft-Agent` is malformed and no worker session is named, THEN the system SHALL answer 400 and record nothing.
enforced-by: tests/api/test_deps_caller.py::test_a_malformed_agent_header_is_refused, tests/api/test_deps_caller.py::test_a_malformed_agent_header_is_refused_before_the_door_acts[approve], tests/api/test_deps_caller.py::test_a_malformed_agent_header_is_refused_before_the_door_acts[resume], tests/api/test_deps_caller.py::test_a_malformed_agent_header_is_refused_before_the_door_acts[new-thread]
origin: src/kraft/api/deps.py §check_caller

## REQ resume-records-its-caller

WHEN a work item is resumed, the system SHALL record `by` on `work_item_resumed`, and `agent` when the caller named one.
enforced-by: tests/api/test_caller_recorded.py::test_a_resume_records_its_caller[agent-header], tests/api/test_caller_recorded.py::test_a_resume_records_its_caller[worker], tests/api/test_caller_recorded.py::test_a_resume_records_its_caller[bare]
origin: src/kraft/store/work_items.py §resume_work_item

## REQ agents-resume-is-no-human-touch

WHEN a `work_item_resumed` is recorded `by: agent`, the auto-escalation count and the unplanned-touches metric SHALL treat it as the machinery acting, not a person.
enforced-by: tests/executor/test_escalation.py::test_auto_dispatch_count_resets_only_when_a_human_acts[resumed-by-an-agent], tests/test_analytics.py::test_who_cleared_a_gate_decides_whether_it_was_a_human_touch[an-agents-resume-is-not]
origin: src/kraft/analytics.py §_resolved_without_human

## REQ actions-record-the-callers-agent

WHEN a work item is filed, paused, skipped, cancelled, completed by hand, reviewed or a thread of it is resolved by a caller that names an agent, the system SHALL record that agent on the event.
enforced-by: tests/api/test_caller_recorded.py::test_a_door_records_the_callers_agent[create], tests/api/test_caller_recorded.py::test_a_door_records_the_callers_agent[duplicate], tests/api/test_caller_recorded.py::test_a_door_records_the_callers_agent[pause], tests/api/test_caller_recorded.py::test_a_door_records_the_callers_agent[skip], tests/api/test_caller_recorded.py::test_a_door_records_the_callers_agent[cancel], tests/api/test_caller_recorded.py::test_a_door_records_the_callers_agent[complete], tests/api/test_caller_recorded.py::test_a_door_records_the_callers_agent[submit-review], tests/api/test_caller_recorded.py::test_a_door_records_the_callers_agent[resolve-thread]
origin: src/kraft/api/deps.py §Caller

## REQ kraft-reviewer-readers-skip-outside-agents

WHEN a gate decision is recorded `by: agent` with an `agent`, the system SHALL NOT read it as Kraft's own reviewer's: no reviewer verdict on its round, no `gate_review` steer source, and not "passed on its own".
enforced-by: tests/store/test_gates.py::test_a_rounds_reviewer_verdict[an-outside-agents-decision-is-no-reviewer], tests/store/test_gates.py::test_an_outside_agents_rejection_note_is_its_own_steer_source[an-outside-agents-note-is-its-opinion], tests/store/test_gates.py::test_a_rejection_held_for_the_checkout_queues_its_steer_source[an-outside-agents-rejection-is-outside-review], tests/console/test_item_chain.py::test_a_gate_node_says_waiting_or_every_decision_in_the_servers_words[an-outside-agent-is-named-not-passed-on-its-own]
origin: src/kraft/store/gates.py §gate_rounds

## REQ malformed-kraft-agent-is-left-off

IF `KRAFT_AGENT` is malformed, THEN the `kraft` client SHALL send no `X-Kraft-Agent` from it and SHALL warn once on stderr naming the variable, and SHALL NOT fail the command.
enforced-by: tests/client/test_transport.py::test_a_malformed_kraft_agent_is_left_off_with_one_warning
origin: src/kraft/client/transport.py §_kraft_agent

## REQ a-role-ask-decision-is-the-agents
WHEN an agent decides a gate through an ask Kraft gave it under a grant, the system SHALL record the decision `by: agent` with the agent and the ask, as nobody paged.
enforced-by: tests/api/test_gates_ask.py::test_an_ask_verdict[deciding-approve-clears], tests/api/test_gates_ask.py::test_an_ask_verdict[reject-sends-it-back]
origin: src/kraft/api/routes/gates.py §_ask_verdict

## REQ mcp-session-is-an-assistants
WHEN a call carries an `mcp` sign-in session and no caller header, the system SHALL record its caller as an assistant.
enforced-by: tests/api/test_session_kind.py::test_a_sessions_kind_alone_says_whether_an_assistant_called[mcp]
origin: src/kraft/api/deps.py §caller

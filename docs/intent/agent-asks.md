# Intent: asking the person

When an agent asks to run a tool the task's tools do not list, Kraft may put the call to the
person instead of rejecting it. This file holds the driver's half (what it sends, what its
answer is bound to, and what it does when nobody can answer) and the server's: which calls
the gate calls askable, how an ask is recorded, decided and ended, and who may answer it.

## REQ an-ask-the-driver-cannot-send-is-answered-by-policy
IF the person could not be asked or could not answer (the entry sets `asks: false`, no control channel is live or it was lost, the agent offers no `allow_once`, the call has no input to show, or the gate did not call it askable), THEN the driver SHALL answer the agent by policy as it did before, without sending an `ask` frame, and SHALL NOT tell the gate it could ask.
enforced-by: tests/acp/test_client_asks.py::test_a_call_that_cannot_be_answered_is_rejected_as_today_and_sends_no_frame[dark], tests/acp/test_client_asks.py::test_a_call_that_cannot_be_answered_is_rejected_as_today_and_sends_no_frame[entry-off], tests/acp/test_client_asks.py::test_a_call_that_cannot_be_answered_is_rejected_as_today_and_sends_no_frame[only-always], tests/acp/test_client_asks.py::test_a_call_that_cannot_be_answered_is_rejected_as_today_and_sends_no_frame[no-control], tests/acp/test_client_asks.py::test_a_call_that_cannot_be_answered_is_rejected_as_today_and_sends_no_frame[dead-control], tests/acp/test_client_asks.py::test_a_call_that_cannot_be_answered_is_rejected_as_today_and_sends_no_frame[not-askable], tests/acp/test_client_asks.py::test_a_call_that_cannot_be_answered_is_rejected_as_today_and_sends_no_frame[no-input], tests/client/test_permission_request.py::test_the_ask_key_is_in_the_request_only_when_set[True-True], tests/client/test_permission_request.py::test_the_ask_key_is_in_the_request_only_when_set[False-False]
origin: src/kraft/acp/client.py §decide_ask

## REQ an-askable-ask-is-a-frame-and-its-answer-the-option
WHEN the gate calls a call askable, the driver SHALL send an `ask` frame holding the Kraft tool names, the agent's title and the exact input as canonical JSON with its digest, SHALL answer the agent `allow_once` for an Allow and `reject_once` for a Deny, SHALL treat an answer for other arguments than it asked with as a Deny, and SHALL NOT ask from its backstop.
enforced-by: tests/acp/test_client_asks.py::test_an_askable_ask_goes_out_as_a_frame_and_the_answer_is_the_option[allowed], tests/acp/test_client_asks.py::test_an_askable_ask_goes_out_as_a_frame_and_the_answer_is_the_option[declined], tests/acp/test_client_asks.py::test_an_answer_for_another_id_is_ignored_and_for_other_arguments_is_a_denial[unknown-id-ignored], tests/acp/test_client_asks.py::test_an_answer_for_another_id_is_ignored_and_for_other_arguments_is_a_denial[wrong-sha-denied], tests/acp/test_client_asks.py::test_an_answer_for_another_id_is_ignored_and_for_other_arguments_is_a_denial[not-a-bool-denied], tests/acp/test_client_asks.py::test_two_asks_are_answered_by_id, tests/acp/test_client_asks.py::test_a_backstop_never_asks
origin: src/kraft/acp/client.py §decide_ask

## REQ a-declined-ask-is-a-rejection
WHEN a person declines an ask, the driver SHALL count it as a rejection of the tool with the reason "the person declined it": the agent is continued as for a policy rejection, and the rejection limit applies.
enforced-by: tests/acp/test_client_asks.py::test_a_declined_ask_is_a_rejection_the_turn_continues_past[continues], tests/acp/test_client_asks.py::test_a_declined_ask_is_a_rejection_the_turn_continues_past[at-the-limit]
origin: src/kraft/acp/client.py §permission

## REQ an-ask-nobody-answers-is-denied-by-the-driver
WHEN an ask is not answered within its time plus a grace, the driver SHALL deny it and send `ask_end` (timeout), SHALL send the `ask` frame again every 30 seconds until then, and WHEN the worker goes away it SHALL deny what is in flight and ask no more.
enforced-by: tests/acp/test_client_asks.py::test_an_ask_nobody_answers_is_denied_at_its_deadline_and_resent_until_then, tests/acp/test_client_asks.py::test_a_person_has_what_the_gate_offered_up_to_five_minutes[shorter], tests/acp/test_client_asks.py::test_a_person_has_what_the_gate_offered_up_to_five_minutes[capped], tests/acp/test_client_asks.py::test_a_person_has_what_the_gate_offered_up_to_five_minutes[absent], tests/acp/test_client_asks.py::test_a_person_has_what_the_gate_offered_up_to_five_minutes[bool], tests/acp/test_client_asks.py::test_a_person_has_what_the_gate_offered_up_to_five_minutes[negative], tests/acp/test_client_control.py::test_asking_the_person_is_on_in_the_source, tests/acp/test_client_asks.py::test_a_worker_that_went_away_denies_the_ask_and_asks_no_more
origin: src/kraft/acp/asks.py

## REQ an-ask-that-ends-unanswered-is-ended
WHEN an ask ends with no answer (the agent withdraws it, a pause cancels it, the turn ends or the driver closes), the driver SHALL send `ask_end` once and answer the agent's request `cancelled`, and a turn's asks and allows SHALL be forgotten when it ends.
enforced-by: tests/acp/test_client_asks.py::test_an_ask_that_ends_unanswered_ends_with_ask_end[withdrawn], tests/acp/test_client_asks.py::test_an_ask_that_ends_unanswered_ends_with_ask_end[cancelled], tests/acp/test_client_asks.py::test_an_ask_that_ends_unanswered_ends_with_ask_end[closed], tests/acp/test_client_asks.py::test_an_ask_that_ends_unanswered_ends_with_ask_end[turn-ended], tests/acp/test_client_asks.py::test_a_turns_asks_and_allows_are_forgotten_when_it_ends, tests/acp/test_client_asks.py::test_an_open_agents_turn_that_ends_with_an_ask_out_ends_the_ask_with_the_turn
origin: src/kraft/acp/client.py §end_asks

## REQ an-allow-covers-the-input-shown
WHEN a call a person allowed runs with other input than the ask showed, whether on a completing or an in-progress update, the driver SHALL end the turn as a policy violation, and SHALL NOT when the input is the same or an update carries none.
enforced-by: tests/acp/test_client_asks_binding.py::test_an_allow_holds_only_for_the_input_that_was_shown[same-input], tests/acp/test_client_asks_binding.py::test_an_allow_holds_only_for_the_input_that_was_shown[changed-at-completion], tests/acp/test_client_asks_binding.py::test_an_allow_holds_only_for_the_input_that_was_shown[changed-at-in-progress], tests/acp/test_client_asks_binding.py::test_an_allow_holds_only_for_the_input_that_was_shown[changed-at-in-progress-and-restored-at-completion], tests/acp/test_client_asks_binding.py::test_an_allow_holds_only_for_the_input_that_was_shown[no-input], tests/acp/test_client_asks_binding.py::test_an_allow_holds_only_for_the_input_that_was_shown[added-key], tests/acp/test_client_asks_binding.py::test_a_bidi_character_is_written_out_so_it_cannot_disguise_what_was_shown
origin: src/kraft/acp/asks.py §changed

## REQ an-allow-is-once
An allow SHALL cover one call only: once the call ends, a later call that reuses its id is not held to the input the person saw.
enforced-by: tests/acp/test_client_asks_binding.py::test_an_allow_is_once
origin: src/kraft/acp/asks.py §release

## REQ an-entry-that-rewrites-input-keeps-asks-off
WHERE a `kind: acp` entry sets `asks: false`, no launch of it SHALL ask the person.
enforced-by: tests/acp/test_launch.py::test_an_entrys_asks_switch_reaches_the_launch_spec[default-on], tests/acp/test_launch.py::test_an_entrys_asks_switch_reaches_the_launch_spec[entry-off]
origin: src/kraft/acp/entry.py

## REQ the-probe-reports-input-that-changes-between-ask-and-run
WHEN an agent's input changes between its ask and its run, the conformance probe SHALL record a mismatch only if the entry has not set `asks: false`, and otherwise a note, so an entry kept off for its drift fails no nightly.
enforced-by: tests/acp/test_conformance.py::test_the_probe_reports_whether_rawinput_survives_from_the_ask_to_the_run[stable], tests/acp/test_conformance.py::test_the_probe_reports_whether_rawinput_survives_from_the_ask_to_the_run[drifts-and-asks-are-on], tests/acp/test_conformance.py::test_the_probe_reports_whether_rawinput_survives_from_the_ask_to_the_run[drifts-and-the-entry-keeps-asks-off], tests/acp/test_conformance.py::test_the_probe_reports_whether_rawinput_survives_from_the_ask_to_the_run[drifts-while-asking-is-dark]
origin: src/kraft/acp/conformance.py

## REQ an-allow-is-for-the-input-as-the-person-saw-it
WHEN a person allows a call whose input has changed while they decided, the driver SHALL answer the agent `reject_once`, never `allow_once`, and SHALL record the allow only once it answers `allow_once`. WHEN a call has no string id, the driver SHALL NOT ask. The digest is of exact JSON (`1` and `1.0` differ), so an agent that re-serialises its input fails closed.
enforced-by: tests/acp/test_client_asks_binding.py::test_an_allow_holds_only_for_the_input_that_was_shown[changed-during-the-hold], tests/acp/test_client_asks.py::test_a_call_that_cannot_be_answered_is_rejected_as_today_and_sends_no_frame[id-not-a-string], tests/acp/test_client_asks_binding.py::test_a_withdrawal_that_wins_leaves_no_allow_for_a_call_that_reuses_the_id
origin: src/kraft/acp/asks.py §accept

## REQ an-acp-ask-goes-to-the-person-only-for-an-unlisted-tool
WHEN an ACP agent asks to run a tool that is only missing from the turn's allowed tools, during a person's running turn on a local item whose desk can reach the driver, the gate SHALL answer that the person could decide it, and SHALL NOT for a tool in `deny_tools`, a hook-file edit, a grant, an unresolved policy, a call with no or oversized arguments, a session that is not a live local ACP escalation turn, or while the driver's switch is off.
enforced-by: tests/api/test_permission_ask.py::test_a_call_missing_from_the_allowlist_is_askable_and_writes_nothing, tests/api/test_permission_ask.py::test_a_call_that_is_several_tools_is_askable_when_none_is_denied, tests/api/test_permission_ask.py::test_anything_else_gets_the_policys_own_answer_and_its_event[asks-are-off], tests/api/test_permission_ask.py::test_anything_else_gets_the_policys_own_answer_and_its_event[the-caller-did-not-ask-to-ask], tests/api/test_permission_ask.py::test_anything_else_gets_the_policys_own_answer_and_its_event[denied-tool], tests/api/test_permission_ask.py::test_anything_else_gets_the_policys_own_answer_and_its_event[denied-also], tests/api/test_permission_ask.py::test_anything_else_gets_the_policys_own_answer_and_its_event[a-grant-allows-it], tests/api/test_permission_ask.py::test_anything_else_gets_the_policys_own_answer_and_its_event[no-allowlist-allows-it], tests/api/test_permission_ask.py::test_anything_else_gets_the_policys_own_answer_and_its_event[unresolved-policy], tests/api/test_permission_ask.py::test_anything_else_gets_the_policys_own_answer_and_its_event[not-an-acp-session], tests/api/test_permission_ask.py::test_anything_else_gets_the_policys_own_answer_and_its_event[a-remote-run], tests/api/test_permission_ask.py::test_anything_else_gets_the_policys_own_answer_and_its_event[the-session-is-not-live], tests/api/test_permission_ask.py::test_anything_else_gets_the_policys_own_answer_and_its_event[a-chain-task-not-an-escalation], tests/api/test_permission_ask.py::test_anything_else_gets_the_policys_own_answer_and_its_event[no-desk], tests/api/test_permission_ask.py::test_anything_else_gets_the_policys_own_answer_and_its_event[no-control-pipes], tests/api/test_permission_ask.py::test_anything_else_gets_the_policys_own_answer_and_its_event[the-desk-serves-another-turn], tests/api/test_permission_ask.py::test_anything_else_gets_the_policys_own_answer_and_its_event[empty-arguments], tests/api/test_permission_ask.py::test_anything_else_gets_the_policys_own_answer_and_its_event[arguments-too-big], tests/api/test_permission_ask.py::test_anything_else_gets_the_policys_own_answer_and_its_event[a-rule-not-a-tool-name], tests/api/test_permission_ask.py::test_the_shipped_switch_is_on_so_a_driver_that_asks_is_told_it_may
origin: src/kraft/api/routes/sessions.py §_may_ask

## REQ the-gate-says-askable-and-records-nothing
WHEN the gate finds a call askable, it SHALL write no event and no ask: only the driver's `ask` frame records one, so an agent that reaches the gate cannot raise an ask of its own.
enforced-by: tests/api/test_permission_ask.py::test_a_call_missing_from_the_allowlist_is_askable_and_writes_nothing
origin: src/kraft/api/routes/sessions.py §_permission

## REQ an-ask-is-recorded-when-its-frame-arrives
WHEN a driver's `ask` frame reaches its item's desk, the system SHALL record the ask with the exact input shown and append `agent_asking` in one write, without the arguments in the event, and a repeated frame SHALL change nothing.
enforced-by: tests/test_asks.py::test_a_frame_is_recorded_once_announced_and_timed, tests/store/test_asks.py::test_an_ask_is_recorded_once_with_agent_asking_and_no_arguments, tests/adapters/test_subprocess_asks.py::test_a_one_shot_turn_has_its_ask_recorded_and_its_answer_delivered, tests/test_supervisor_asks.py::test_an_open_agents_ask_frame_reaches_its_items_desk
origin: src/kraft/asks.py

## REQ a-frame-the-policy-would-not-ask-about-is-answered-by-policy
IF an `ask` frame is for a turn that is not running, or its input is not the canonical JSON of a non-empty object with the digest it carries, or the policy does not leave its call to a person, THEN the desk SHALL record no ask, answer the driver with a denial and record the refusal with `decided_by: policy`.
enforced-by: tests/test_asks.py::test_a_frame_that_does_not_hold_up_is_refused_by_policy[the-digest-is-not-the-arguments], tests/test_asks.py::test_a_frame_that_does_not_hold_up_is_refused_by_policy[not-the-canonical-text], tests/test_asks.py::test_a_frame_that_does_not_hold_up_is_refused_by_policy[not-an-object], tests/test_asks.py::test_a_frame_that_does_not_hold_up_is_refused_by_policy[empty-arguments], tests/test_asks.py::test_a_frame_that_does_not_hold_up_is_refused_by_policy[not-json], tests/test_asks.py::test_the_desk_asks_the_policy_again_whatever_the_driver_says, tests/test_asks.py::test_a_frame_for_a_turn_that_is_not_running_is_refused
origin: src/kraft/asks.py §_refusal

## REQ an-ask-expires-after-five-minutes-or-with-its-turn
WHEN an ask is five minutes old, its turn ends, a person stops or pauses it, or Kraft restarts, the system SHALL expire it, record who decided in a `permission_decision`, and answer the driver where it can.
enforced-by: tests/test_asks.py::test_a_frame_is_recorded_once_announced_and_timed, tests/store/test_asks.py::test_every_way_a_turn_ends_expires_its_asks_once[done], tests/store/test_asks.py::test_every_way_a_turn_ends_expires_its_asks_once[failed], tests/store/test_asks.py::test_every_way_a_turn_ends_expires_its_asks_once[restart], tests/store/test_asks.py::test_every_way_a_turn_ends_expires_its_asks_once[stop], tests/store/test_asks.py::test_every_way_a_turn_ends_expires_its_asks_once[pause], tests/store/test_asks.py::test_every_way_a_turn_ends_expires_its_asks_once[unknown], tests/store/test_asks.py::test_every_way_a_turn_ends_expires_its_asks_once[sweep], tests/store/test_asks.py::test_a_pending_ask_past_its_time_reads_as_expired_without_a_write, tests/api/test_startup_asks.py::test_a_restart_expires_every_ask_that_was_waiting, tests/adapters/test_subprocess_asks.py::test_the_desk_and_the_asks_of_a_launch_end_with_it, tests/test_asks.py::test_the_drivers_ask_end_ends_the_ask_and_says_why[withdrawn-withdrawn], tests/test_asks.py::test_the_drivers_ask_end_ends_the_ask_and_says_why[cancelled-stop], tests/test_asks.py::test_the_drivers_ask_end_ends_the_ask_and_says_why[timeout-timeout], tests/test_asks.py::test_the_drivers_ask_end_ends_the_ask_and_says_why[ended-turn]
origin: src/kraft/store/asks.py

## REQ the-first-answer-to-an-ask-wins
WHEN two answers arrive for one ask, the system SHALL accept the first, tell the driver after the write is committed, and refuse the other with 409 and the ask's state; WHEN the driver cannot be told, it SHALL rewrite the ask as expired by `lost` with a corrective decision.
enforced-by: tests/store/test_asks.py::test_the_first_answer_wins_and_names_who_and_where, tests/test_asks.py::test_a_person_answers_once_and_the_driver_is_told_after_the_commit, tests/test_asks.py::test_an_answer_the_driver_never_got_is_rewritten_as_lost[closed], tests/test_asks.py::test_an_answer_the_driver_never_got_is_rewritten_as_lost[refused], tests/api/test_asks.py::test_the_first_answer_wins_and_the_second_is_told_the_state
origin: src/kraft/store/asks.py §answer

## REQ a-late-answer-is-refused
IF an ask has expired, ended with its turn or been answered, THEN an answer SHALL be refused with 409 naming its state, and an ask the item does not have with 404.
enforced-by: tests/api/test_asks.py::test_a_late_answer_is_refused_as_expired, tests/api/test_asks.py::test_an_ask_of_another_item_or_no_ask_is_not_found, tests/store/test_asks.py::test_a_late_answer_is_refused_and_ends_the_ask_as_a_timeout, tests/test_asks.py::test_with_no_desk_an_ask_is_ended_not_answered
origin: src/kraft/api/routes/asks.py

## REQ an-answer-is-browser-only
The answer route SHALL refuse a request that carries a session, client or agent header or lacks what a browser sends, SHALL refuse a cross-site page, and SHALL NOT be reachable from a worker's channel.
enforced-by: tests/api/test_asks.py::test_only_a_browser_answers[a-worker-session], tests/api/test_asks.py::test_only_a_browser_answers[a-client], tests/api/test_asks.py::test_only_a_browser_answers[an-agents-shell], tests/api/test_asks.py::test_only_a_browser_answers[a-named-agent], tests/api/test_asks.py::test_only_a_browser_answers[nothing-a-browser-sends], tests/api/test_asks.py::test_only_a_browser_answers[curl], tests/api/test_asks.py::test_a_cross_site_page_cannot_answer, tests/api/test_asks.py::test_the_answer_route_is_not_one_a_worker_can_reach
origin: src/kraft/api/routes/asks.py

## REQ an-ask-puts-the-chat-in-the-asking-state
WHILE an ask is pending and in time, the item's chat state SHALL be `asking`, after `taken_over` and before `working`, and each turn's asks SHALL be listed with who decided them, and only a turn the agent asked in SHALL carry the key.
enforced-by: tests/api/test_board_chat.py::test_the_chat_state_takes_the_first_fact_that_holds[an-ask-over-the-running-turn], tests/api/test_board_chat.py::test_the_chat_state_takes_the_first_fact_that_holds[an-ask-over-everything-but-a-takeover], tests/api/test_board_chat.py::test_the_chat_state_takes_the_first_fact_that_holds[a-takeover-over-an-ask], tests/test_chat_view_asks.py::test_a_turn_with_no_ask_has_no_asks_key_so_the_payload_is_as_it_was, tests/test_chat_view_asks.py::test_an_ask_is_shown_with_what_was_asked_and_who_decided
origin: src/kraft/api/routes/board.py §chat_state

## REQ a-decision-names-who-decided
WHEN a person, the clock, a turn's end or the policy decides an ask, the `permission_decision` SHALL carry `decided_by`, and a decision of the gate itself SHALL carry none.
enforced-by: tests/store/test_asks.py::test_the_first_answer_wins_and_names_who_and_where, tests/test_asks.py::test_a_frame_that_does_not_hold_up_is_refused_by_policy[empty-arguments], tests/api/test_permission_ask.py::test_anything_else_gets_the_policys_own_answer_and_its_event[no-allowlist-allows-it]
origin: src/kraft/store/asks.py

## REQ a-pending-ask-counts-under-needs-you
WHILE an ask is pending and in time, the item's display status SHALL be `needs_you` on the list, on the detail and on its parent's detail, ahead of the escalation that is running, and an archive or a takeover SHALL still outrank it.
enforced-by: tests/api/test_board_display.py::test_an_item_whose_agent_asks_needs_you_whatever_it_is_otherwise_doing[idle-active], tests/api/test_board_display.py::test_an_item_whose_agent_asks_needs_you_whatever_it_is_otherwise_doing[escalating-active], tests/api/test_board_display.py::test_an_item_whose_agent_asks_needs_you_whatever_it_is_otherwise_doing[idle-waiting], tests/api/test_board_display.py::test_an_item_whose_agent_asks_needs_you_whatever_it_is_otherwise_doing[escalating-waiting], tests/api/test_board_display.py::test_an_item_whose_agent_asks_needs_you_whatever_it_is_otherwise_doing[idle-rate_limited], tests/api/test_board_display.py::test_an_item_whose_agent_asks_needs_you_whatever_it_is_otherwise_doing[escalating-rate_limited], tests/api/test_board_display.py::test_an_item_whose_agent_asks_needs_you_whatever_it_is_otherwise_doing[idle-queued], tests/api/test_board_display.py::test_an_item_whose_agent_asks_needs_you_whatever_it_is_otherwise_doing[escalating-queued], tests/api/test_board_display.py::test_an_item_whose_agent_asks_needs_you_whatever_it_is_otherwise_doing[idle-blocked], tests/api/test_board_display.py::test_an_item_whose_agent_asks_needs_you_whatever_it_is_otherwise_doing[escalating-blocked], tests/api/test_board_display.py::test_an_item_whose_agent_asks_needs_you_whatever_it_is_otherwise_doing[idle-paused], tests/api/test_board_display.py::test_an_item_whose_agent_asks_needs_you_whatever_it_is_otherwise_doing[escalating-paused], tests/api/test_board_display.py::test_an_item_whose_agent_asks_needs_you_whatever_it_is_otherwise_doing[idle-completed], tests/api/test_board_display.py::test_an_item_whose_agent_asks_needs_you_whatever_it_is_otherwise_doing[escalating-completed], tests/api/test_board_display.py::test_an_item_whose_agent_asks_needs_you_whatever_it_is_otherwise_doing[idle-abandoned], tests/api/test_board_display.py::test_an_item_whose_agent_asks_needs_you_whatever_it_is_otherwise_doing[escalating-abandoned], tests/api/test_board_display.py::test_an_item_whose_agent_asks_needs_you_whatever_it_is_otherwise_doing[idle-needs_human], tests/api/test_board_display.py::test_an_item_whose_agent_asks_needs_you_whatever_it_is_otherwise_doing[escalating-needs_human], tests/api/test_board_display.py::test_an_ask_does_not_outrank_an_archive_or_a_takeover[archived], tests/api/test_board_display.py::test_an_ask_does_not_outrank_an_archive_or_a_takeover[taken-over], tests/api/test_asks.py::test_a_pending_ask_counts_under_needs_you_on_the_list_and_the_detail_until_it_is_answered
origin: src/kraft/item_rules.py §display_status

## REQ an-ask-is-a-card-with-the-arguments-and-two-answers
WHEN the chat holds an ask, it SHALL show a card with Kraft's resolved tool name, why it asked, the exact arguments as plain text (in a full-screen sheet on the phone) and a countdown, SHALL answer Allow once and Deny with the digest of the arguments shown, SHALL say who decided a decided card and from which device, SHALL read the chat again when the answer is refused, and SHALL NOT send a message while the chat is asking.
enforced-by: frontend/src/ng/chat/AskCard.test.tsx::an ask on a laptop, frontend/src/ng/chat/AskCard.test.tsx::a decided ask, frontend/src/ng/chat/AskCard.test.tsx::an ask on the phone, frontend/src/ng/chat/ask.test.ts::a card's clock, frontend/src/ng/chat/ask.test.ts::this browser's id, frontend/src/ng/chat/forItem.test.ts::the chat's calls on a work item
origin: frontend/src/ng/chat/AskCard.tsx

## REQ an-ask-is-a-toast-until-it-is-decided
WHILE an item's chat is asking and not open in front of the person, the app SHALL show a toast with an Open the chat action that has no timer and no dismiss and is not counted against the toast limit, and a decision of an ask SHALL read the item again, as the ask itself does.
enforced-by: frontend/src/ng/chat/AskToasts.test.tsx::the ask toast on the desktop, frontend/src/ng/chat/AskToasts.test.tsx::the ask toast on the phone, frontend/src/store.test.ts::applyEvent
origin: frontend/src/ng/chat/AskToasts.tsx

## REQ a-person-is-told-of-an-ask-and-a-reply
WHEN a person's turn ends without a Stop or a restart, the system SHALL append `agent_replied` with its `status` in the exit's own transaction, and a failed turn SHALL count; an automatic turn, a Stop and a restart SHALL write none. A browser SHALL offer `agent_asking` and `agent_replied` on by default and its alert SHALL open the chat.
enforced-by: tests/store/test_sessions_replied.py::test_agent_replied_is_written_for_a_persons_turn_that_ended_on_its_own[person-done], tests/store/test_sessions_replied.py::test_agent_replied_is_written_for_a_persons_turn_that_ended_on_its_own[person-failed], tests/store/test_sessions_replied.py::test_agent_replied_is_written_for_a_persons_turn_that_ended_on_its_own[automatic-turn], tests/store/test_sessions_replied.py::test_agent_replied_is_written_for_a_persons_turn_that_ended_on_its_own[restart], tests/store/test_sessions_replied.py::test_agent_replied_is_not_written_for_a_turn_a_stop_ended, tests/store/test_sessions_replied.py::test_agent_replied_is_not_written_for_a_session_that_is_not_an_escalation_turn, frontend/src/browserNotify.test.ts::the chat's events
origin: src/kraft/store/sessions.py §_record_reply

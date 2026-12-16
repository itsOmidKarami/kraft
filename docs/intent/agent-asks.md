# Intent: asking the person

When an agent asks to run a tool the task's tools do not list, Kraft may put the call to the
person instead of rejecting it. This file holds the driver's half: what it sends, what its
answer is bound to, and what it does when nobody can answer.

## REQ an-ask-the-driver-cannot-send-is-answered-by-policy
IF the person could not be asked or could not answer (asking is off, the entry sets `asks: false`, no control channel is live or it was lost, the agent offers no `allow_once`, the call has no input to show, or the gate did not call it askable), THEN the driver SHALL answer the agent by policy as it did before, without sending an `ask` frame, and SHALL NOT tell the gate it could ask.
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
enforced-by: tests/acp/test_client_asks.py::test_an_ask_nobody_answers_is_denied_at_its_deadline_and_resent_until_then, tests/acp/test_client_asks.py::test_a_person_has_what_the_gate_offered_up_to_five_minutes[shorter], tests/acp/test_client_asks.py::test_a_person_has_what_the_gate_offered_up_to_five_minutes[capped], tests/acp/test_client_asks.py::test_a_person_has_what_the_gate_offered_up_to_five_minutes[absent], tests/acp/test_client_asks.py::test_a_person_has_what_the_gate_offered_up_to_five_minutes[bool], tests/acp/test_client_asks.py::test_a_person_has_what_the_gate_offered_up_to_five_minutes[negative], tests/acp/test_client_control.py::test_asking_the_person_ships_dark, tests/acp/test_client_asks.py::test_a_worker_that_went_away_denies_the_ask_and_asks_no_more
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
WHEN an agent's input changes between its ask and its run, the conformance probe SHALL record a mismatch only if asking the person is on and the entry has not set `asks: false`, and otherwise a note, so a drift fails no nightly while asking is dark.
enforced-by: tests/acp/test_conformance.py::test_the_probe_reports_whether_rawinput_survives_from_the_ask_to_the_run[stable], tests/acp/test_conformance.py::test_the_probe_reports_whether_rawinput_survives_from_the_ask_to_the_run[drifts-and-asks-are-on], tests/acp/test_conformance.py::test_the_probe_reports_whether_rawinput_survives_from_the_ask_to_the_run[drifts-and-the-entry-keeps-asks-off], tests/acp/test_conformance.py::test_the_probe_reports_whether_rawinput_survives_from_the_ask_to_the_run[drifts-while-asking-is-dark]
origin: src/kraft/acp/conformance.py

## REQ an-allow-is-for-the-input-as-the-person-saw-it
WHEN a person allows a call whose input has changed while they decided, the driver SHALL answer the agent `reject_once`, never `allow_once`, and SHALL record the allow only once it answers `allow_once`. WHEN a call has no string id, the driver SHALL NOT ask. The digest is of exact JSON (`1` and `1.0` differ), so an agent that re-serialises its input fails closed.
enforced-by: tests/acp/test_client_asks_binding.py::test_an_allow_holds_only_for_the_input_that_was_shown[changed-during-the-hold], tests/acp/test_client_asks.py::test_a_call_that_cannot_be_answered_is_rejected_as_today_and_sends_no_frame[id-not-a-string], tests/acp/test_client_asks_binding.py::test_a_withdrawal_that_wins_leaves_no_allow_for_a_call_that_reuses_the_id
origin: src/kraft/acp/asks.py §accept

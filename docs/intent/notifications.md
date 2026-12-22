# Notifications

The webhook `notify.py` sends when a work item needs a person: which events it
sends, and when it sends them.

## REQ notify-default-subscription-is-the-two-stops
The system SHALL subscribe a `notify.yaml` that names no `events` to `gate_requested`, `work_item_needs_human`, `agent_role_requested` and `agent_role_ask_handed_to_person` and to no other event type.
enforced-by: tests/test_notify.py::test_notify_yaml_loads_with_every_missing_key_defaulted[no-file], tests/test_notify.py::test_notify_yaml_loads_with_every_missing_key_defaulted[partial-file]
origin: src/kraft/config.py §Notify

## REQ notify-sends-only-subscribed-types
WHERE notifications are on with a webhook URL, the notifier SHALL send an event only when `notify.yaml`'s `events` names its type.
enforced-by: tests/test_notify.py::test_a_subscription_sends_its_types_and_no_others[a-chosen-type-instead-of-the-defaults], tests/test_notify.py::test_a_subscription_sends_its_types_and_no_others[none], tests/test_notify.py::test_fires_on_nothing_else_across_every_emitted_type
origin: src/kraft/notify.py §_should_send

## REQ notify-sends-nothing-it-cannot-send
IF notifications are off, have no webhook URL, or `notify.yaml` can't be read, THEN the notifier SHALL send nothing, SHALL record no `notification_failed`, and SHALL still move its cursor past the events.
enforced-by: tests/test_notify.py::test_a_notify_yaml_that_cannot_send_sends_nothing_and_keeps_up[disabled], tests/test_notify.py::test_a_notify_yaml_that_cannot_send_sends_nothing_and_keeps_up[enabled-without-a-url], tests/test_notify.py::test_a_notify_yaml_that_cannot_send_sends_nothing_and_keeps_up[malformed-yaml], tests/test_notify.py::test_a_notify_yaml_that_cannot_send_sends_nothing_and_keeps_up[malformed-base-url]
origin: src/kraft/notify.py §_should_send

## REQ notify-sends-on-the-commit-that-writes-the-event
WHEN an event of a subscribed type is committed, the notifier SHALL send one message for it on that commit's wake, without waiting for a later event.
enforced-by: tests/test_notify.py::test_a_stop_sends_one_message_that_links_to_the_item[gate-requested], tests/test_notify.py::test_a_stop_sends_one_message_that_links_to_the_item[needs-human-has-no-gate], tests/test_notify.py::test_the_notifier_is_on_the_commit_fan_out
origin: src/kraft/notify.py §_run

## REQ notify-sends-what-it-missed-before-its-first-wake
WHEN the notifier starts from a cursor its caller took earlier, it SHALL send the subscribed events committed since that cursor without waiting for a commit.
enforced-by: tests/test_notify.py::test_start_honours_a_passed_cursor_instead_of_a_fresh_max_seq
origin: src/kraft/notify.py §start

## REQ notify-coalesces-per-item-family
WHEN a subscribed event is committed for a work item within the coalescing window (`COALESCE_SECONDS`) of a message of the same kind (a stop, or a chat event) sent for that item or for another item of its slice family, the notifier SHALL send nothing for it; a message of the other kind SHALL not hold it back, and a held event counts as no message.
enforced-by: tests/test_notify_chat.py::test_the_window_is_per_item_family_and_kind[an-ask-after-a-stop-is-not-dropped], tests/test_notify_chat.py::test_the_window_is_per_item_family_and_kind[a-stop-after-an-ask-is-not-dropped], tests/test_notify_chat.py::test_the_window_is_per_item_family_and_kind[another-item-has-its-own-window], tests/test_notify.py::test_stops_in_one_window_coalesce_per_item[one-item-two-stops], tests/test_notify.py::test_stops_in_one_window_coalesce_per_item[two-items], tests/test_notify.py::test_stops_in_one_window_coalesce_per_item[slice-children-stopping-together-fold-into-one], tests/test_notify.py::test_stops_in_one_window_coalesce_per_item[parent-and-child-share-one-window], tests/test_notify.py::test_stops_in_one_window_coalesce_per_item[family-stops-outside-the-window-each-send], tests/test_notify_held.py::test_a_held_page_takes_no_coalescing_window[hand-back-after-held], tests/test_notify_held.py::test_a_held_page_takes_no_coalescing_window[needs-human-after-held]
origin: src/kraft/notify.py §_should_send

## REQ notify-never-sends-events-from-before-it-started
WHEN the notifier starts, it SHALL NOT send an event committed before its start cursor.
enforced-by: tests/test_notify.py::test_startup_does_not_replay_events_older_than_the_process
origin: src/kraft/notify.py §start

## REQ role-request-page-ignores-drift-switch
WHERE notifications are on with a webhook URL and `agent_role_requested` is in `events`, the notifier SHALL send a role request's page whether or not `kraft_default` is on.
enforced-by: tests/test_notify_roles.py::test_a_role_request_notice_follows_the_events_list[subscribed], tests/test_notify_roles.py::test_a_role_request_notice_follows_the_events_list[kraft-default-off-still-sends], tests/test_notify_roles.py::test_a_role_request_notice_follows_the_events_list[not-subscribed]
origin: src/kraft/notify.py §_send_notice

## REQ notify-chat-events-are-opt-in-and-link-to-the-chat
WHERE `notify.yaml` names `agent_asking` or `agent_replied`, the notifier SHALL send it with a `url` ending in `?chat=1` and no tool or arguments in the body, and a `notify.yaml` that names no `events` SHALL send neither.
enforced-by: tests/test_notify_chat.py::test_the_default_subscription_sends_neither_chat_event, tests/test_notify_chat.py::test_a_subscribed_chat_event_links_to_the_chat_and_says_nothing_of_the_call[asking], tests/test_notify_chat.py::test_a_subscribed_chat_event_links_to_the_chat_and_says_nothing_of_the_call[replied], tests/test_notify_chat.py::test_a_stop_still_links_to_the_item
origin: src/kraft/notify.py §_body

## REQ notify-holds-a-gate-page-while-an-agent-has-it
WHILE a listening agent holds a grant for a gate and `agent_role_ask_handed_to_person` is subscribed, the notifier SHALL hold that gate's `gate_requested` page, and SHALL send it at once when the hand-back is not subscribed.
enforced-by: tests/test_notify_held.py::test_a_gate_request_is_held_only_while_an_agent_has_it[held-while-an-agent-has-it], tests/test_notify_held.py::test_a_gate_request_is_held_only_while_an_agent_has_it[no-agent-sends], tests/test_notify_held.py::test_a_gate_request_is_held_only_while_an_agent_has_it[custom-list-without-hand-back-sends], tests/test_notify_held.py::test_a_gate_request_is_held_only_while_an_agent_has_it[no-hook-as-today], tests/test_role_asks.py::test_holds_page[auto-gate-off-sends], tests/test_role_asks.py::test_holds_page[no-listening-grantee-sends], tests/test_role_asks.py::test_holds_page[listening-grantee-holds]
origin: src/kraft/role_asks.py §holds_page

## REQ notify-holds-a-gate-page-while-its-reviewer-decides
WHILE a gate's own reviewer is about to decide it, with no delay set, the notifier SHALL hold that gate's `gate_requested` page, SHALL send it when the review ends with the gate left to the person or when a minute passed with no reviewer running, and SHALL drop it when the gate closes. A server that starts with such a review unfinished SHALL hold the page again.
enforced-by: tests/test_role_asks_tick.py::test_a_page_waits_for_a_reviewer_that_decides[it-decides], tests/test_role_asks_tick.py::test_a_page_waits_for_a_reviewer_that_decides[it-checks-first], tests/test_role_asks_tick.py::test_a_page_waits_for_a_reviewer_that_decides[auto-gate-off], tests/test_role_asks_tick.py::test_a_page_waits_for_a_reviewer_that_decides[the-person-goes-first], tests/test_role_asks_tick.py::test_a_page_held_for_a_reviewer_goes_out_when_the_gate_is_left_to_the_person[still-reviewing], tests/test_role_asks_tick.py::test_a_page_held_for_a_reviewer_goes_out_when_the_gate_is_left_to_the_person[undecided], tests/test_role_asks_tick.py::test_a_page_held_for_a_reviewer_goes_out_when_the_gate_is_left_to_the_person[no-reviewer-running], tests/test_role_asks_tick.py::test_a_held_page_with_an_ask_or_a_decision_is_dropped_not_sent[person-decided], tests/api/test_startup_held_pages.py::test_a_restart_during_a_review_still_owes_the_person_its_page
origin: src/kraft/role_asks.py §_reviewer_decides

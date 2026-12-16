# Item timeline

The item page can show an item as it was at an earlier moment. The server folds the event log
once, with the same rules the live page uses.

## REQ timeline-last-frame-equals-the-item-detail
WHEN an item's events are folded, the system SHALL give a last frame whose status, stop, pending gate, gate rounds and sessions equal what the item detail answers.
enforced-by: tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[send-back], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[needs-you-stop], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[ci-wait], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[pause-and-resume], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[rate-limit], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[skip], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[takeover], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[blocked-then-released], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[escalation-no-session-row], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[escalation-running-session], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[waiting-with-a-reason-then-reentered], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_at_every_gate_of_a_walked_item
origin: src/kraft/timeline.py

## REQ timeline-row-follows-every-status-writer
WHEN the store writes an item's status, stop kind, node or retry time, the system SHALL rebuild the same row from the item's events.
enforced-by: tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[stop-and-resume], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[wait-and-reenter], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[rate-limit-and-reenter], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[waiting-on-slices], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[pause-and-resume], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[blocked-by-dependency], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[gate-send-back-and-approve], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[reject-without-reopening], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[skip], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[queue-and-put-back], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[dequeue], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[overtaken-hold], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[block-and-release], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[paused-by-broken-base], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[slice-cascade-pause-and-wake], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[takeover], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[complete-archive-restore], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[complete-then-abandon], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[cancel-after-complete], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[cancel], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[complete-by-hand], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[abandon], tests/test_timeline_writers.py::test_a_gate_decision_held_for_the_checkout_folds_to_queued[approve], tests/test_timeline_writers.py::test_a_gate_decision_held_for_the_checkout_folds_to_queued[reject], tests/test_timeline_writers.py::test_a_dequeue_names_the_status_the_item_went_back_to[paused], tests/test_timeline_writers.py::test_a_dequeue_names_the_status_the_item_went_back_to[needs_human]
origin: src/kraft/timeline.py

## REQ timeline-cuts-frames-at-write-boundaries
WHEN events follow each other by less than the write gap, the system SHALL make one frame of them.
enforced-by: tests/test_timeline.py::test_events_of_one_write_make_one_frame[one-write], tests/test_timeline.py::test_events_of_one_write_make_one_frame[two-writes]
origin: src/kraft/timeline.py

## REQ timeline-keeps-a-visit-for-a-node-entered-within-one-write
WHEN a node is entered less than the write gap after another, the system SHALL still make a visit of it.
enforced-by: tests/test_timeline.py::test_nodes_entered_within_one_write_still_make_a_visit_each
origin: src/kraft/timeline.py

## REQ timeline-merges-restarts-into-one-visit
WHEN a node restarts while it waits, the system SHALL keep it as one visit.
enforced-by: tests/test_timeline.py::test_restarts_of_one_node_while_it_waits_merge_into_one_visit
origin: src/kraft/timeline.py

## REQ timeline-marks-a-send-back
WHEN a node is visited again after a later node ran, the system SHALL mark that visit as a send-back.
enforced-by: tests/test_timeline.py::test_a_node_visited_again_after_a_later_one_ran_is_a_send_back
origin: src/kraft/timeline.py

## REQ timeline-skips-unknown-event-types
IF an event type is not in the vocabulary, THEN the system SHALL skip it without an error.
enforced-by: tests/test_timeline.py::test_unknown_event_types_are_skipped_and_never_an_error
origin: src/kraft/timeline.py

## REQ timeline-reads-an-item-filed-before-the-state-record
WHEN an item's log has no state record, the system SHALL infer its status from the event that follows.
enforced-by: tests/test_timeline.py::test_without_the_new_fields_the_fold_shows_what_an_old_item_shows[claimed-by-resume], tests/test_timeline.py::test_without_the_new_fields_the_fold_shows_what_an_old_item_shows[wait-reentered-then-the-node-starts], tests/test_timeline.py::test_without_the_new_fields_the_fold_shows_what_an_old_item_shows[rejection-reopened], tests/test_timeline.py::test_without_the_new_fields_the_fold_shows_what_an_old_item_shows[filed-queued-then-started], tests/test_timeline.py::test_without_the_new_fields_the_fold_shows_what_an_old_item_shows[take-queued-put-back-to-paused], tests/test_timeline.py::test_without_the_new_fields_the_fold_shows_what_an_old_item_shows[take-queued-put-back-to-needs-human], tests/test_timeline.py::test_without_the_new_fields_the_fold_shows_what_an_old_item_shows[one-off-chain-approved], tests/test_timeline.py::test_without_the_new_fields_the_fold_shows_what_an_old_item_shows[chain-loaded], tests/test_timeline.py::test_without_the_new_fields_the_fold_shows_what_an_old_item_shows[stood-at-the-restart-node]
origin: src/kraft/timeline.py

## REQ timeline-cache-follows-the-last-event
WHEN an item's events change, the system SHALL answer the timeline afresh, and while they do not it SHALL answer from the cache.
enforced-by: tests/api/test_timeline.py::test_an_unchanged_item_is_answered_from_the_cache_and_an_event_ends_it
origin: src/kraft/api/routes/timeline.py

## REQ timeline-does-not-cache-an-answer-the-clock-can-change
WHILE an answer still depends on the escalation launch window, the system SHALL NOT cache it.
enforced-by: tests/api/test_timeline.py::test_only_an_answer_that_cannot_change_with_the_clock_is_cached[launch-window-open], tests/api/test_timeline.py::test_only_an_answer_that_cannot_change_with_the_clock_is_cached[settled]
origin: src/kraft/api/routes/timeline.py

## REQ timeline-folds-the-rest-of-the-log-when-an-old-event-is-unreadable
IF an old event lacks a key or names a status the system does not know, THEN the system SHALL still fold the rest of the log, reading the key as absent and skipping a state record or a dequeue whose status it does not know.
enforced-by: tests/test_timeline.py::test_an_event_that_lacks_a_key_or_names_a_status_that_does_not_exist_never_fails_the_fold[session-without-round-or-attempt], tests/test_timeline.py::test_an_event_that_lacks_a_key_or_names_a_status_that_does_not_exist_never_fails_the_fold[session-exit-without-a-status], tests/test_timeline.py::test_an_event_that_lacks_a_key_or_names_a_status_that_does_not_exist_never_fails_the_fold[session-without-an-id], tests/test_timeline.py::test_an_event_that_lacks_a_key_or_names_a_status_that_does_not_exist_never_fails_the_fold[scope-skipped-without-a-path], tests/test_timeline.py::test_an_event_that_lacks_a_key_or_names_a_status_that_does_not_exist_never_fails_the_fold[node-skipped-without-a-node], tests/test_timeline.py::test_an_event_that_lacks_a_key_or_names_a_status_that_does_not_exist_never_fails_the_fold[node-started-without-a-node], tests/test_timeline.py::test_an_event_that_lacks_a_key_or_names_a_status_that_does_not_exist_never_fails_the_fold[gate-requested-without-a-gate], tests/test_timeline.py::test_an_event_that_lacks_a_key_or_names_a_status_that_does_not_exist_never_fails_the_fold[state-recorded-without-a-status], tests/test_timeline.py::test_an_event_that_lacks_a_key_or_names_a_status_that_does_not_exist_never_fails_the_fold[state-recorded-with-a-status-that-does-not-exist], tests/test_timeline.py::test_an_event_that_lacks_a_key_or_names_a_status_that_does_not_exist_never_fails_the_fold[rejection-to-a-status-that-does-not-exist], tests/test_timeline.py::test_an_event_that_lacks_a_key_or_names_a_status_that_does_not_exist_never_fails_the_fold[created-with-a-status-that-does-not-exist], tests/test_timeline.py::test_an_event_that_lacks_a_key_or_names_a_status_that_does_not_exist_never_fails_the_fold[dequeued-to-a-status-that-does-not-exist], tests/test_timeline.py::test_an_event_that_lacks_a_key_or_names_a_status_that_does_not_exist_never_fails_the_fold[stop-without-a-reason], tests/test_timeline.py::test_an_event_that_lacks_a_key_or_names_a_status_that_does_not_exist_never_fails_the_fold[stop-without-a-kind-is-a-failure], tests/test_timeline.py::test_an_event_that_lacks_a_key_or_names_a_status_that_does_not_exist_never_fails_the_fold[stop-without-a-kind-asking-a-question], tests/test_timeline.py::test_an_event_that_lacks_a_key_or_names_a_status_that_does_not_exist_never_fails_the_fold[stop-without-a-kind-over-budget], tests/test_timeline.py::test_an_event_that_lacks_a_key_or_names_a_status_that_does_not_exist_never_fails_the_fold[stop-without-a-kind-at-a-cap], tests/test_timeline.py::test_an_event_that_lacks_a_key_or_names_a_status_that_does_not_exist_never_fails_the_fold[stop-over-when-the-item-resumes], tests/test_timeline.py::test_an_event_that_lacks_a_key_or_names_a_status_that_does_not_exist_never_fails_the_fold[gate-requested-over-a-stop-keeps-its-kind], tests/test_timeline.py::test_without_the_new_fields_the_fold_shows_what_an_old_item_shows[session-created-with-only-its-ids], tests/test_timeline.py::test_without_the_new_fields_the_fold_shows_what_an_old_item_shows[rejection-to-a-status-that-does-not-exist]
origin: src/kraft/timeline.py

## REQ timeline-frame-names-its-place-among-the-items-events
WHEN a frame, a tick or the end of a span names an event, the system SHALL also give that event's 1-based place among the item's events.
enforced-by: tests/test_timeline.py::test_each_frame_names_its_ordinal_among_the_items_events_whatever_the_seqs_and_the_frames, tests/test_timeline.py::test_a_plan_task_start_is_a_tick
origin: src/kraft/timeline.py

## REQ timeline-sends-the-heavy-keys-only-when-they-change
WHEN a frame changes none of the gate rounds, node passes, skipped paths or sessions, the system SHALL leave them out of the frame.
enforced-by: tests/test_timeline.py::test_a_frame_that_changes_none_of_the_heavy_keys_sends_none_of_them, tests/test_timeline.py::test_compact_frames_carry_only_the_sessions_that_changed_and_expand_back
origin: src/kraft/timeline.py

## REQ timeline-only-an-ending-event-changes-an-ended-item
WHILE an item has ended, the system SHALL let only an ending event change its status.
enforced-by: tests/test_timeline_writers.py::test_each_ending_event_alone_ends_an_item_that_ended_and_a_later_write_does_not[abandoned], tests/test_timeline_writers.py::test_each_ending_event_alone_ends_an_item_that_ended_and_a_later_write_does_not[completed], tests/test_timeline_writers.py::test_each_ending_event_alone_ends_an_item_that_ended_and_a_later_write_does_not[by-hand], tests/test_timeline_writers.py::test_each_ending_event_alone_ends_an_item_that_ended_and_a_later_write_does_not[cancelled], tests/test_timeline_writers.py::test_each_ending_event_alone_ends_an_item_that_ended_and_a_later_write_does_not[later-write-refused], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[resume-after-complete]
origin: src/kraft/timeline.py

## REQ timeline-cache-is-bounded-by-the-events-it-holds
WHILE the cached answers hold more events than the budget, the system SHALL drop the oldest, and it SHALL NOT keep an answer that is over the budget alone.
enforced-by: tests/api/test_timeline.py::test_the_cache_is_bounded_by_the_events_it_holds_and_not_only_by_how_many_items
origin: src/kraft/api/routes/timeline.py

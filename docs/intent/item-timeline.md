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

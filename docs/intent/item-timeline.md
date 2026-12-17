# Item timeline

The item page can show an item as it was at an earlier moment. The server folds the event log
once, with the same rules the live page uses.

## REQ timeline-last-frame-equals-the-item-detail
WHEN an item's events are folded, the system SHALL give a last frame whose status, stop, pending gate, gate rounds and sessions equal what the item detail answers.
enforced-by: tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[send-back], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[needs-you-stop], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[ci-wait], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[pause-and-resume], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[rate-limit], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[skip], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[takeover], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[blocked-then-released], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[escalation-no-session-row], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[escalation-running-session], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[waiting-with-a-reason-then-reentered], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[chain-revision], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[fork], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_after_every_step[slice-group], tests/api/test_timeline_oracle.py::test_the_last_frame_equals_the_item_detail_at_every_gate_of_a_walked_item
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
WHEN a frame, a tick or the end of a span names an event of the item, the system SHALL also give that event's 1-based place among the item's events.
enforced-by: tests/test_timeline.py::test_each_frame_names_its_ordinal_among_the_items_events_whatever_the_seqs_and_the_frames, tests/test_timeline.py::test_a_plan_task_start_is_a_tick
origin: src/kraft/timeline.py

## REQ timeline-sends-the-heavy-keys-only-when-they-change
WHEN a frame changes none of the gate rounds, node passes, skipped paths, chain, overrides or sessions, the system SHALL leave them out of the frame, and for a slice group SHALL send only the children that changed.
enforced-by: tests/test_timeline.py::test_a_frame_that_changes_none_of_the_heavy_keys_sends_none_of_them, tests/test_timeline.py::test_compact_frames_carry_only_the_sessions_that_changed_and_expand_back, tests/test_timeline_chain.py::test_each_frame_carries_the_chain_of_its_event_and_sends_it_only_when_it_changes, tests/test_timeline_groups.py::test_a_group_frame_sends_only_the_children_that_changed_and_expand_restores_the_rest
origin: src/kraft/timeline.py

## REQ timeline-only-an-ending-event-changes-an-ended-item
WHILE an item has ended, the system SHALL let only an ending event change its status.
enforced-by: tests/test_timeline_writers.py::test_each_ending_event_alone_ends_an_item_that_ended_and_a_later_write_does_not[abandoned], tests/test_timeline_writers.py::test_each_ending_event_alone_ends_an_item_that_ended_and_a_later_write_does_not[completed], tests/test_timeline_writers.py::test_each_ending_event_alone_ends_an_item_that_ended_and_a_later_write_does_not[by-hand], tests/test_timeline_writers.py::test_each_ending_event_alone_ends_an_item_that_ended_and_a_later_write_does_not[cancelled], tests/test_timeline_writers.py::test_each_ending_event_alone_ends_an_item_that_ended_and_a_later_write_does_not[later-write-refused], tests/test_timeline_writers.py::test_the_row_folded_from_the_events_equals_the_row_after_every_write[resume-after-complete]
origin: src/kraft/timeline.py

## REQ timeline-cache-is-bounded-by-the-events-it-holds
WHILE the cached answers hold more events than the budget, the system SHALL drop the oldest, and it SHALL NOT keep an answer that is over the budget alone.
enforced-by: tests/api/test_timeline.py::test_the_cache_is_bounded_by_the_events_it_holds_and_not_only_by_how_many_items
origin: src/kraft/api/routes/timeline.py

## REQ timeline-draws-the-chain-as-it-stood
WHEN a retry or a chain write replaced the chain an item runs, the system SHALL give each frame the chain the item ran at that event, and the chain before a retry that carried an override SHALL be the one before the override.
enforced-by: tests/test_timeline_chain.py::test_each_frame_carries_the_chain_of_its_event_and_sends_it_only_when_it_changes, tests/test_timeline_chain.py::test_the_send_back_rule_reads_the_chain_as_it_stood_when_the_node_was_entered_again, tests/test_timeline_chain.py::test_a_fork_takes_over_after_its_after_seq_and_the_chain_before_it_is_the_forks_copy, tests/test_timeline_chain.py::test_a_revision_then_a_fork_reads_the_forks_copy_for_the_chain_between_them, tests/test_timeline_chain.py::test_a_write_that_recorded_nothing_right_after_a_fork_keeps_the_forks_copy_and_makes_no_gap, tests/test_timeline_chain.py::test_a_retry_with_an_override_draws_the_chain_before_it_from_the_intake_chain, tests/test_timeline_chain.py::test_a_second_retry_with_an_override_draws_the_chain_before_it_from_the_first_forks_copy, tests/test_timeline_chain.py::test_a_retry_with_an_override_and_no_known_chain_before_it_says_so[no-intake-column], tests/test_timeline_chain.py::test_a_retry_with_an_override_and_no_known_chain_before_it_says_so[unreadable-intake-column], tests/test_timeline_chain.py::test_a_revision_after_a_fork_prefers_the_chain_it_recorded_as_replaced, tests/api/test_timeline_oracle.py::test_the_chain_as_it_stood_across_a_revision_a_fork_and_another_revision
origin: src/kraft/timeline_chain.py

## REQ timeline-lists-the-chain-changes
WHEN a write replaced the chain an item runs, the system SHALL list it among the answer's changes with the event that made it, and a retry SHALL be listed even when no event follows its fork.
enforced-by: tests/test_timeline_chain.py::test_a_fork_takes_over_after_its_after_seq_and_the_chain_before_it_is_the_forks_copy, tests/test_timeline_chain.py::test_a_fork_with_no_event_after_it_is_marked_from_its_own_run_forked_event, tests/test_timeline_chain.py::test_the_answer_lists_the_gaps_and_the_changes_the_history_found, tests/test_timeline_chain.py::test_a_span_with_no_events_in_it_makes_no_gap_but_is_still_a_change, tests/api/test_timeline_oracle.py::test_the_chain_as_it_stood_across_a_revision_a_fork_and_another_revision, tests/api/test_timeline.py::test_an_item_whose_chain_was_spliced_reports_the_chain_it_cannot_show[legacy-row-with-no-chain], tests/api/test_timeline.py::test_an_item_whose_chain_was_spliced_reports_the_chain_it_cannot_show[row-with-a-chain]
origin: src/kraft/timeline_chain.py

## REQ timeline-undoes-a-recorded-chain-write-exactly
WHEN a chain write recorded the chain it replaced, the system SHALL show that chain before the write and report no gap.
enforced-by: tests/test_timeline_chain.py::test_a_write_that_recorded_the_chain_it_replaced_is_undone_exactly[revision-text], tests/test_timeline_chain.py::test_a_write_that_recorded_the_chain_it_replaced_is_undone_exactly[sandbox-reread-intake-column], tests/test_timeline_chain.py::test_a_write_that_recorded_the_chain_it_replaced_is_undone_exactly[sandbox-reread-run-column]
origin: src/kraft/timeline_chain.py

## REQ timeline-undoes-an-old-revision-in-part
WHEN a chain revision recorded only its diff and the diff moved, added or removed nodes, the system SHALL restore the node order and the added and removed nodes, and report a chain_partly_reconstructed gap.
enforced-by: tests/test_timeline_chain.py::test_an_old_revision_is_undone_in_part_from_its_diff[removed-node-comes-back], tests/test_timeline_chain.py::test_an_old_revision_is_undone_in_part_from_its_diff[added-node-goes], tests/test_timeline_chain.py::test_an_old_revision_is_undone_in_part_from_its_diff[swapped-node], tests/test_timeline_chain.py::test_two_nodes_known_by_name_only_do_not_share_their_task_list
origin: src/kraft/timeline_chain.py

## REQ timeline-reports-no-gap-for-a-revision-of-field-values-only
WHEN a chain revision recorded a diff that names the later chain's nodes in the same order, the system SHALL report no gap for it, because a chain view holds no field values.
enforced-by: tests/test_timeline_chain.py::test_a_revision_of_field_values_only_leaves_the_view_exact_and_makes_no_gap
origin: src/kraft/timeline_chain.py

## REQ timeline-reports-a-gap-where-the-log-cannot-say
IF a chain write recorded nothing, THEN the system SHALL show the later chain over the stretch before it and report a chain_not_recorded gap covering the events of that stretch.
enforced-by: tests/test_timeline_chain.py::test_a_write_that_recorded_nothing_leaves_a_gap_and_shows_the_later_chain[chain-spliced], tests/test_timeline_chain.py::test_a_write_that_recorded_nothing_leaves_a_gap_and_shows_the_later_chain[sandbox-reread-without-replaced], tests/test_timeline_chain.py::test_a_write_that_recorded_nothing_leaves_a_gap_and_shows_the_later_chain[revision-without-replaced-or-diff], tests/test_timeline_chain.py::test_a_write_that_recorded_nothing_leaves_a_gap_and_shows_the_later_chain[chain-template-changed], tests/test_timeline_chain.py::test_a_write_that_recorded_nothing_leaves_a_gap_and_shows_the_later_chain[attachments-changed], tests/test_timeline_chain.py::test_a_span_with_no_events_in_it_makes_no_gap_but_is_still_a_change, tests/api/test_timeline.py::test_an_item_whose_chain_was_spliced_reports_the_chain_it_cannot_show[legacy-row-with-no-chain], tests/api/test_timeline.py::test_an_item_whose_chain_was_spliced_reports_the_chain_it_cannot_show[row-with-a-chain]
origin: src/kraft/timeline_chain.py

## REQ timeline-ends-a-gap-where-a-visit-would-end
WHEN the answer reports a gap, the system SHALL give it the start and end times and the event after the last one it covers as its end, as a visit's end is, and none at the end of the log.
enforced-by: tests/test_timeline_chain.py::test_a_write_that_recorded_nothing_leaves_a_gap_and_shows_the_later_chain[chain-spliced], tests/test_timeline_chain.py::test_a_span_that_runs_to_the_last_event_is_open, tests/test_timeline_overrides.py::test_a_change_to_an_override_leaves_a_gap_for_the_stretch_before_it[node], tests/test_timeline_marks.py::test_a_status_the_fold_had_to_infer_is_a_gap[rejection-without-to], tests/test_timeline_marks.py::test_a_status_the_fold_had_to_infer_is_a_gap[dequeue-without-to]
origin: src/kraft/timeline_chain.py

## REQ timeline-reports-the-statuses-it-inferred
WHEN the fold works out a status because an older build recorded none (a rejection or a dequeue with no destination, a node started over a wait), the system SHALL report a status_inferred gap at that event, and SHALL NOT report a creation that names no status.
enforced-by: tests/test_timeline_marks.py::test_a_status_the_fold_had_to_infer_is_a_gap[rejection-without-to], tests/test_timeline_marks.py::test_a_status_the_fold_had_to_infer_is_a_gap[dequeue-without-to], tests/test_timeline_marks.py::test_a_status_the_fold_had_to_infer_is_a_gap[node-started-over-a-wait], tests/test_timeline_marks.py::test_events_that_name_their_status_make_no_gap_and_neither_does_an_old_creation
origin: src/kraft/timeline.py

## REQ timeline-shows-the-overrides-as-they-stood
WHEN an override change event is folded, the system SHALL show the full value it carries from that event on.
enforced-by: tests/test_timeline_overrides.py::test_an_override_stands_as_the_last_change_event_left_it[node], tests/test_timeline_overrides.py::test_an_override_stands_as_the_last_change_event_left_it[policy], tests/test_timeline_overrides.py::test_an_override_stands_as_the_last_change_event_left_it[agent], tests/test_timeline_overrides.py::test_an_override_that_was_set_and_then_cleared_is_empty_again[node], tests/test_timeline_overrides.py::test_an_override_that_was_set_and_then_cleared_is_empty_again[policy], tests/test_timeline_overrides.py::test_an_override_that_was_set_and_then_cleared_is_empty_again[agent]
origin: src/kraft/timeline.py

## REQ timeline-reads-overrides-set-at-filing-from-the-row
WHILE no event has changed an override, the system SHALL show the item's stored value in every frame.
enforced-by: tests/test_timeline_overrides.py::test_overrides_set_at_filing_show_from_the_row_until_an_event_changes_them
origin: src/kraft/timeline.py

## REQ timeline-reports-overrides-the-log-never-recorded
IF an event changed an override, THEN the system SHALL report a gap for the stretch before the first change, saying the value before it isn't recorded.
enforced-by: tests/test_timeline_overrides.py::test_a_change_to_an_override_leaves_a_gap_for_the_stretch_before_it[node], tests/test_timeline_overrides.py::test_a_change_to_an_override_leaves_a_gap_for_the_stretch_before_it[policy], tests/test_timeline_overrides.py::test_a_change_to_an_override_leaves_a_gap_for_the_stretch_before_it[agent]
origin: src/kraft/timeline.py

## REQ timeline-marks-each-attempt-and-round
WHEN a worker session is created during a visit, the system SHALL give that visit a mark from its creation to the event that ends it.
enforced-by: tests/test_timeline_marks.py::test_a_session_is_a_mark_from_its_creation_to_its_exit_inside_the_visit_it_ran_in, tests/test_timeline_marks.py::test_a_session_paused_before_it_started_ends_its_mark_as_paused
origin: src/kraft/timeline.py

## REQ timeline-marks-a-stretch-of-over-thirty-minutes-as-idle
WHEN over 30 minutes pass between two consecutive events inside a working segment of a visit, the system SHALL give the visit an idle piece for that stretch.
enforced-by: tests/test_timeline_marks.py::test_a_stretch_of_over_thirty_minutes_with_no_event_inside_a_visit_is_idle
origin: src/kraft/timeline.py

## REQ timeline-never-makes-idle-of-a-wait-a-pause-or-of-the-time-since-the-last-event
The system SHALL NOT make an idle piece of a wait for a person or for CI, of a pause, or of the time since the item's last event.
enforced-by: tests/test_timeline_marks.py::test_the_time_since_the_last_event_is_never_idle_so_a_cached_answer_does_not_age, tests/test_timeline_marks.py::test_a_pause_inside_a_visit_is_a_quiet_stretch_and_not_an_idle_piece, tests/test_timeline_marks.py::test_a_long_wait_for_a_person_is_a_you_segment_and_not_also_an_idle_piece
origin: src/kraft/timeline.py

## REQ timeline-folds-slice-children-into-the-parents-frames
WHILE a slice generation is current, the system SHALL give each of the parent's frames the slices' counts and each child's state at that moment.
enforced-by: tests/test_timeline_groups.py::test_a_groups_frames_carry_its_children_as_they_stood_and_a_childs_event_cuts_one, tests/test_timeline_groups.py::test_a_new_generation_replaces_the_children_and_an_earlier_frame_keeps_the_old_ones, tests/test_timeline_groups.py::test_frames_of_an_item_with_no_children_carry_no_slices_or_children_keys, tests/test_item_rules.py::test_slice_counts[no-children], tests/test_item_rules.py::test_slice_counts[one-of-each], tests/test_item_rules.py::test_slice_counts[a-taken-over-slice-counts-as-running], tests/test_item_rules.py::test_slice_counts[waiting-counts-as-running-blocked-as-queued]
origin: src/kraft/timeline.py

## REQ timeline-lists-a-child-that-has-not-started
WHEN a child of the current generation has no event yet, the system SHALL list it as not_started and count it as queued.
enforced-by: tests/test_timeline_groups.py::test_a_child_with_no_event_yet_is_listed_as_not_started_and_counts_as_queued
origin: src/kraft/timeline.py

## REQ timeline-cuts-a-frame-at-a-childs-event
WHEN a slice child of an item writes an event, the system SHALL cut a frame of the parent there, and name the child on it.
enforced-by: tests/test_timeline_groups.py::test_a_groups_frames_carry_its_children_as_they_stood_and_a_childs_event_cuts_one
origin: src/kraft/timeline.py

## REQ timeline-gives-a-childs-frame-the-parents-count-as-its-index
WHEN a slice child's event closes a frame, the system SHALL give the frame that event's seq and the number of the item's own events at or before it as its index, so that frames are keyed by seq and an index can repeat.
enforced-by: tests/test_timeline_groups.py::test_a_childs_event_shares_the_index_of_the_parents_latest_event_and_frames_are_keyed_by_seq
origin: src/kraft/timeline.py

## REQ timeline-a-slice-that-needs-you-puts-the-parent-under-needs-you
WHILE a slice of the current generation needs a person, the system SHALL show its parent as needs_you in the frame and in the visit's segment kind.
enforced-by: tests/test_timeline_groups.py::test_a_slice_that_needs_you_puts_the_parent_under_needs_you_and_the_strip_follows
origin: src/kraft/timeline.py

## REQ timeline-folds-a-child-by-its-own-events
The system SHALL fold each slice child over its own events, so that a child's gate or stop never reads as the parent's.
enforced-by: tests/test_timeline_groups.py::test_a_childs_events_never_enter_the_rules_the_parents_events_feed, tests/test_timeline_groups.py::test_a_childs_event_does_not_make_the_parent_read_its_stop_again
origin: src/kraft/timeline.py

## REQ timeline-reads-the-children-again-only-when-one-changes
The system SHALL read a slice group's children again only after a child's event or a new generation, and at the last frame (at `now`), and fold a family of two thousand events in work that does not grow with each of its events.
enforced-by: tests/test_timeline_groups.py::test_the_childrens_views_are_read_again_only_after_a_child_event_or_a_new_generation, tests/test_timeline_groups.py::test_the_last_frame_reads_the_children_at_the_clock_even_when_no_child_has_just_written, tests/test_timeline_groups.py::test_a_family_of_two_thousand_events_folds_in_work_that_does_not_grow_with_each_event
origin: src/kraft/timeline.py

## REQ timeline-cache-follows-the-children
WHEN a slice child of an item writes an event, the system SHALL answer the parent's timeline afresh, and while neither writes it SHALL answer from the cache.
enforced-by: tests/api/test_timeline.py::test_a_parent_is_answered_from_the_cache_until_a_child_writes, tests/api/test_timeline.py::test_a_cached_answer_counts_the_childrens_events_against_the_budget
origin: src/kraft/api/routes/timeline.py

## REQ replay-never-writes-under-the-live-run-directory
IF a path the replay would write or open is under the live run directory, THEN the replay SHALL refuse it.
enforced-by: tests/test_dev_replay_timeline.py::test_a_scratch_path_under_the_live_run_directory_is_refused[the-run-directory], tests/test_dev_replay_timeline.py::test_a_scratch_path_under_the_live_run_directory_is_refused[below-it], tests/test_dev_replay_timeline.py::test_a_scratch_path_under_the_live_run_directory_is_refused[a-symlink-into-it], tests/test_dev_replay_timeline.py::test_the_run_directory_an_instance_is_told_to_use_is_protected_too[KRAFT_HOME], tests/test_dev_replay_timeline.py::test_the_run_directory_an_instance_is_told_to_use_is_protected_too[KRAFT_RUN_DIR], tests/test_dev_replay_timeline.py::test_a_copy_is_refused_into_the_live_run_directory_and_over_an_existing_copy, tests/test_dev_replay_timeline.py::test_a_database_under_the_live_run_directory_is_not_opened_even_read_only
origin: dev/replay_timeline.py

## REQ replay-reads-a-copy-and-only-reads-it
The replay SHALL copy the database with the backup API, with the source opened read-only, and open the copy read-only.
enforced-by: tests/test_dev_replay_timeline.py::test_a_write_still_in_the_write_ahead_log_is_in_the_copy_and_the_source_is_untouched, tests/test_dev_replay_timeline.py::test_the_source_is_opened_read_only, tests/test_dev_replay_timeline.py::test_the_copy_is_opened_read_only
origin: dev/replay_timeline.py

## REQ replay-compares-the-last-frame-and-its-children-with-the-stored-rows
The replay SHALL compare each item's last frame with its stored row, and the frame's children with the item's stored child rows of the current generation, and report the slowest folds.
enforced-by: tests/test_dev_replay_timeline.py::test_a_frame_is_compared_with_the_stored_row_on_what_the_row_holds[same], tests/test_dev_replay_timeline.py::test_a_frame_is_compared_with_the_stored_row_on_what_the_row_holds[status-and-stop-differ], tests/test_dev_replay_timeline.py::test_a_frame_is_compared_with_the_stored_row_on_what_the_row_holds[an-archive-timestamp-is-not-compared], tests/test_dev_replay_timeline.py::test_the_last_frames_children_are_compared_with_the_stored_child_rows[same], tests/test_dev_replay_timeline.py::test_the_last_frames_children_are_compared_with_the_stored_child_rows[a-child-differs-in-status], tests/test_dev_replay_timeline.py::test_the_last_frames_children_are_compared_with_the_stored_child_rows[a-child-is-missing], tests/test_dev_replay_timeline.py::test_the_last_frames_children_are_compared_with_the_stored_child_rows[no-group], tests/test_dev_replay_timeline.py::test_only_the_parents_current_generation_is_compared[the-second-generation], tests/test_dev_replay_timeline.py::test_only_the_parents_current_generation_is_compared[the-first-generation], tests/test_dev_replay_timeline.py::test_only_the_parents_current_generation_is_compared[no-group-state-takes-the-newest], tests/test_dev_replay_timeline.py::test_the_slowest_items_come_first
origin: dev/replay_timeline.py

## REQ replay-never-runs-from-a-test
IF the replay is started under pytest, THEN it SHALL refuse before it reads anything.
enforced-by: tests/test_dev_replay_timeline.py::test_main_refuses_to_run_from_a_test
origin: dev/replay_timeline.py

## REQ time-bar-shows-the-item-as-it-was
WHEN the time bar is moved to a moment, the item page SHALL draw the chain, statuses and sessions of the frame closed at or before that moment.
enforced-by: frontend/src/ng/item/timeline.test.ts::asOf, frontend/src/ng/item/Workspace.test.tsx::the time bar › moving the bar draws the item as it stood: the node it was on and its status; Back to now returns
origin: frontend/src/ng/item/timeline.ts

## REQ time-bar-folds-long-quiet-stretches
WHEN a stretch with no node running lasts over 30 minutes, the time bar SHALL draw it as one fixed-width folded piece named with its length.
enforced-by: frontend/src/ng/item/barLayout.test.ts::layoutOf › folds a quiet stretch over 30 minutes to a fixed piece and scales the rest to the width, frontend/src/ng/item/barLayout.test.ts::layoutOf › a quiet stretch of %i minutes folds: %s, frontend/src/ng/item/TimeBar.test.tsx::TimeBar
origin: frontend/src/ng/item/barLayout.ts

## REQ time-bar-moves-by-keyboard
WHILE the time bar has focus, the time bar SHALL step to the previous or next event on the arrow keys, a whole visit on Page Up and Page Down, and to the start or to now on Home and End.
enforced-by: frontend/src/ng/item/barLayout.test.ts::stepFrame, frontend/src/ng/item/TimeBar.test.tsx::TimeBar
origin: frontend/src/ng/item/TimeBar.tsx

## REQ past-moment-offers-no-action
WHILE the item page shows a past moment, the page SHALL NOT render any control that acts on the item, and SHALL show Config read-only.
enforced-by: frontend/src/ng/item/Workspace.test.tsx::the time bar › shows no action button at a past moment: a running node's footer, frontend/src/ng/item/Workspace.test.tsx::the time bar › shows no action button at a past moment: a gate waiting for you, frontend/src/ng/item/Workspace.test.tsx::the time bar › shows no action button at a past moment: the chain's Config, frontend/src/ng/item/Workspace.test.tsx::the time bar › shows no action button at a past moment: a node's Config, frontend/src/ng/item/panes/ChainPane.test.tsx::ChainConfig at a past moment, frontend/src/ng/item/ItemPage.test.tsx::ItemPage live › shows no header action or card or edit control at a past moment and keeps the copies
origin: frontend/src/ng/item/Workspace.tsx

## REQ time-bar-stays-on-the-record
WHEN the time bar is dragged past either end, or a key steps it onto the newest event, or a press or drag reaches a running item's right end, the time bar SHALL keep the moment between the item's first and last time, and SHALL go back to now rather than look at the newest event.
enforced-by: frontend/src/ng/item/barLayout.test.ts::momentAtX › clamps a drag %s to the bar's ends, frontend/src/ng/item/barLayout.test.ts::stepFrame › %s from seq %i is now and not a look at the newest frame, frontend/src/ng/item/Workspace.test.tsx::the time bar › a pointer that %s stays at now: the actions are there and Back to now is not, frontend/src/ng/item/Workspace.test.tsx::the time bar › keeps a finished item's bar as it was on the first move: it still ends at its last event, frontend/src/ng/item/Workspace.test.tsx::the time bar › in a node view › leaves a node view the person opened alone when %s is pressed at the present
origin: frontend/src/ng/item/barLayout.ts

## REQ time-bar-moment-lives-in-the-address
WHEN the time bar settles on a past moment, the item page SHALL write that moment into the address, with the node's view and its pass and round when one is open, in one navigation that replaces the history entry.
enforced-by: frontend/src/ng/item/Workspace.test.tsx::the time bar › writes the moment into the address when the bar settles and Back to now takes it out, frontend/src/ng/item/url.test.ts::item URL › writes the moment (?at=) after pass and round and readPlace leaves it to the item page
origin: frontend/src/ng/item/Workspace.tsx

## REQ node-view-follows-the-active-node
WHEN the time bar settles in a node view, the item page SHALL focus the node active at that moment: a gate waiting then, else the node being visited, else the last node visited.
enforced-by: frontend/src/ng/item/follow.test.ts::followNode, frontend/src/ng/item/Workspace.test.tsx::the time bar › in a node view
origin: frontend/src/ng/item/follow.ts

## REQ node-view-follows-on-settle-not-per-pixel
WHILE the time bar is being dragged, the item page SHALL NOT change the focused node or the address.
enforced-by: frontend/src/ng/item/Workspace.test.tsx::the time bar › in a node view › does not follow on each pixel of a drag and only when the pointer is released, frontend/src/ng/item/TimeBar.test.tsx::TimeBar › settles when the pointer is released or cancelled and not on each pixel of the drag
origin: frontend/src/ng/item/TimeBar.tsx

## REQ following-a-node-keeps-focus-on-the-bar
WHEN the time bar moves the focused node, the item page SHALL keep focus on the bar and SHALL say which node it now shows in a status line.
enforced-by: frontend/src/ng/item/Workspace.test.tsx::the time bar › in a node view › keeps focus on the slider across keys that cross a node and says which node it followed, frontend/src/ng/item/Workspace.test.tsx::the time bar › in a node view › says a node again when the bar follows it a second time after the person went to another by hand, frontend/src/ng/item/Workspace.test.tsx::the time bar › in a node view › the focus › stays off the canvas when a drag released on the bar moves the node and the focus is not on the bar, frontend/src/ng/item/Workspace.test.tsx::the time bar › in a node view › the focus › hands the focus to the canvas when the person opens a node themselves and not once the bar has it
origin: frontend/src/ng/item/Workspace.tsx

## REQ node-view-dims-the-other-nodes-on-the-bar
WHILE the item page shows a node's own view, the time bar SHALL dim the blocks of the other nodes and mark the blocks of the node shown by a shape as well as by tone.
enforced-by: frontend/src/ng/item/TimeBar.test.tsx::TimeBar › dims the blocks of the nodes other than the one in focus and underlines its own, frontend/src/ng/item/Workspace.test.tsx::the time bar › in a node view › dims the other nodes' blocks on the bar and marks the shown node's
origin: frontend/src/ng/item/TimeBar.tsx

## REQ pickers-show-the-run-of-the-moment
WHILE the item page shows a past moment, the round and pass pickers SHALL show the pass and round the moment had.
enforced-by: frontend/src/ng/item/Workspace.test.tsx::the time bar › in a node view › the pickers › shows the pass and round of the moment and ignores the URL's and hides latest ↩
origin: frontend/src/ng/item/Workspace.tsx

## REQ pickers-hide-latest-in-the-past
WHILE the item page shows a past moment, the round and pass pickers SHALL NOT offer latest or the words latest and now.
enforced-by: frontend/src/ng/graph/NodeGraph.test.tsx::NodeGraph › fix loop › hides `latest ↩` and the words latest and now when the graph is a past moment's
origin: frontend/src/ng/graph/RoundPicker.tsx

## REQ picking-a-run-moves-the-bar
WHEN a person picks an earlier pass or round at a past moment, the item page SHALL move the time bar to the start of that run and SHALL NOT move it for the newest row.
enforced-by: frontend/src/ng/item/follow.test.ts::runStart, frontend/src/ng/item/Workspace.test.tsx::the time bar › in a node view › the pickers › moves the bar to the start of the pass a hand picks and rewrites the address in one replace, frontend/src/ng/item/Workspace.test.tsx::the time bar › in a node view › the pickers › leaves the bar where it is when the newest row of a picker is clicked, frontend/src/ng/item/Workspace.test.tsx::the time bar › in a node view › the pickers › leaves the bar where it is when the newest row of the round picker is clicked, frontend/src/ng/item/Workspace.test.tsx::the time bar › in a node view › the pickers › leaves the bar where it is when a run the timeline never started is picked, frontend/src/ng/item/Workspace.test.tsx::the time bar › in a node view › the pickers › a gate's rounds
origin: frontend/src/ng/item/follow.ts

## REQ the-moment-wins-over-the-address-picks
WHEN the address holds a moment together with a pass, round or attempt, the item page SHALL show the run the moment had and the next settle SHALL rewrite them.
enforced-by: frontend/src/ng/item/Workspace.test.tsx::the time bar › in a node view › the pickers › shows the pass and round of the moment and ignores the URL's and hides latest ↩, frontend/src/ng/item/Workspace.test.tsx::the time bar › in a node view › drops the pinned attempt when the bar moves and shows the moment's own, frontend/src/ng/item/Workspace.test.tsx::the time bar › in a node view › does not pin an attempt a link names onto the moment: the moment's newest attempt shows, frontend/src/ng/item/Workspace.test.tsx::the time bar › in a node view › keeps an attempt picked by hand at the moment and drops it when the bar moves on
origin: frontend/src/ng/item/Workspace.tsx

## REQ link-to-a-missing-node-opens-the-chain
WHEN the address names a moment and a node the chain did not have then, the item page SHALL open the chain view at that moment with a note.
enforced-by: frontend/src/ng/item/Workspace.test.tsx::the time bar › in a node view › opens the chain view with a note when ?at= names a node the chain did not have then
origin: frontend/src/ng/item/Workspace.tsx

## REQ open-link-waits-for-the-timeline
WHEN the address holds a moment and the timeline is not yet read, the item page SHALL say Loading… and SHALL NOT draw today's chain or node in its place.
enforced-by: frontend/src/ng/item/Workspace.test.tsx::the time bar › shows Loading… until an ?at= link's timeline is read and then opens the node as it was
origin: frontend/src/ng/item/Workspace.tsx

## REQ escape-never-leaves-the-past
WHEN Escape steps the item page back through scope, task, pane or node at a past moment, the page SHALL stay at that moment.
enforced-by: frontend/src/ng/item/Workspace.test.tsx::the time bar › keeps the moment when a node is clicked and when Escape walks back, frontend/src/ng/item/Workspace.test.tsx::the time bar › in a node view › keeps the moment of the last move when Escape comes before the page has drawn it
origin: frontend/src/ng/item/Workspace.tsx

## REQ past-pane-loads-the-attempt-when-the-bar-settles
WHILE the item page shows a past moment, a task's Input, Output and Log SHALL show the attempt that was active then, SHALL load only when the bar settles, and SHALL say when the attempt carried on past the moment.
enforced-by: frontend/src/ng/item/Workspace.test.tsx::the time bar › the side pane's tabs at a past moment › keeps Input and Output and Log at a past moment on the attempt the frame had with a line that it carried on, frontend/src/ng/item/Workspace.test.tsx::the time bar › the side pane's tabs at a past moment › says Loading… and reads no log while the bar is being dragged and then loads when it settles, frontend/src/ng/item/Workspace.test.tsx::the time bar › the side pane's tabs at a past moment › says the attempt carried on when it was paused then and resumed later and not when it had finished, frontend/src/ng/item/Workspace.test.tsx::the time bar › the side pane's tabs at a past moment › says the attempt carried on when it was %s in the frame and is the same today
origin: frontend/src/ng/item/panes/paneContent.tsx

## REQ past-pane-reads-no-sub-agents
WHILE the item page shows a past moment, the side pane SHALL NOT read or show today's sub-agents.
enforced-by: frontend/src/ng/item/Workspace.test.tsx::the time bar › the side pane's tabs at a past moment › shows the task's own pane and none of today's sub-agents at a past moment
origin: frontend/src/ng/item/Workspace.tsx

## REQ thread-shows-the-turns-up-to-the-moment
WHILE the item page shows a past moment, the escalation's Thread tab SHALL show the turns that began by then, and an answer only when its session had ended then.
enforced-by: frontend/src/ng/item/Workspace.test.tsx::the time bar › Thread and a gate at a past moment
origin: frontend/src/ng/item/panes/Thread.tsx

## REQ gate-pane-shows-the-threads-that-existed
WHILE the item page shows a past moment, a gate's panel SHALL show the review threads and comments of that gate that had been sent by then, a person's comment dated by when its review was sent and not by when it was typed, and the round as the frame had it.
enforced-by: frontend/src/ng/item/panes/GatePane.test.tsx::GateBody at a past moment, frontend/src/ng/item/Workspace.test.tsx::the time bar › Thread and a gate at a past moment › shows the gate's round as the frame had it: decided then and not the rounds it has today
origin: frontend/src/ng/item/panes/GatePane.tsx

## REQ past-pane-leaves-out-what-it-cannot-date
WHILE the item page shows a past moment, a pane SHALL leave out whatever the log cannot date and SHALL say so, and SHALL NOT show it as it is today.
enforced-by: frontend/src/ng/item/panes/GatePane.test.tsx::GateBody at a past moment › shows the threads and comments sent by the moment and none that came later or belong to another gate, frontend/src/ng/item/panes/GatePane.test.tsx::GateBody at a past moment › marks no thread open or resolved and does not say the gate was decided when the frame had it waiting, frontend/src/ng/item/Workspace.test.tsx::the time bar › Thread and a gate at a past moment
origin: frontend/src/ng/item/panes/GatePane.tsx

## REQ a-document-click-at-a-past-moment-does-not-open-later
WHEN a document's link is clicked while the item page shows a past moment, the page SHALL open nothing then and SHALL NOT open it when the page returns to now.
enforced-by: frontend/src/ng/item/Workspace.test.tsx::the time bar › does not open a document a click named at a past moment when it returns to now
origin: frontend/src/ng/item/Workspace.tsx

## REQ node-view-keeps-slice-body-and-drops-a-lost-node
WHEN the time bar moves inside a slice group's body node, the item page SHALL stay on that body node, and WHEN Back to now finds a node today's chain no longer has, it SHALL open the chain view.
enforced-by: frontend/src/ng/item/Workspace.test.tsx::the time bar › in a node view › keeps the body node of a slice group the person is on while the bar moves inside the group, frontend/src/ng/item/Workspace.test.tsx::the time bar › in a node view › opens the chain and not a node today's chain has lost when Back to now is pressed
origin: frontend/src/ng/item/Workspace.tsx

## REQ phone-ignores-the-moment
The phone item screens SHALL open the item as it is now whatever `?at=` says, and SHALL NOT write it into any address.
enforced-by: frontend/src/ng/phone/node/Node.test.tsx::the node screen (D) › ignores ?at= on the phone: the screen opens as the item is now and its own links drop the moment
origin: frontend/src/ng/item/url.ts

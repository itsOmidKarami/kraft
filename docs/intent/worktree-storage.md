# Intent: worktree storage

An operator may bound the disk worktrees use in `policy.yaml`. Over the quota
Kraft warns, and over the limit it holds starts that would create a worktree
until a person makes room. Kraft archives nothing for the limit unless
`storage.worktrees.auto_cleanup` is set.

## REQ no-limit-means-no-measuring

WHERE `storage.worktrees.limit` is not set, the system SHALL NOT walk the run
folder on its periodic tick.
enforced-by: tests/test_storage.py::test_tick_without_a_limit_does_not_walk
origin: src/kraft/storage.py §tick

## REQ over-limit-holds-only-a-start-without-a-worktree

WHILE worktree usage is over `storage.worktrees.limit`, the system SHALL queue
a start of an item that has no worktree and SHALL NOT hold a start of an item
that has one.
enforced-by: tests/api/test_lifecycle_queue.py::test_a_new_start_over_the_storage_limit_is_queued_and_says_why, tests/api/test_lifecycle_queue.py::test_an_item_with_a_worktree_is_not_held_by_the_storage_limit
origin: src/kraft/storage.py §holds

## REQ documents-never-hold-a-start

WHILE items' documents are what keeps governed usage over
`storage.worktrees.limit`, the system SHALL NOT hold a start or archive an
item for the limit, and SHALL tell a held start the figure it compared with
the limit.
enforced-by: tests/test_storage.py::test_state_reads_usage_against_quota_and_limit[documents-over-limit], tests/test_storage.py::test_state_reads_usage_against_quota_and_limit[reclaimable-over-limit], tests/test_storage.py::test_tick_archives_only_down_to_what_archiving_can_free[only-documents-over], tests/test_storage.py::test_a_held_start_is_told_the_figure_compared_with_the_limit
origin: src/kraft/storage.py §state_of -- holding starts is there so archiving can win the space back, and archiving keeps documents: a worker filling its `docs/` would otherwise hold every start on the machine for good.

## REQ held-start-keeps-its-place

WHILE a queued start is held for storage, the start queue SHALL skip it and
start the queued items behind it that have a worktree.
enforced-by: tests/test_start_queue.py::test_a_start_held_for_storage_keeps_its_place_and_lets_a_worktree_holder_past
origin: src/kraft/start_queue.py §tick

## REQ clean-up-releases-held-starts-without-a-walk

WHEN an item is archived, the system SHALL take its bytes off the cached
measurement without walking the run folder.
enforced-by: tests/test_archive_poller.py::test_archiving_takes_the_items_bytes_off_the_storage_cache, tests/test_storage_outputs.py::test_forget_drains_outputs_even_for_an_item_with_no_worktree[with-a-worktree], tests/test_storage_outputs.py::test_forget_drains_outputs_even_for_an_item_with_no_worktree[in-place-has-none], tests/test_storage_outputs.py::test_forget_outputs_takes_an_abandoned_items_off_the_cache, tests/api/test_archive.py::test_archive_deletes_outputs[worktree], tests/api/test_archive.py::test_archive_deletes_outputs[in-place], tests/api/test_archive.py::test_archive_deletes_outputs[worktree-kept], tests/api/test_storage.py::test_abandoning_takes_the_items_outputs_off_the_cache[worktree], tests/api/test_storage.py::test_abandoning_takes_the_items_outputs_off_the_cache[in-place]
origin: src/kraft/api/routes/lifecycle.py §_archive_one -- the item's step outputs come off too, an in-place item's included, which has no worktree to count.

## REQ step-outputs-count-toward-the-limit

The system SHALL count an item's step outputs in the governed figure and in
what archiving can free, apart from the worktree and sandbox figures.
enforced-by: tests/test_storage_outputs.py::test_outputs_are_governed_freed_by_archiving_and_not_an_items_worktree
origin: src/kraft/storage.py §GOVERNED -- archiving deletes them, so unlike the documents they are part of what a clean-up wins back.

## REQ a-refresh-keeps-the-outputs-of-an-item-that-is-not-archived

WHEN the system reconciles a walk with the database, it SHALL drop the step
outputs of an item that is archived or has no row, and keep those of one that
is not archived, an in-place item included.
enforced-by: tests/test_storage_outputs.py::test_refresh_keeps_the_outputs_of_an_item_that_is_not_archived[unarchived-in-place-item], tests/test_storage_outputs.py::test_refresh_keeps_the_outputs_of_an_item_that_is_not_archived[archived], tests/test_storage_outputs.py::test_refresh_keeps_the_outputs_of_an_item_that_is_not_archived[no-row]
origin: src/kraft/storage.py §refresh -- decided by the database, not by a probe of the folders, since an in-place item has no worktree to find.

## REQ the-storage-report-and-preview-count-step-outputs

The system SHALL report each item's step outputs and add them to what a
clean-up frees, in the report and in the preview.
enforced-by: tests/test_storage_outputs.py::test_report_counts_outputs_with_what_archiving_frees, tests/api/test_storage.py::test_preview_counts_a_worktree_items_outputs_as_freed
origin: src/kraft/storage.py §report

## REQ over-limit-degrades-health

WHILE worktree usage is over `storage.worktrees.limit`, the system SHALL report
`/health` as `degraded`, and SHALL NOT while it is only over the quota.
enforced-by: tests/api/test_auth.py::test_health_reports_storage_and_degrades_only_when_held[ok], tests/api/test_auth.py::test_health_reports_storage_and_degrades_only_when_held[over-quota], tests/api/test_auth.py::test_health_reports_storage_and_degrades_only_when_held[held]
origin: src/kraft/api/routes/auth.py §health

## REQ bare-number-size-is-refused

IF a storage size has no unit, THEN the system SHALL refuse the policy and name
the unit to add.
enforced-by: tests/test_policy_storage.py::test_size_bytes_refuses_anything_else_and_names_the_fix[bare-int], tests/test_policy_storage.py::test_size_bytes_refuses_anything_else_and_names_the_fix[bare-str]
origin: src/kraft/policy.py §size_bytes

## REQ auto-cleanup-is-off-without-its-key

WHILE worktree usage is over `storage.worktrees.limit` and
`storage.worktrees.auto_cleanup` is not set, the system SHALL NOT archive any
item.
enforced-by: tests/test_storage.py::test_tick_without_auto_cleanup_archives_nothing
origin: src/kraft/storage.py §tick

## REQ auto-cleanup-archives-oldest-first-down-to-quota

WHILE worktree usage is over `storage.worktrees.limit` and `auto_cleanup` is
set, the system SHALL archive completed and abandoned items, oldest first,
until usage is at or under the quota.
enforced-by: tests/test_storage.py::test_tick_over_limit_archives_oldest_first_down_to_quota, tests/test_storage.py::test_tick_between_quota_and_limit_archives_nothing
origin: src/kraft/storage.py §tick

## REQ auto-cleanup-spares-recent-items

The system SHALL NOT archive an item for the limit that ended less than
`auto_cleanup.min_age` ago.
enforced-by: tests/test_storage.py::test_tick_never_takes_an_item_newer_than_min_age
origin: src/kraft/storage.py §tick

## REQ auto-cleanup-stops-when-it-frees-nothing

IF three archives in a row leave their worktrees in place, THEN the system
SHALL end that automatic clean-up pass.
enforced-by: tests/test_storage.py::test_tick_stops_after_three_archives_that_free_nothing
origin: src/kraft/storage.py §tick

## REQ one-archive-per-item

WHEN two callers archive the same item at once, the system SHALL archive it
once and record one archive event.
enforced-by: tests/test_archive_poller.py::test_an_item_is_archived_once_when_two_callers_race
origin: src/kraft/api/routes/lifecycle.py §_archive_one

## REQ auto-cleanup-age-needs-hours-or-days

IF `auto_cleanup.min_age` is not a whole number with the unit `h` or `d`, THEN
the system SHALL refuse the policy and name `24h`.
enforced-by: tests/test_policy_storage.py::test_storage_worktrees_refuses[auto-cleanup-age-without-unit], tests/test_policy_storage.py::test_storage_worktrees_refuses[auto-cleanup-weeks]
origin: src/kraft/policy.py §age_seconds

## REQ auto-cleanup-needs-a-limit

IF `storage.worktrees.auto_cleanup` is set without `limit`, THEN the system
SHALL refuse the policy.
enforced-by: tests/test_policy_storage.py::test_storage_worktrees_refuses[auto-cleanup-without-limit]
origin: src/kraft/policy.py §StorageWorktreesInput

## REQ storage-page-removes-nothing-without-a-preview

IF the preview of a clean-up fails, THEN the Storage page SHALL NOT archive
anything and SHALL say that nothing was removed.
enforced-by: frontend/src/ng/settings/CleanupDialog.test.tsx::CleanupDialog
origin: frontend/src/ng/settings/CleanupDialog.tsx

## REQ storage-page-cleans-up-only-what-the-server-marks-reclaimable

The Storage page SHALL offer a clean-up only for the items the server marks
reclaimable.
enforced-by: frontend/src/ng/settings/StoragePage.test.tsx::Settings › Storage worktrees
origin: frontend/src/ng/settings/StoragePage.tsx

## REQ a-read-only-folder-does-not-keep-an-archived-worktree

WHEN archive or abandon removes a worktree and git drops it but cannot delete
every file in it, the system SHALL delete what is left, folders its owner
cannot write included, and SHALL leave a worktree git still lists.
enforced-by: tests/api/test_archive.py::test_a_read_only_folder_does_not_keep_the_worktree[archive], tests/api/test_archive.py::test_a_read_only_folder_does_not_keep_the_worktree[abandon], tests/api/test_archive.py::test_archiving_again_removes_a_worktree_git_refused_to
origin: src/kraft/api/routes/lifecycle.py §_remove_leftover -- three archived items kept 3.3 GB for weeks

## REQ an-archived-items-leftover-worktree-stays-reclaimable

WHILE an archived item's worktree is on disk because it could not be deleted,
the system SHALL mark the item reclaimable, and archiving it again SHALL try to
remove the worktree without recording a second archive. The system SHALL NOT do
either for a worktree archive kept because a rescue failed.
enforced-by: tests/api/test_archive.py::test_archive_keeps_the_worktree_when_the_rescue_fails, tests/api/test_lifecycle_slices.py::test_an_archived_slices_leftover_worktree_can_be_removed[slice], tests/api/test_lifecycle_slices.py::test_an_archived_slices_leftover_worktree_can_be_removed[parent], tests/api/test_archive.py::test_archiving_again_removes_a_worktree_git_refused_to, tests/test_storage.py::test_report_joins_the_measurement_to_the_work_items
origin: src/kraft/storage.py §leftovers

## REQ in-place-items-are-never-held-for-storage

The system SHALL NOT hold, measure, or auto-archive an in-place item for
`storage.worktrees.limit`.
enforced-by: tests/test_storage.py::test_only_a_start_that_would_make_a_worktree_is_held, tests/test_storage.py::test_an_in_place_item_is_never_measured_or_auto_archived, tests/api/test_storage.py::test_storage_joins_the_cached_measurement_to_the_items, tests/api/test_storage.py::test_preview_refuses_what_archive_would_and_counts_the_rest_once
origin: src/kraft/storage.py §holds

# Intent: Kraft in Herdr

`plugins/herdr/` shows every live work item in Herdr as an agent with its own
tab. It reads Kraft only through the `kraft` command and drives Herdr only
through the `herdr` command. The one change to Kraft itself is general:
`kraft view events --all -f` streams every item's events.

## REQ events-all-streams-every-item-from-the-board-cursor

WHEN `kraft view events --all -f` runs without `--after`, the system SHALL
stream every item's events from the board's event cursor, and SHALL NOT end the
stream when one item completes.
enforced-by: tests/cli/test_watching.py::test_events_all_follows_every_item_from_the_board_cursor
origin: src/kraft/cli/view.py §_cmd_events

## REQ events-all-needs-follow

IF `kraft view events --all` runs without `-f`, THEN the system SHALL refuse,
because there is no backlog to print.
enforced-by: tests/cli/test_watching.py::test_events_all_needs_follow
origin: src/kraft/cli/view.py §_cmd_events

## REQ herdr-state-for-every-display-status

The Herdr plugin SHALL map every Kraft display status to one of the states
`idle`, `working`, `blocked` and `unknown`, and SHALL map only `needs_you` and
`failed` to `blocked`.
enforced-by: plugins/herdr/tests/test_mapping.py::test_every_kraft_display_status_is_mapped, plugins/herdr/tests/test_mapping.py::test_no_state_is_done
origin: plugins/herdr/kraft_herdr.py §STATES

## REQ herdr-bridge-readopts-tabs-by-label

WHEN Herdr restarts and the bridge reconciles, the bridge SHALL reuse each item's
existing tab, found by its label, and SHALL NOT open a second tab for it.
enforced-by: plugins/herdr/tests/test_bridge.py::test_reconcile_readopts_tabs_by_label_after_restart[beside-the-bridge], plugins/herdr/tests/test_bridge.py::test_reconcile_readopts_tabs_by_label_after_restart[elsewhere]
origin: plugins/herdr/kraft_herdr.py §Bridge.reconcile

## REQ herdr-bridge-never-finds-a-pane-by-a-persons-name

The bridge SHALL find an item's pane by its terminal, by the title the bridge
gave it, or by its recorded ID while that item's tab runs in it. For a tab Herdr
has brought back and not started yet, the recorded ID SHALL be enough unless
Herdr names another agent there. The bridge SHALL NOT take a pane for an item's
because of a name a person gave it.
enforced-by: plugins/herdr/tests/test_bridge.py::test_a_name_two_panes_share_is_not_an_items[name-in-the-record-closed], plugins/herdr/tests/test_bridge.py::test_a_name_two_panes_share_is_not_an_items[name-in-the-record-same-id], plugins/herdr/tests/test_bridge.py::test_a_pane_id_that_now_names_another_pane_is_left_alone[a-name-a-person-gave-both-running], plugins/herdr/tests/test_bridge.py::test_a_pane_id_that_now_names_another_pane_is_left_alone[a-persons-agent-not-opened-yet-running]
origin: plugins/herdr/kraft_herdr.py §Bridge._find

## REQ herdr-bridge-opens-one-tab-when-herdr-is-unclear

IF Herdr doesn't say which tab it opened, THEN the bridge SHALL NOT open another
for that item until the bridge starts again.
enforced-by: plugins/herdr/tests/test_bridge.py::test_a_tab_herdr_does_not_name_is_opened_once[not-json], plugins/herdr/tests/test_bridge.py::test_a_tab_herdr_does_not_name_is_opened_once[no-answer]
origin: plugins/herdr/kraft_herdr.py §Bridge._one

## REQ herdr-plugin-opens-only-in-a-workspace-it-made

WHEN the plugin starts its bridge, it SHALL open it in a workspace it made
itself, and SHALL NOT use one found by its name. Item tabs SHALL open in the
bridge's workspace.
enforced-by: plugins/herdr/tests/test_entrypoints.py::test_start_uses_only_a_workspace_it_made[first-start], plugins/herdr/tests/test_entrypoints.py::test_start_uses_only_a_workspace_it_made[id-now-a-persons-own], plugins/herdr/tests/test_entrypoints.py::test_start_uses_only_a_workspace_it_made[never-recorded], plugins/herdr/tests/test_bridge.py::test_items_open_where_the_bridge_is[listed], plugins/herdr/tests/test_bridge.py::test_items_open_where_the_bridge_is[moved], plugins/herdr/tests/test_bridge.py::test_items_open_where_the_bridge_is[not-listed]
origin: plugins/herdr/kraft_herdr.py §start

## REQ herdr-bridge-reports-a-departed-item-finished-once

WHEN an item leaves the board, the bridge SHALL report its tab finished exactly
once, and SHALL NOT reopen its tab.
enforced-by: plugins/herdr/tests/test_bridge.py::test_missing_item_is_reported_finished_once
origin: plugins/herdr/kraft_herdr.py §Bridge.reconcile

## REQ herdr-bridge-runs-once

IF another bridge holds the lock, THEN a second bridge SHALL exit without
reporting anything.
enforced-by: plugins/herdr/tests/test_bridge.py::test_second_bridge_exits_on_the_lock
origin: plugins/herdr/kraft_herdr.py §acquire_lock

## REQ herdr-bridge-reconnects-when-the-stream-ends

WHEN the event stream ends, the bridge SHALL start it again and reconcile, and
SHALL NOT open duplicate tabs.
enforced-by: plugins/herdr/tests/test_bridge.py::test_stream_end_reconnects
origin: plugins/herdr/kraft_herdr.py §Bridge.run

## REQ herdr-item-tab-waits-for-a-first-session

WHILE an item has no worker session, its tab SHALL keep running and wait,
and SHALL NOT exit.
enforced-by: plugins/herdr/tests/test_item_tab.py::test_item_tab_waits_for_a_first_session, plugins/herdr/tests/test_item_tab.py::test_item_tab_survives_logs_failing_with_no_session
origin: plugins/herdr/kraft_herdr.py §item_tab

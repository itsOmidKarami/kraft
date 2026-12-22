# Intent: the Kraft panel in Herdr's desktop app

`plugins/herdr-app/` is a mod for Herdr's desktop app, a different program from
the one `plugins/herdr/` serves. It reads and drives Kraft only through the
`kraft` command. Its rules live in `mods/kraft/board.js`, and
`plugins/herdr-app/tests/board.test.js` covers them. That is a Node test, which
the intent checker can't pin, so only the rules a Python test proves carry an
`enforced-by`.

## REQ herdr-app-status-map-is-complete

The panel's `contract.json` SHALL name every Kraft display status, and the panel
SHALL map each to a state, with only `needs_you` and `failed` blocked.
enforced-by: tests/api/test_herdr_app_contract.py::test_the_panel_knows_every_status_kraft_can_show
origin: plugins/herdr-app/mods/kraft/board.js §STATES

## REQ herdr-app-reads-only-what-kraft-sends

`kraft view list --all --json` and `kraft view show --json` SHALL carry every
field `contract.json` names.
enforced-by: tests/api/test_herdr_app_contract.py::test_a_list_row_carries_what_the_panel_draws[waiting-for-a-person], tests/api/test_herdr_app_contract.py::test_a_list_row_carries_what_the_panel_draws[queued-at-a-gate], tests/api/test_herdr_app_contract.py::test_a_parents_row_carries_its_slices, tests/api/test_herdr_app_contract.py::test_a_gates_detail_says_what_it_decides_and_who_is_on_it, tests/api/test_herdr_app_contract.py::test_a_question_reaches_the_panel_whole
origin: plugins/herdr-app/contract.json

## REQ herdr-app-approve-is-never-the-last-say

The panel SHALL offer Approve only for a `spec`, `plan` or `work_brief` gate
whose document can be opened, and only when a later gate in the chain shows the
`review_brief`. It SHALL NOT pass `--head` or `--digest`.
origin: plugins/herdr-app/mods/kraft/board.js §mayApprove

## REQ herdr-app-acts-on-what-was-drawn

WHEN the person sends an action, the panel SHALL read the item again, and
IF its gate or `updated_at` changed since it was drawn, THEN it SHALL send
nothing and ask the person to look again.
origin: plugins/herdr-app/mods/kraft/main.js §act

## REQ herdr-app-a-double-click-never-approves

The panel SHALL approve only on a second click made after a double click could
have ended.
origin: plugins/herdr-app/mods/kraft/board.js §deliberate

## REQ herdr-app-acts-only-on-clicks

The panel SHALL NOT offer a Kraft action, or starting Kraft, as a mod command or a palette entry: any
local program can send those, and Kraft would record a person's decision.
origin: plugins/herdr-app/mods/kraft/main.js

## REQ herdr-app-starts-kraft-as-the-person-would

WHEN Kraft isn't running on this machine, the panel SHALL offer to start it, and
SHALL start it in the person's login shell, so the server finds the same agents
as one started from their terminal. It SHALL NOT start one beside a Kraft on
another machine that the person's agents are set to use.
origin: plugins/herdr-app/mods/kraft/board.js §START

## REQ herdr-app-folds-without-stopping

WHEN the person folds the panel, it SHALL shrink to a strip that shows the count
rather than hide, and SHALL keep reading Kraft, counting and announcing.
origin: plugins/herdr-app/mods/kraft/main.js §strip

## REQ herdr-app-tells-each-stop-once

WHEN an item starts needing a person or moves to another gate, the panel SHALL
announce it once, across reloads, restarts and several copies of the panel. It
SHALL NOT announce a gate that a reviewer is still deciding, or anything on its
first run.
origin: plugins/herdr-app/mods/kraft/board.js §announce

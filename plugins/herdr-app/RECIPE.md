# Kraft panel

A column on the right of Herdr's window that lists Kraft's live work items, the ones that need a person first. A click opens a row and shows why the item stopped and what can be done about it.

![Kraft panel](preview.png)

## What you see

- 320 px wide on `chrome`. A 46 px header, level with Herdr's own: "Kraft" in 13 px semibold, "2 need you" in `blocked`, gone at zero, then three 26 px icon buttons in `dim`: web UI, console, fold. Under 240 px only fold stays.
- One 30 px row per item: an 8 px dot, the title in 13 px cut with an ellipsis, and a label in 11.5 px. A slice that needs a person is indented under its parent.
- The open row sits on `surface`, with its title in full. Then, in 12 px `muted`: the repository and ID, the reason, and the ways to look (Read, Diff, Log, Web UI) as plain text. Then the decisions as 26 px buttons on `raised`, the note field or the confirm button on `solid`, and Kraft's last reply, in `blocked` when it refused.
- Words are `muted`, never `dim`: `dim` is only 3.5:1 on `chrome`, which is enough for an icon and not for text.
- An error is a card under the header. The old list stays at half opacity, and the header says "as of 14:32". When Kraft isn't running on this machine, the card has a "Start Kraft" button.
- Folded: a 44 px strip on `chrome` with the fold icon and the count in `blocked`, or `!` in `muted` when Kraft can't be read.

## How it behaves

- Order: `needs_you` and `failed`; `taken_over` and `paused`; `running` and `escalated`; the rest. `done`, `cancelled` and `archived` are left out.
- Dots: `blocked` for `needs_you` and `failed`, `working` for `running`, `escalated`, `taken_over` and a gate under review, `idle` for the rest, `unknown` for a status it doesn't know.
- One row is open at a time, and it keeps its place while the list re-sorts around it. Approve takes a second click that names the gate, at least half a second after the first: the list can move, and a double click must not approve. Every action reads the item again first, and sends nothing if it changed; a note stays in its field, also while another row is open.
- The header's button, the strip and the `fold` command switch between 44 px and the width it had, by resizing the panel's own block. A copy draws the strip when it is itself under 160 px wide, and only a panel in a row with a `px` width folds. A copy in a tab has no button.
- A stop is told once: `notify` while the window is active, otherwise a macOS notification. The Dock badge shows the count.

## Built from

- `mods/kraft/board.js`: every rule, with no Herdr calls. `mods/kraft/main.js`: one `View`.
- `kraft view list --all --json` every 10 s, or 30 s while hidden, and `kraft view show ID --json` for the open row and each new stop, plus one gate told already, in turn: a reviewer can take it late.
- `kraft item approve`, `reject`, `resume` and `retry` for actions. `osascript` for notifications, `test -d` for a tab's folder.
- `kraft admin doctor --json` for the web UI's address, then `open`. `kraft admin start --detach` through the login shell for Start Kraft.
- From `herdr`: `exec`, `run` (`tab.new`, `tab.select`, `layout.resize`), `spaces`, `panes`, `layout`, `props`, `nextCommand`, `shared`, `setShared`, `setBadge`, `notify`, `window`, `theme`, `home`, `settings`, `checking`; `systemNotify` and `nextSystemNotificationClick` when they exist.

## Watch out

- Import `herdr` whole. Naming `systemNotify` in the import stops the mod from loading on 0.1.21.
- `setShared` redraws every mod, so write only what changed. It is also what stops a second copy of the panel from telling twice.
- `exec` rejects for a missing program and for a timeout alike. Only the time tells them apart.
- The panel reads only the Kraft on this machine: `kraft view` never follows `kraft admin init --server`. So Start Kraft looks at `kraft admin doctor` first and refuses when that is set.
- An app opened from the Dock has none of the shell's variables but `PATH`, so the panel reads `KRAFT_HOME`, `KRAFT_PORT` and the like from `$SHELL -ilc env` once and runs `kraft` through `env` with them.
- Start Kraft goes through `$SHELL -ilc`: Kraft finds the agents through the `PATH` it starts with, and Herdr's can be the short one of an app opened from the Dock.
- Approve and the rest are clicks, never mod commands (`fold` is the only one): any program can send a command, and Kraft records a decision as a person's.
- The built-in layout doesn't dock a mod. Clone it first.
- macOS only: elsewhere there is no badge, no `osascript`, and maybe no `sh`.

## Done when

- `node --test plugins/herdr-app/tests/board.test.js` and `herdr-app check` pass.
- An item reaching a gate shows a red dot, raises the count and is announced once, also after a reload.
- A rejection's note reaches Kraft as typed, with quotes and a leading dash.
- An item that changes before Approve's second click, or while a note is written, gets nothing sent.
- With Kraft stopped, the panel says so, offers to start it, and recovers by itself when it's back.

# Changelog

Notable changes to Kraft, newest first. The release workflow writes each
section from the `## Changelog` part of the pull requests it ships; do not
edit this file by hand. Releases before 1.0.0 are
listed on the [GitHub releases page](https://github.com/itsOmidKarami/kraft/releases).

## 2.7.0

### Highlights

- ACP agents: Kraft runs any agent that speaks the Agent Client Protocol from one harness file with `kind: acp`, no Kraft code per agent. Dollar caps, tool limits, sandboxes and remote machines all hold, Claude Code itself can run this way, and `kraft admin acp-probe` checks an entry against its real agent. (#1611)

### New

- `kraft admin update` copies the configuration and the databases before it installs, and Kraft keeps the copy of the last update until the next one goes through, so you can go back to the version before. (#1469)

- `kraft repo connect` proposes `lein test` and `lein with-profile +test deps` for a Leiningen (Clojure) project. (#1471)

- `kraft repo connect` proposes `dune test` for a dune (OCaml) project that declares tests, and `opam install . --deps-only --with-test --yes` beside a committed `*.opam` file. (#1472)

- Add next and previous file shortcuts to the console's Diff tab. (#1491)

- Add: a review-bot wait can set `watch_ci` to also watch the merge request's pipeline and end early on a red pipeline or a merge conflict. (#1514)

- Add `fix_loop.early`, an opt-in setting that lets a node's fix loop start as soon as one step finds something to fix, without waiting for the node's later steps. (#1515)

- Change: the default chain now waits for the review bots before CI and fixes whichever finds a problem first, and skips the triage when the bots only approved or said nothing. (#1516)

- Fix: a fix loop stopped on CI that failed outside the code now has a Re-run CI button (and `kraft item rerun-ci` works on it), its stop text leads with what to do, and the card lists the findings it stopped on. (#1517)

- A fix loop stopped at its cap on merge-request CI offers **Re-run CI** on the item's banner and the phone's bottom bar. (#1518)

- A person can re-run the failed jobs of a `ci.pipeline` wait's pipeline from a stopped item, with **Re-run CI** or `kraft item rerun-ci`, which then retries the node. Assistants, escalations and the item's own sessions still can't. (#1519)

- Target-specific forge task keys move under `config:` (`reviewers`, `pipeline`, `wait.grace_period`, and the new `watch_ci`). The old flat keys still load from your own files, with a warning naming the file and the key, until the next major release. When Kraft saves a chain or library, or files a one-off chain, it writes the new form; the first time it saves a file still in the old form it keeps the old file as `<file>.pre-config`, and never overwrites that copy. A file with YAML anchors is kept as it is. Before going back to an earlier release, restore the `.pre-config` files: an earlier release cannot read the new form, and cannot read items filed after the upgrade. Restoring a backup discards every edit saved since it was made. An add-on or repo library that writes `config:` needs this release or later. (#1522)

- New: a review-bot entry can set `replies: true` to have Kraft answer its threads, and `resolve_fixed: true` to resolve a thread once Kraft has confirmed the fix. (#1529)

- The final review's brief now says how many review-bot threads are still open and whether the base branch requires resolved conversations, and a merge stopped by that rule names the threads to resolve. (#1538)

- Kraft Lite: a merge request opened by the default `mr.open_draft` now ends with an "Opened by Kraft Lite for chain …" footer. (#1547)

- Add: `kraft item takeover` opens a stopped item's Claude Code session in its worktree, so you can work in it yourself and hand the item back with `resume`, `skip` or `retry`. (#1548)

- Add `kraft view events --all -f` to follow every item's events, and a Herdr plugin that shows each work item as a tab in Herdr. (#1550)

- Kraft Lite: in a repo with no branch naming rule, a sliced run names its feature, state and slice branches from `kraft/<chain-id>`, and a cloud session that may push only to its own branch uses that branch for the state or slice branch. (#1571)

- Add: an item someone has taken over with `kraft item takeover` shows as **taken over since HH:MM** on the board, the phone, the console, VS Code and Herdr, with no buttons until it's handed back. (#1577)

- VS Code: harness files in `config/harnesses/` get completion and structure checks, and an ACP entry is told which cli-only keys it can't take. (#1614)

- `kraft item takeover` opens a Claude-over-ACP (`claude-acp`) session in your own `claude`, when the entry declares `interactive:`. (#1615)

- An add-on can ship an ACP agent entry (`harnesses/<name>.yaml`, with no `command`, variables or credentials). Your harness profile names the program to run in `executable:`, and the review shows every field of the entry as Reach. (#1617)

- Takeover now keeps an item locked while the agent you started is still running, and `kraft item takeover --release` refuses until it exits. (#1619)

- Takeover: `kraft item takeover` now works for items run on opencode, Amp and Antigravity, continuing the agent's own session. (#1626)

- Takeover: `kraft item takeover` can now open a Codex item's session as a fork and records it when you exit. (#1628)

- Takeover now works on a Cursor item. Your Cursor runs on a config folder private to the takeover, so an "always allow" you save never reaches a worker. (#1630)

- A retry that hits a rebase conflict, at a node with no `on_conflict` of its own and before the branch is pushed, now hands the conflict to the library's `resolve_rebase_conflict` agent before stopping. A conflict handler that reports success but leaves its rebase paused, or the worktree off its branch, now stops instead of restarting. The conflict stop Kraft's CI-wait rebase hits now names the conflicting files and suggests an escalation. (#1641)

- When an agent resolves a rebase conflict, the final review's document now opens with a section from Kraft naming the node and the files both the base and your branch changed, until you approve the final review, so you know where to look. A new event, `rebase_conflict_resolved`, records each one. (#1651)

- `kraft admin acp-probe --effort` sets the agent's effort for the probe, through the entry's `options.effort`. (#1653)

- Breaking: `kraft admin init` run without a terminal now needs `-y` (it exits 1 without it), and Kraft Lite's `/kraft-lite:status` skill is renamed `/kraft-lite:chain-status`. `kraft admin init` now sets up Kraft and Kraft Lite in every agent installed on the machine, from a plugin copy that matches the server's version. (#1699)

### Fixes

- A test scope held back only by the local worker's test group says which item holds it, as it does for a remote machine. (#1473)

- Fix: the board, the header crumb, the item page and the console write a GitHub pull request as `#N`; a GitLab merge request still reads `!N`. (#1475)

- The console's Ctrl+P palette no longer lists Textual's own Maximize, Minimize and Screenshot commands. (#1476)

- chore(deps): bump opentelemetry-api from 1.45.1 to 1.45.2 in the uv group across 1 directory (#1481)

- `kraft repo connect --in-place` now says it saved worktrees off on a first connect, as it already did on a reconnect. (#1490)

**Regression test:** fails on base twice (/assert 0 == 1/), passes on fix twice (`.venv/bin/python -m pytest tests/cli/test_repos_connect.py -k test_in_place_saves_worktrees_off -p no:cacheprovider -q`)

Fixes #1485

- chore(deps): bump fastapi from 0.163.0 to 0.163.1 (#1500)

- The document viewer no longer adds a second banner landmark for screen readers. (#1506)

- The chain graph's round menu no longer says "running" for an item that is done, paused or cancelled. (#1507)

- The collapsed item brief shows the same characters as the expanded one, so `__init__` no longer reads as "init". (#1508)

- chore(deps): bump fastapi, ruff and vale (#1509)

- chore(deps): bump frontend dependencies (#1510)

- chore(deps): bump ws and ovsx in /vscode (#1511)

- Fix: the item page's "next check" and "next retry" countdowns now tick down instead of freezing until the page gets new data. (#1512)

- Fix: the review-bot wait now reads every page of what the bots said (comments, reviews, review threads and their comments, GitLab notes and discussions), so the newest rows are no longer dropped on a busy merge request; a list longer than 3,000 rows stops the wait instead of being cut short silently. (#1520)

- Cancelling an item that never started no longer says its branch and worktree are kept. (#1525)

- GitHub pull requests now read `#N` (instead of `!N`) on the phone screens, in the item timeline, and in `kraft view mr` / `kraft view merged`; GitLab merge requests still read `!N`. (#1526)

- Fix: a rebase during a CI wait is no longer lost when the node then parks or stops, so the rebased head is always tested and reviewed again before the final gate. (#1531)

- A node whose `on_failure` repair passed its re-measure no longer drops what that re-measure reported: the findings now reach the fix loop. (#1532)

- A Templates save now keeps a step with one plain task on a single line, `tasks: [{id: triage, extends: x}]`, and the shipped chains are written the same way. (#1536)

- Fix: a final review rejection or retry no longer overwrites a merge request description someone edited on the forge. Kraft keeps it and says so in the review brief. (#1539)

- A forge or git call cut off by the network no longer launches repair agents or spends a fix attempt: the item waits, tries again with backoff, and stops naming the network only after 10 tries. (#1540)

- Fix: when Docker Hub's pull limit blocks the sandbox relay image, Kraft's message now names a mirror with the same image digest. (#1542)

- Fix: Kraft now names every sandbox image to pull in one `kraft admin doctor` run, never pulls the egress relay image at launch, names its pull when a launch stops for it, and warns about it in `kraft admin worker check`. (#1545)

- Fix: on GitLab, Kraft now saves a new merge request's description a second time with a hidden `` line, so it can tell a bot's later edit from a person's; this adds one "changed the description" note. (#1551)

- chore(deps): bump Python dependencies (#1569)

- chore(deps): bump frontend dependencies (#1570)

- Fix: after a node's `on_failure` repair, the fix round's history and the judge's first ruling now include the repair's re-measure, so a finding unchanged since the repair can be stopped as stuck a cycle sooner. (#1576)

- chore(deps): bump Python dependencies (#1594)

- chore(deps): bump frontend dependencies (#1595)

- chore(deps): bump VS Code extension dependencies (#1597)

- Fix: Kraft Lite reads a `library.yaml` with multi-line quoted text when PyYAML is not installed. (#1602)

- Fix: a workspace member's rebase is re-verified even when another wait in its step parks, its push fails, a server stop cuts the task short, or the pre-merge-request rebase then stops, instead of the node completing on it unchecked. (#1604)

- Fix: while someone has an item's session open with `kraft item takeover`, a gate's agent review and reply agent no longer run in its worktree, takeover refuses an in-place item whose checkout another item is using, and takeover never hands you a judge's or a gate reviewer's session instead of the step's. (#1606)

- Fix: a retry from a gate the item was waiting at closes that gate, so it can't be approved while the retried steps re-run; it comes up again when they finish. (#1616)

- Fix: approving a gate at the moment a retry from it starts no longer approves over the re-run; the approval is refused. (#1620)

- Fix: while you have an in-place item taken over, another in-place item in the same checkout waits in the queue instead of starting under you. (#1621)

- Fix: rejecting a gate at the moment a retry from it starts no longer records the rejection over the re-run or counts it against the reject loop; the rejection is refused. Two rejections sent at once now record one. (#1622)

- Fix: approving or rejecting a gate at the moment a retry from it starts no longer leaves the retry's re-run paused; the decision is refused. (#1623)

- Fix: skipping an item, or a task or step of it, at the moment a retry of it starts no longer pauses the retry's re-run, stops it, or records the skip under it; the skip is refused. (#1625)

- Fix: retrying an item after a restart no longer starts its re-run beside a gate reviewer still at work; the retry stops the reviewer first. (#1627)

- Fix: after a restart, approving, rejecting, retrying, resuming, skipping or escalating an item whose agent was just stopped now waits for that agent to finish leaving its worktree, instead of starting new work beside it. (#1629)

- Fix: after a restart, an escalation agent's own retry runs as the item's walk, so pausing, abandoning or retrying the item stops it instead of running beside it. If a person stops that agent, its retry is dropped. (#1638)

- The final-review summary agent can no longer move the branch: a summary that commits or rebases stops the item. A rejection's note now reaches only the node the rejection sends the work back to, and a note no agent there reads is recorded as `steer_undelivered`. (#1639)

- Fix: rejecting a final review back to `draft_merge_request` or `implementation` now rebases the merge request's branch onto the current base branch, in place too, so CI and the next review cover the code as it would merge. A commit you pushed to the branch yourself is never overwritten. (#1642)

- Fix: after a restart, an agent or command that ignores an interrupt is now ended when a person stops it, instead of running on in the item's worktree. (#1643)

- Fix: `kraft repo library` without `--check` now exits 1 when the repo library is refused or cannot be checked, so a script that takes it unattended can tell that nothing was taken; a plain run, `-y` and `--json` included. (#1644)

- A retry now hands a rebase conflict to the library's `resolve_rebase_conflict` agent even when the retried node's own rebase hits it on a branch that's already pushed. That covers `draft_merge_request` after a gate rejection, and Kraft's rebase while it waits on CI. Before, the retry stopped again. (#1645)

- The final review now refuses an approval or skip while the branch has commits Kraft hasn't pushed, so a head CI never ran on can't be approved. The refusal names the retry that pushes it. The gate's reviewer leaves such a head to a person. (#1646)

- When a retry's conflict comes up inside the walk and the resolver fixes it after the node has used up its restarts, the steer you gave the retry now waits for your next retry, as it already did for a conflict caught before the walk. (#1647)

- Fix: a skip cancelled mid-request no longer stops an item a retry just took. (#1648)

- A retry no longer hands a rebase conflict to the library's resolver at a node that has a gate before it and no final review after it, so the resolver's code can't merge unseen. A workspace member's rebase conflict now stops for you and names the member and its files, instead of going to a resolver that works in the root checkout only. (#1649)

- Fix: after a restart, a step a person stopped no longer has its output files kept for the steps after it. (#1652)

- Fix: a work item's sandbox reach, lint, override checks and escalation harness read the add-on ACP entries it pinned, and one profile's bad `executable:` no longer fails all of harnesses.yaml. (#1658)

- Fix: a node skip, takeover, queued start, abandon or archive no longer runs in an item's worktree while a session Kraft just stopped is still leaving it. (#1660)

- A conflict handler that reports success after resetting the item's branch onto its base, or after dropping one of its commits, now stops the item with a `conflict` stop that names the lost commits. Before, the walk went on with the work gone. (#1663)

- Fix: `kraft admin doctor` starts an ACP agent with its entry's `launch_env`, so an entry that needs it (such as Goose's) no longer fails its `acp:` row. (#1667)

- Fix: a skip of a chain's last node is no longer run again when the item is paused and resumed before the skip's own walk starts. (#1673)

- A new schedule with no description no longer writes `description: ''` to `intake.yaml`, and clearing a description removes the key. (#1687)

- chore(deps): bump Python dependencies (#1689)

- A template's `icon:` accepts 184 more lucide icon names. (#1690)

## 2.6.0

### Highlights

- Kraft's own chains and library now ship with Kraft as the built-in add-on kraft-default, so upgrading Kraft updates them. New homes get thin chains that extend it, `kraft admin update` shows what changes in kraft-default before installing, and older homes are told how to move over. When Kraft's own chains need attention, it tells you: a board banner, a browser notification and one webhook message per new state (notify.yaml `kraft_default`). (#1237)

- Slices: a plan that ends in a `## Slices` section is built in parallel, one child work item per slice, then joined onto the parent's branch and its single merge request. When two slices conflict at the join, an agent (`resolve_join_conflict`) tries to resolve it first, and a person is asked only when it cannot join the slice. The item page draws the group as its path: the shared groundwork, one box per slice that opens its own item, and the join. A plan with no `## Slices` section behaves as before. (#1314)

### New

- New: Kraft Lite runs a gate's checks-first reviewer (`auto_review_mode: checks_first`) before the gate reaches you. It sends the work back on a `reject` or hands you the gate with its note, and never approves. (#1228)

- Claude Code sub-agents' log lines are tagged and prefixed `↳ <label>:`, and the web log, the phone log and `kraft view logs --agent` can show one sub-agent's lines on their own. (#1243)

- New: a task can declare `outputs:` and write to `$KRAFT_OUTPUT_DIR`, and a later task names it in `reads:` to get a read-only snapshot of those files and variables; `storage.outputs.max_size` sets how much one task may keep. (#1294)

- New: the `ci.pipeline` task waits for one CI pipeline by id (literal or `$NAME` from a step output) without retrying jobs, and stops for a person on an infrastructure failure, a cancelled run or a pipeline that ran nothing. (#1301)

- Add: a task's Claude Code sub-agents are listed on its Overview, on the item and the chain graph, and on the phone; a sub-agent still running when its session ends is noted in the log instead of failing the session. (#1302)

- Sliced items: a conflict between slices at the join goes to an agent (`resolve_join_conflict`) first, and a person is asked only when it cannot join the slice. (#1320)

- Fix: Claude workers launch with background tasks turned off, so a sub-agent can no longer be stopped mid-task with its work uncommitted when the session's turn ends. Harness files gain a `launch_env:` key for variables set on every launch. (#1326)

- VS Code: sign in to a remote Kraft server from the extension with **Kraft: Sign in to a server…**. (#1328)

- `kraft console --server URL` opens the console against a Kraft on another machine after a password sign-in, keeping a revocable session instead of using the server's token. (#1330)

- A fix-loop repair can re-run CI jobs that failed outside the code (a download 504, a runner that went away) with `kraft item rerun-ci`, instead of the item stopping stuck. A stop after re-runs says the failure was infrastructure. (#1337)

- Review page: the toolbar counts unresolved threads, and its arrows (or `]` and `[`) step through them, opening a folded or other file to show each one. (#1339)

- Running work looks the same everywhere: blue, with a light moving along running nodes and ticks and a breathing dot beside running sub-agents, tasks and checks. Amber now means only that something needs you. (#1342)

- `kraft console` draws running work in blue, with a spinner on the running node and a breathing dot on its current task and session (steady without truecolor or with `NO_COLOR`); amber now means only that an item needs you, a failed item's place is red, and an escalated item no longer spins. (#1349)

- `kraft view list` and `kraft view watch` print the status the web board and console show (`running`, `needs you`, `failed`, …), with running in blue and done in green. `--json` rows and MCP `list_work_items` carry `display_status`. A script that reads the STATUS column should read `--json`'s `status` instead. (#1351)

- `kraft view list --status` (and MCP `list_work_items`) also takes the words the STATUS column shows, such as `failed`, `running` or `needs you`. A word both have, like `waiting`, still means the stored status. `kraft view show` (and MCP `get_work_item`) now include the displayed status. (#1352)

- The item page draws a sliced item's group as its path: the shared groundwork, one box per slice opening its own item, and the join. Its nodes open on their own view, and the chain says which phase the group is in. (#1357)

- A slice's crumbs name its parent, and a sliced item's crumb lists the parent and its slices to jump between them. (#1358)

- A test scope's `concurrency_group` in `repos.yaml` runs heavy suites one at a time on the local worker, across work items and repos. (#1381)

- A test scope's `concurrency_group` now also runs one at a time on each remote machine; two machines of one runner group can each run one. A step waiting on a named machine or on `any` now says why on the board, whatever the reason. (#1384)

- Kraft runs on Python 3.15, and CI tests it. Vector search doesn't install on 3.15 yet, because `onnxruntime` has no build for it: install Kraft with `--python 3.14` to use it. (#1386)

- Console: update a remote server from the Server screen (#1394)

- Kraft Lite runs Kraft's own method for a `kraft:<name>` task (spec, plan, code review, fix-loop judge, merge request metadata and the rest) when nothing is bound to it, instead of a one-line prompt. (#1395)

- Kraft Lite reads a plan's `## Slices` section in Kraft's grammar (`kl.py plan-slices`), builds tasks in no slice as a first groundwork slice, and checks that a proposal covers every plan task (`plan-slices --check`). (#1399)

- Kraft Lite reads a stock Kraft home (`kraft-default:` chains), and its gates follow Kraft's rules: the final review needs its document, and a chain revision that changes nothing passes without asking. (#1400)

- New: a gate's page lists every round it went through, with how each ended, who decided and the note, and you can step back through them on the desktop and on a phone. (#1416)

- The `default` chain now runs a reviewer agent at every gate before you're asked: it sends back work that isn't ready and hands the rest to you marked **ready for you**, and never approves on its own. Turn it off for one item with `--no-auto-gate`, or for a gate with `auto_review: null` in an override. A chain that extends `default` and gives one of its gates an `auto_review` with an `id`, `kind` or `extends` is now refused; delete those keys and keep any `prompt`, `skill` or `harness` it sets. (#1417)

- New opt-in library task `resolve_rebase_conflict`: name it as `kraft-default:resolve_rebase_conflict` under `on_base_changed.on_conflict` and an agent resolves a rebase conflict before the item stops. (#1424)

- New: set `post_merge_publish_jobs` on a repository so a failed deploy-only post-merge job files a follow-up bead without pausing running items. (#1429)

- Changed: a `kraft` command run from a Claude Code session's shell is now recorded as an assistant's, not a person's. Set `KRAFT_CLIENT=cli` for a command you mean to make as yourself. (#1430)

- A review gate's round now shows the review that closed it and the threads raised in it, on the review page, the gate view and the phone. (#1431)

- Add: a `kraft-sdlc` command, the same as `kraft`, so `uvx kraft-sdlc` starts Kraft and the MCP registry can list Kraft's MCP server. (#1450)

### Fixes

- `POST /api/triggers` now answers 422 with the reason, not 502, when a chain breaks an administrator maximum. (#1217)

- Fix: Re-running `kraft admin init` refreshes skills when its MCP server is already registered. (#1227)

- Fix: git fetch and push over HTTPS with an API-token forge account no longer fail on macOS with "error setting certificate verify locations". (#1238)

- Fix: on macOS, a sandboxed step could lose its last output (often the agent's result) when it ended at the wrong instant. (#1241)

- Fix: the server's stale-pidfile check no longer crashes when macOS refuses to read a process's command line. (#1242)

- Fix: a fix-loop round that changes nothing stops the node for a person, instead of measuring the same code again. (#1244)

- Fix: `kraft admin stop` no longer prints a "removed a stale pidfile" note about the server it is stopping. (#1253)

- Fix: the review page shows a thread only with its file one file at a time, and offers the whole change for a thread on a file the comparison leaves out. (#1259)

- Update pydantic, websockets, react-router-dom, lucide-react and ws to their latest patch/minor releases. (#1277)

- A malformed item draft now answers with a one-line error naming the op and field, instead of pydantic's raw multi-line message. (#1286)

- `kraft admin install-service` and `uninstall-service` no longer crash on Linux without `systemctl` (such as a container): install says there is no systemd user manager and writes no unit, and uninstall removes any leftover unit. (#1287)

- Fix: log lines in the web UI, and the test log a gate links to, no longer show colour codes like `[32m` from pytest output. (#1288)

- Fix: CI job log tails in the web UI, fix-loop prompts and post-merge beads no longer show raw ANSI escape codes. (#1289)

- Fix: the attach picker for a spec or plan now suggests the repo's markdown files as you type, including untracked ones and those in `.engineering/` and `docs/superpowers/`. (#1291)

- Fix: the search's Review row for an item at a gate opens that gate's document, not the bare diff. (#1292)

- Fixed: a draft pull request no longer stops its work item when GitHub refuses the reviewer request, as it does when the reviewer is the pull request's author; Kraft no longer tells the agent to take reviewers from CODEOWNERS. (#1297)

- Changed: the default merge-request description step leaves reviewers empty unless the repository's own rules name one, and no longer takes them from CODEOWNERS. (#1299)

- Fix: screen readers now hear a sub-agent's status, tokens and time on its row, and a task's sub-agents are read once per poll instead of twice. (#1304)

- Fix: a future-dated update cache no longer counts as fresh (#1313)

- Fix: Description box in new-item form now aligns with the other fields (#1315)

- `kraft view pipelines` and CI waits on GitHub no longer come back empty when a fork's pull request uses a branch of the same name. (#1317)

- Fix: a slice family that hits its shared cost cap sends one notification naming the parent, instead of one per slice. (#1321)

- Fix: Analytics counts a work item built in slices once, with its slices' cost, repairs and stops added to it. (#1322)

- Fix: a slice join no longer stops for a person when its conflict agent resolved the conflict but left a stray file behind. (#1323)

- Fix: a slice join's conflict agent that is paused, stopped or cut off by a restart gets a fresh turn when the item resumes, instead of the item stopping for you. (#1324)

- Fix: a slice join's conflict agent gets one fresh turn after a pause or restart; if it's cut short again, the item stops for you with the steps instead of running the agent again. (#1325)

- Fix: `kraft admin addon validate` names a chain that does not resolve by its file, once, instead of printing the add-on's folder in front of the file's path. (#1329)

- Fix: the review page draws the diffs in the same order as its file list, folders first. (#1336)

- Fix: a workspace item whose Kraft was killed mid member checkout now finishes its members on restart, instead of running root-only and opening a merge request for the root alone. (#1340)

- Fix: `kraft repo` updates now report a non-JSON server answer as an error instead of treating it as the saved repository. (#1353)

- A running node's light no longer sticks out past its border on 1x screens. With reduced motion, a running node now shows a still lit arc instead of a full border, so it stays distinct from a current node that is not running in the mono colour scheme. (#1354)

- A sliced work item's detail no longer reads every plan task done once its shared groundwork finishes. Until its slices join, it counts the groundwork and the slices whose items completed. (#1359)

- A sliced item's own crumb no longer opens a menu of its slices; its **slices** node lists them. A slice's crumb still lists its parent and the other slices. (#1363)

- An archived slice's page still shows its changed files and **Review changes**, read where the join replayed its commits onto its parent's branch, for as long as the parent has a worktree. (#1364)

- A slice that retries itself after a failure is no longer rebased onto the base branch, so it stays on the parent's fork commit and its diff no longer counts the parent's groundwork. (#1366)

- A sliced item's row on the board lists only the slices that need you, each by its own name, and fits a phone's screen. The desktop board's Show slices toggle is gone. (#1367)

- An item whose test scope calls a `just` recipe its base branch lacks now stops as a configuration problem naming the recipe and the base, instead of failing its tests and spending a repair. (#1379)

- Fix: the Kraft plugin skills route each job to one skill and no longer suggest a command that blocks the shell or a tool that refuses the stop (time caps, agent questions). (#1389)

- The code review step is read-only, and the worker skills close several gaps: reviewers change nothing, review-bot triage keeps only severities that get fixed, and repair skills report what they leave. (#1391)

- Docs: the HTTP API reference keeps the stable routes, the work item object and the routes a script calls; `/openapi.json` now tags and describes every route and covers the rest. (#1392)

- Fix: the Kraft plugin skills now give accurate instructions for deciding gates through MCP, connecting a repo and checking config. (#1411)

- Fix: Kraft Lite's `approve --slices` now refuses a slicing that leaves a plan task out, instead of approving it. (#1412)

- Fix: a rebase conflict hit while waiting on CI stops as a conflict that escalation can pick up, not as an infra stop telling you to reinstall Kraft. (#1414)

- Fix: an agent in a `read_only` step is told to change nothing instead of to commit and run tests, and Kraft Lite now carries `read_only` and tells its agent the same. (#1415)

- Fix: Kraft Lite skills now say how to resume a slice child, handle a re-steered fix loop and a shipped-method task, and review a gate with the reviewer's own method. (#1419)

- Fix: worker skills give clearer rules to the agents that review, plan and describe a change. (#1421)

- A forge task's rebase conflict in a node with no fix loop now shows git's `rebase onto <base> failed:` line in the stop reason. (#1425)

- Fix: a test step queued for a concurrency group no longer starts after its work item is paused. (#1427)

- Fix: Treat cancelled, never-started CI jobs as infrastructure failures. (#1428)

- Fix: a work item cut from an older commit no longer overwrites the saved test-selection record of a newer one, so after a change to a widely imported module the next item no longer runs nearly the whole suite. (#1446)

- Build: dependency updates: fastapi 0.162.2, pydantic 2.14.3, vite 8.3.6, shiki 4.6.0, lucide-react 1.70.0 and others. (#1448)

## 2.5.0

### Highlights

- New: a GitLab forge account can be `client: api`: Kraft runs every forge node and forge read over GitLab's REST API with the account's token, without `glab`, on gitlab.com or a self-hosted GitLab on any domain or path. A refused token stops the item naming the account and how to fix its token source. Fix: a pipeline with more than 100 jobs now reads all its jobs (up to 1,000) on the `glab` backend too. (#1218)

- New: a GitHub forge account can be `client: api`: Kraft runs every forge node and forge read over GitHub's REST and GraphQL APIs with the account's token, without `gh`, on github.com, GitHub Enterprise Server and `ghe.com`. A job log is fetched from GitHub's storage without sending the token there. A single sign-on stop names the API account. Fix: a run with more than 100 jobs is now read in full with `gh` too. (#1221)

### New

- New: Kraft's repository is a collection, `kraft-sdlc`. Install `kraft-default` for Kraft's shipped chains kept current, or `kraft-superpowers` for the same chains run with superpowers' methods for the spec, plan, implementation, repairs and review feedback. (#1112)

- New: `kraft admin addon collection add SOURCE --replace` moves a collection to a fork, a mirror or a local directory; its add-ons switch over through the next reviewed update. (#1133)

- Merge request descriptions no longer end with a commit list and branch line. When the agent writes no description, the work item's brief is used. Every description ends with a short "Opened by Kraft" footer naming the work item, which `attribution.mr: false` in `policy.yaml` (or Settings › Policy › Housekeeping) turns off. (#1157)

- New: `kraft admin doctor` warns about a review bot that has never posted in a repo across three items, and about repos whose bot summaries nothing reads; each settled review records which bots posted (`automated_review_settled`). (#1163)

- Agents that work a merge request now follow the repository's own pull-request rules: its committed steward or babysit skill under `.claude/skills/` or `.agents/skills/`. (#1164)

- Change: a collapsed sidebar opens when you hover its button in the top-left corner, instead of when the pointer reaches the window's left edge, and the button shows the Board's Needs you dot. (#1174)

- New: a gate's reviewer can check first (`auto_review_mode: checks_first`). It rejects work that is not ready or hands the gate to you as "ready for you", and never clears the gate itself. A `gate_reviewer` task ships in the library. (#1175)

- File a work item with a chain of its own (**Customize for this item**, `kraft item create --chain-file`, or MCP `chain_yaml`). Custom prompts, commands, tools or gates in it run only after a person approves the chain in the web UI. (#1181)

- New: `kraft view mr|pipelines|jobs|job-log|merged|labels` and matching MCP tools read an item's merge request and CI through Kraft; Kraft's own skills use them instead of `gh`/`glab`, so a sandboxed worker no longer needs a forge CLI or login. A workspace member is read with `--repo`. (#1185)

- New: `config/forges.yaml` names forge accounts, `kraft admin forge` manages them, `kraft repo connect` asks which forge a self-hosted host is, and an item keeps the account it started with. (#1203)

- New: a forge account can be `client: api`, its token read from git's credential helper, a command, an environment variable or a private file; the server tests it; `kraft admin doctor` and `kraft admin forge test` show who it signs in as and when it expires, and `kraft admin health` warns when it is refused or about to expire. (#1215)

- New: `kraft admin forge add|edit` creates and edits API accounts, a token can be pasted (`--token-stdin`) or read from a source, `kraft repo connect --client api` sets one up, and a forge stop that needs single sign-on links to the page that authorizes the token. (#1216)

- New: Settings › Forge accounts lists the accounts in forges.yaml with who each API token signs in as, when it expires, single sign-on and which repos it sees, and adds, edits, tests and removes them; a token is pasted once and never shown again. On a phone it shows every account, tests it, takes a new token and removes it. The browser can no longer replace a token that comes from a command; `kraft admin forge edit` on the server's machine still can. (#1222)

- New: on a `client: api` forge account whose token comes from a command, an environment variable or a file, git push and fetch over HTTPS use that token, per call and only to the repo's own URL: it is never written to `.git/config`, never seen by a hook, and repository config cannot route it elsewhere. A base fetch the token cannot authenticate stops the item naming the account, instead of starting from a stale base. (#1223)

### Fixes

- Fix: installing or updating a Kraft add-on downloads only the commit it reads, not the collection repository's whole history. (#1111)

- Fix: a mistyped `kraft` command or verb names `command` or `verb` instead of an internal field. (#1132)

- Fix: blocked browser storage or a refused Notification constructor no longer interrupts browser notification handling. (#1134)

- Build(deps): Bump qs from 6.16.0 to 6.17.0 in /vscode in the npm_and_yarn group across 1 directory (#1136)

- Fix: Kraft's push no longer runs a pre-push hook from a `core.hooksPath` inside the working tree, which the agent can edit, and logs a warning when it skips one; a hook from outside the working tree still runs. (#1137)

- Fix: Kraft stops an item for you, rather than pushing, when its own work changes `.lfsconfig`, since git-lfs on your machine would send the push's objects wherever that file points. (#1138)

- Fix: Kraft stops an item for you, rather than rebasing or checking it out on your machine, when its own work changes `.lfsconfig`, since git-lfs would fetch from wherever that file points. (#1139)

- Build(deps): Bump lucide-react from 1.59.0 to 1.61.0 in /frontend (#1145)

- Build(deps): Bump fastapi from 0.143.5 to 0.162.0 (#1146)

- Build(deps-dev): Bump vite from 8.3.4 to 8.3.5 in /frontend (#1147)

- Build(deps-dev): Bump ruff from 0.17.1 to 0.17.2 (#1148)

- Build(deps): Bump websockets from 17.2 to 17.3 (#1149)

- Fix: on a chain without the triage step, a review bot that only comments no longer stalls every item for 30 minutes; Kraft waits for the bot to go quiet after the push and reads its open threads itself. A GitLab bot's approval now counts as it having reviewed. (#1156)

- Fix: a multi-repo item no longer stalls for 30 minutes on a review bot that only comments; each repository's bot is waited for until it has finished with that repository's push. (#1158)

- Fix: a merge request description of long non-ASCII text no longer crashes the step that opens or updates the MR. The Policy page now says Housekeeping changes, the forge timeout included, apply as soon as you publish. (#1159)

- Fix: on a multi-repo item, a review bot's unresolved threads now reach the fix loop, with each member repo's paths given from the item's checkout. (#1160)

- Fix: a forge CLI that cannot start stops the item for you with the cause named, and a new auto-archive age applies as soon as you publish it. (#1162)

- Fix: a forge rate limit stops the item until the forge allows it again, instead of reading as a login failure, and gh's API calls go to the repo's own GitHub host. (#1170)

- Fix: Kraft's push from the host runs no git hook, so a hook that reads the working tree (pre-commit's pre-push, say) can no longer run an agent's commands outside the sandbox. Your own pre-push hooks no longer run on Kraft's push; Kraft uploads Git LFS objects itself. (#1172)

- Fix: the agent that answers review comments now starts on every harness, and is no longer told to commit and run tests while answering. (#1183)

- Fix: on an in-place item, the review reply agent and a gate reviewer that checks first no longer switch or touch your checkout: each works in a throwaway copy of the item's branch. (#1187)

- Fix: in place, the checks-first reviewer and the reply agent keep your other MCP servers in their copy of the branch, and a `kraft admin start` that loses its port to another process exits before it marks running sessions unknown and stops their items. (#1193)

- An agent can no longer put its own text into a task without a person seeing it. A node's `extra_prompt`, a retry that changes a task's prompt or command, and writing or applying an item's chain draft now answer `403` to an MCP session or a Kraft worker; a person's web UI and terminal are unchanged. (#1194)

- Fix: a Claude worker whose `kraft` MCP server cannot start, because its registered command is not on the worker's `PATH`, is refused at launch with the fix named instead of failing at its first permission ask; `kraft admin doctor`, `/api/health` (`mcp_command_on_path`) and `kraft admin worker check` report it. (#1199)

- A repo an agent connects with its own test or setup command is saved disabled. An agent cannot file or start work on a disabled repo, or change a connected repo's commands. A person reads them and enables the repo in Settings › Repos. (#1201)

- Web UI: the side pane slides out of its rail when expanded and back into it when collapsed. (#1211)

- Fix: a trigger filed with a symlinked or `~` repo path is stored under the connected repo's own path. (#1212)

- Fix: an item filed through `kraft item create` with a symlinked repo path is stored under the connected repo's own path. (#1214)

## 2.4.0

### Highlights

- `runner:` runs a step on a registered machine (`kraft admin worker add`) instead of the server. The step's commits and files go to the machine, its log and status come back while it runs, and a server restart reattaches it. (#1067)

### New

- Fix: the review page's diff no longer shows main's commits as the item's change after main is merged into its branch, and its file tree can be resized by dragging its edge. (#1056)

- Add: remote workers, part 1: register other machines in `workers.yaml` with `kraft admin worker add`, connect them by dial-in token or ssh, and see in `kraft admin doctor` whether each is up. (#1057)

- Add: list several automated reviewers on a task, repo or work item; the review wait now settles on each bot's activity, and a cheap read-only agent step decides which of their feedback needs fixing. (#1064)

- Remote workers: a step on a machine survives a dropped connection (in ssh mode a background process on the machine keeps it) and is delivered when it returns; the server and the machine each give up after `give_up_after` (default 2h, counting only time the server was awake), and the time cap and idle limit are enforced on the machine too. Settings › Workers lists the machines, a step shows which machine ran it and since when it is unreachable, and `kraft admin doctor` names a chain placed on a machine that is not in `workers.yaml`. (#1068)

- Sandboxed items can now run on a remote machine: the machine builds the item's sandbox itself and fails the step if it cannot. (#1069)

- VS Code: **Open Config…**, the gear on the board, lists Kraft's config files and chains with a line on what each holds, and opens the one you pick. (#1073)

- VS Code: **Open Config…** also offers `sandbox.yaml` and `detectors.yaml` before they exist; saving creates them. (#1074)

- A local worker now runs every local step, so stopping, restarting or updating Kraft within a major version no longer ends running steps of worktree items; `kraft admin stop --now` stops them as before. Settings › Workers lists the worker. (#1079)

- Verification can run a test scope's `targeted_command`, a command that runs only the tests a change affects, in place of its full `command`. A chain picks with `suite: targeted | full` on its verify task, and `kraft repo connect --verify` checks the targeted command. (#1081)

- `carry` in `repos.yaml` names a test-selection tool's state files (such as `.testmondata`). Kraft seeds them into each new worktree and saves them back after a passing targeted round, so the tool stays warm across worktrees. (#1082)

- A step's `runner:` can name a group of machines in `workers.yaml`, and the local worker can join groups and take a limit (`local: capacity:`). (#1102)
- A machine caps the steps it runs at once with `capacity:` in its own `machine.yaml`. The server sends it no more, and places a step a full machine would refuse on another free machine. (#1102)
- Settings › Workers can add, edit, enable, disable, re-token and remove machines. `kraft admin worker` gains `edit`, `enable`, `disable` and `rotate-token`, and the MCP tools `edit_worker` and `rotate_worker_token` do the same. Removing a machine that is running a step is now refused instead of cutting the step short. (#1102)

- A repo with submodules can now run on a machine, as long as the item declares no workspace members. Its submodules stay uninitialized there, and Kraft refuses a machine's commits that add or move a submodule pointer. (#1104)

- Git LFS repos run on remote machines that have git-lfs installed: their LFS files travel with the step, and the server verifies each returned object against its pointer before storing it. (#1105)

### Fixes

- Fix: a final review opens on the whole change, not only on what changed since a review at an earlier gate. The phone gate screen says when it shows only part of the change. (#1058)

- Settings › Storage: Clean up now shows each item as it is cleaned up and a bar counting items done and space freed, instead of waiting silently. (#1059)

- Settings › About links to Kraft's source on GitHub. (#1060)

- Fix: opening or closing a changed-test-scope task on the node canvas zooms smoothly instead of snapping to the new zoom after the move. (#1061)

- Fix: an item paused because another merge broke its base now stops its running step and starts no new one, instead of letting the step carry on, run fix rounds and commit while the item showed as paused. (#1062)

- Fix: an item paused because another merge broke its base now says so on its Paused card, with a link to the item that broke the base and the follow-up bead. (#1063)

- Fix: an implementing agent runs the tests for what it changed instead of the repo's whole suite; the test scopes are left to verification. (#1065)

- Build(deps-dev): Bump the npm_and_yarn group across 1 directory with 3 updates (#1070)

- Build(deps): Bump the uv group across 1 directory with 3 updates (#1071)

- The shipped `fast` agent profile runs Haiku at medium effort instead of low; existing installs keep their own setting. (#1075)

- Fix: an item's clock, and analytics' lead time, count from when its chain started, not when it was filed, so a wait behind a dependency no longer counts; an archived item's clock stops when it ended, not when it was archived. (#1080)

- The VS Code extension lists `workers.yaml` in Open Config and checks it against a schema. (#1084)

- A post-merge CI wait on a merge commit that no CI ever runs for, such as a merge into a branch whose workflows run only on pull requests, now passes after 5 minutes and records `post_merge_ci_absent`, instead of waiting out its 90-minute cap and stopping for a person. (#1086)

- `post_merge_ci` on GitHub no longer passes as "no CI" when the merge commit's CI reports from an app other than Actions, as a check run or a commit status. (#1092)

- Build(deps): Bump pillow from 12.3.0 to 13.0.0 in the uv group across 1 directory (#1093)

- `post_merge_ci` watches the commit the item merged, not the base branch's newest commit, so a busy base no longer keeps an item waiting or reports a later PR's red run as its own break. (#1095)

- Fix: a repair that says a node's failure needs a code fix now hands it to that node's fix loop, judged first, instead of stopping the item. (#1097)

- Fix: verification measures a rebased branch from where it now forks, so the base branch's newer commits are no longer counted as the item's own changes. (#1099)

- Fixed: on a machine, a step that follows a local commit or a rebase of the item's branch is published instead of being kept unsynced. (#1107)

## 2.3.0

### Highlights

- Add-ons can build on another add-on: name a parent and a version range in `requires.addons`, inherit its chains, components, steering, skills and profiles, and override, extend or `remove:` what you inherit. `kraft admin addon validate --with DIR` checks a child against its parent's collection. (#982)

- Update and restart when Kraft is free: mark a release on the About page or with `kraft admin update --when-free`, turn on auto-update (minor and patch releases) and restart-when-free in `update.yaml` or About, and optionally limit both to allowed hours. Both are off by default; a failed unattended update goes back to the previous version. (#1047)

### New

- Library: drag the list's edge to resize it, and filter it by source (Local or a specific add-on) as well as by kind. (#981)

- Templates screen, chain pickers, phone, chain canvas and `kraft admin templates show`/`library` mark a child add-on's entries as inherited, overridden or added. (#984)

- A library can name a skill or agent profile a child add-on inherits under the child's name (`team-payments:deploy-review`), and a work item that reads a child add-on keeps its whole tree: it pins every ancestor, and a revision or launch that would run a child on another version of a pinned ancestor is refused. (#985)

- Add-ons: installing an add-on that builds on another also installs the add-ons it builds on, under one review. An update that only a version range holds back now waits (`held`, `--check` exits 1) instead of being refused, and an add-on and the add-ons it builds on update together under one review. (#986)

- Add-ons: auto-update now moves an add-on and the add-ons it builds on together, across collections, and holds the whole set for a person when any member needs one. A parent update that would widen a child add-on is held. (#987)

- Kraft Lite: run a large plan as slices across several sessions, with a controller session that starts, answers, reviews and merges them. (#1005)

- Merge trains and merge queues: when a GitLab merge train or GitHub merge queue rejects a merge request, Kraft now repairs the failure and takes the fix back through the MR pipeline and final review before merging again, instead of waiting out the merge timeout. (#1014)

- `kind: os`: a sandbox with no container, fenced by bubblewrap on Linux, with an `expose:` list for toolchains outside the system directories. An older Kraft cannot load a snapshot that holds `kind: os` or `expose`. (#1017)

- Kraft Lite now runs Kraft's own V1 chains and library: bind a task by its Kraft name in `.kraft-lite/bindings.yaml`, and slice any chain with a plan gate and a build node. Upgrading: run `python3 kl.py migrate` once in each repo that used Kraft Lite; until then its verbs refuse and say so. A run sliced or on a custom chain at upgrade time must finish on the previous version, or be closed with `migrate --abandon <chain-id>`. (#1018)

- `kind: os` sandboxes now run on macOS, under Seatbelt: the host's own agent CLI and toolchain, fenced off from Kraft's control plane and your home folder, with no container. (#1024)

- Kraft Lite's sliced runs now have guides for Gemini CLI, Antigravity, Amp and OpenCode, install steps for each, and on any other harness the controller looks up how to start and message child sessions itself before falling back to one session. (#1031)

- New: `agent_idle_minutes` in `policy.yaml` (default 30, 0 = off) kills an agent session that writes nothing to its log for that long and stops its item for you. (#1043)

- `kraft item retry --sandbox-from-config` gives a stopped item the sandbox its repo's `repos.yaml` entry sets now, instead of filing it again. (#1045)

### Fixes

- Build(deps-dev): Bump vite from 8.3.1 to 8.3.4 in /vscode in the npm_and_yarn group across 1 directory (#989)

- Build(deps-dev): Bump @playwright/test from 1.64.0 to 1.64.1 in /frontend (#990)

- Build(deps-dev): Bump pre-commit from 4.6.2 to 4.7.0 (#991)

- Build(deps-dev): Bump vitest from 4.1.11 to 4.1.12 in /vscode (#992)

- Build(deps-dev): Bump ovsx from 1.2.0 to 1.3.0 in /vscode (#994)

- Build(deps-dev): Bump vitest from 5.0.3 to 5.0.5 in /frontend (#995)

- Build(deps-dev): Bump ruff from 0.17.0 to 0.17.1 (#996)

- Build(deps): Bump lucide-react from 1.55.0 to 1.59.0 in /frontend (#997)

- Build(deps-dev): Bump jsdom from 30.1.1 to 30.1.3 in /frontend (#999)

- Build(deps-dev): Bump @testing-library/user-event from 14.6.7 to 14.6.8 in /frontend (#1000)

- Build(deps): Bump certifi from 2026.7.22 to 2026.10.19 in the uv group across 1 directory (#1006)

- Fix: copying or detaching a child add-on's chain or component now keeps the child's overrides, and an inherited agent profile's fallback keeps pointing at the add-on that defines it. (#1007)

- Build(deps): Bump fastapi from 0.143.0 to 0.143.5 (#1009)

- Build(deps): Bump virtualenv from 21.14.2 to 21.14.9 in the uv group across 1 directory (#1019)

- Fix: Kraft Lite on a beads store now replaces a label it changes instead of keeping the old one beside it, so a merged slice reads as merged and the next slice starts. (#1025)

- Fix: Kraft merges only the code the final review approved, so an escalation, handler or other change after approval sends the item back for review; gate approvals are read per gate; the Templates screen draws and edits a merge node's `on_merge_rejected`. (#1026)

- Kraft Lite: an artifact path that starts or ends with whitespace is refused, since bd could never remove its label later. (#1032)

- Fix: a work item resumed after a pause writes its result where Kraft reads it, instead of into the paused session's folder. (#1033)

- If Kraft crashes after pushing an item's branch but before recording the push, its next rebased push no longer refuses Kraft's own commits as someone else's. (#1037)

- Fix: a harness that writes its result file atomically (a temporary file, then a rename) no longer fails inside a docker, podman or `kind: os` sandbox. (#1038)

- Fix: a sandboxed item keeps the harness hosts and the `env:` / `env_passthrough` names it was filed with. Editing a harness file or `repos.yaml` afterwards no longer widens what a running item can reach. (#1039)

- Fix: a double-click on a board row or a graph node opens it without first flashing the side pane. (#1040)

- Fix: approving or skipping the final review now has to name the head you were shown (`--head`), and the forge merge is pinned to it, so a commit pushed after the review goes back for review instead of merging. (#1041)

- A cap stop that has no limit to raise (a node's time cap, a gate timeout) now offers Retry on the board, the phone and the item page, not Raise cap. (#1042)

- Fix: the review page's changed files are a nested folder tree again, never scroll sideways onto blank rows, and the item page's diff count updates as each plan task finishes. (#1050)

- Fix: on an item's page, `on_failure` handlers' tasks are drawn as boxes you can open, hung off the node, step or task they belong to; an escalation shows only on the pass it happened in, and the review page no longer hides its toolbar and leaves a gap under the bottom bar. (#1051)

- Fix: the board, item, library, new work item and Chains pages no longer slide under their header and leave a gap at the bottom. (#1052)

- Fix: retrying an item that a time cap, a budget cap or rate-limit retries stopped, including through **Raise cap** and `raise-budget`, starts at the step it stopped in instead of rerunning its node from the first step. (#1053)

## 2.2.0

### Highlights

- Chains can extend a chain: `extends` plus `remove`, `add` and `overrides`, so a shared chain can be customised without forking it. (#974)

### New

- A repository's `.kraft/` can build on an add-on's chain: list the add-on under `addons:` in `.kraft/library.yaml` and extend its chain by the add-on's own name. An add-on update that would break such a chain waits for a person instead of being refused. (#975)

- Edit a chain that extends another on the Templates screen: every change is an edit to its parent. Duplicate and Add to my library can extend a chain instead of copying it, and an extending chain's pane changes its base or detaches it. (#976)

### Fixes

- Fix: the sidebar's version and update badge stay on screen on a page taller than the window, such as Settings › Storage with many worktrees. (#970)

- Fix: on GitLab, the CI wait and the merge node now read merged results pipelines instead of waiting for one until they time out. (#973)

- Fix: Change base lists what it keeps and drops one row per entry, and refusals from Change base and from a new chain are shown as error toasts. (#977)

- The web UI and the console draw Kraft's default look, Ink with a violet accent at the full colour amount, from the start: the web UI no longer shows Graphite until the server answers, and the console's colours follow it. (#979)

## 2.1.0

### Highlights

- Add-ons and collections: share chains, library components, skills and agent profiles as an add-on in a git collection. `kraft admin addon` adds collections and installs, updates and removes add-ons; each is pinned to a commit, reviewed before every update, read-only in the Templates screens, and can update itself when the change cannot widen what a run reaches. See the new guide, Share chains with add-ons. A connected repo can share its own the same way, from `.kraft/` on its default branch: `kraft repo library` reviews and takes it. (#700)

- `kraft console`: a terminal UI for Kraft. The board, an item's document, history, log and diff, the server, repos and add-ons, in the web UI's words; every `kraft` verb also runs from its prompt. (#904)

- **In-place items.** A repo, or a single work item, can now run in the repo's own checkout instead of a per-item git worktree: `worktrees: false` in `repos.yaml`, `kraft repo connect --in-place`, or `kraft item create --in-place` / `--worktree`. Kraft runs one in-place item per checkout at a time, never forces, sweeps or deletes anything in it, and stops the item with a new `checkout` stop when something in the checkout needs you. (#953)

### New

- Feature: a start request (resume, retry, raise-budget, or create with autostart) made while every `max_concurrent` slot is busy now queues the work item with the new `queued` status and starts it, oldest first, when a slot frees, instead of answering 409. (#651)

- New: `kraft item create --after ID` makes a work item wait for other items. Started before they complete, it is `blocked`, and Kraft starts it once they have all completed; `kraft item unblock` drops the wait. (#653)

- A fix-loop step that runs several tasks in parallel can be selected on the node canvas: it has its own panel listing its tasks, and a link to it opens it. (#659)

- A blocked item now lists the items it is waiting on, on its page, in the board's side panel and on the phone, with **Unblock** to stop it waiting. The full new-item page can choose what a new item comes after. (#669)

- On the review page, ticking **Viewed** folds the file, arrows on each block of changes show the unchanged lines around it so you can comment on them, and the file tree shows each file's kind. (#671)

- On a phone, a node with a fix loop shows each of its rounds, the loop's repair and judge open like any task, a task's attempts are counted inside the round, and a test task lists the scopes it ran. (#682)

- On a phone, a test scope opens on its own screen, with its command, the paths that select it, how the other rounds treated it, and its log. (#683)

- A gate rejection gives the nodes it re-runs their fix-loop rounds back. Each time the chain runs a node again (after a rejection, a retry or a base change) is a pass: the desktop and the phone let you pick an earlier pass and read its rounds, tasks, logs and test scopes. (#688)

- Policy: `storage.worktrees.limit` and `quota` bound the disk worktrees use. Over the quota Kraft warns; over the limit it holds starts that would create a new worktree until space is freed, and says why in the queued answer, `/health`, doctor and a `work_item_storage_held` notification. (#701)

- Add `kraft view storage`, `kraft item archive` and `kraft item restore`, and `GET /api/storage` and `POST /api/storage/preview`, to see what the worktrees use and free it from a shell; a storage limit added by a reload or a Policy save now takes effect at once. (#704)

- Add: `storage.worktrees.auto_cleanup` in `policy.yaml` lets Kraft archive completed and abandoned items itself, oldest first and never one that ended within `min_age`, when worktree usage is over `storage.worktrees.limit`. Off unless set. (#708)

- Add a Storage page under Settings: worktree use against the quota and limit, the totals by category, and a clean-up of finished items that shows what it would free and what it would lose before it archives anything. (#710)

- Add: a connected repo can share chains, skills and agent profiles from `.kraft/` on its default branch. `kraft repo library` reviews and takes them, and new items in that repo run its `default` chain. (#726)

- Add: a repository's entry can set `library_auto_update: true` so its repo library takes text-only changes (prompts, messages, descriptions, and skills no gate reads) on the daily check without `kraft repo library`; anything else still waits. (#727)

- VS Code extension catches up with Kraft 2.0: the board shows the server's stops, actions and repo scope; review comments are the server's review threads; file work, watch worker logs, search, and act on many items at once without leaving the editor. The web UI also offers only the actions the server admits, and pre-2.0 work items no longer cause server errors. (#741)

- A repo library is now visible only to its own repository's work items, and every file Kraft reads from an add-on's or repo library's store is checked against its digest when it is read. A chain revision or an item draft can add a node that extends an add-on's component. A repository connected with submodules, or with a repo library, never gets an add-on's namespace as its id. (#756)

- A work item's files now live in one folder of its own, `run/items/<id>/`, outside its worktree, so nothing Kraft keeps for itself can reach a merge request. New work items get 8-character ids, and sessions get 6-character ids unique within their item. Outside its item, a session is written `<item>/<session>`. A work item can be named by the start of its id, 4 characters or more that no other item's id shares, wherever a command, MCP tool or API route takes one. Every existing id and file keeps working where it is. `kraft admin doctor` counts worktrees that still hold old `.engineering/` documents. (#767)

- The board, work item page and analytics were reworked from a design review: one primary action per item state, a failed card that says why and a finished card that shows the outcome, a chain graph that fits beside its pane, a "Waiting at each gate" view in analytics with the same filters on desktop and phone, stop kinds told apart without colour, a larger type scale (13px meta, 12px labels, 14px board titles), a gate review page that names the decision and says what Approve starts next, long chains folded into stages on the item graph, a keyboard-shortcuts dialog, and a phone gate card that opens its review before you approve. (#806)

- Every dashboard area outside the board, item page and analytics was reworked from a design review. These are the main changes: (#829)
- **Correctness:** five places where the UI said something false are fixed. (#829)
- **Type:** text sizes come from shared tokens. (#829)
- **Amber:** it now means only that a person is needed. (#829)
- **Disabled controls:** each says why. (#829)
- **Phone and desktop:** they use the same words, and new items start paused everywhere. (#829)
- **Config panes:** each is grouped and folds what is at its default. (#829)
- **Review:** you can approve with no comments. (#829)
- **Library:** it has an overview. (#829)
- **Repos:** the list says whether a repo can run work. (#829)
- **Harnesses:** each shows whether its CLI is installed. (#829)
- **Notifications:** browser permission comes first. (#829)
- **Policy:** sections show as tabs. (#829)
- **Auto-intake:** it validates repos and schedules. (#829)
- **Settings:** the pages share one frame. (#829)

- VS Code: gates arrive with the item's title, a coloured icon and a bell in the status bar; approving a gate that merges asks first on both routes; default keys for Next Gate, Approve, Reject and Submit Review; an Open submenu; titles instead of ids in every prompt and toast; screen-reader labels; and the gate opens as a rendered preview in a fresh window. (#865)

- Long chains are drawn as one chain: an overview of the whole chain sits over the full-size chain on the item page, the new-item page and the Chains editor. (#872)
- The web UI names nodes by what they are ("approve spec"), shows an offline banner on every page, titles each page, and has `?` shortcut help everywhere. (#872)
- The board filters by gate and stop reason, offers bulk Retry and Resume, and Analytics rows open the board filtered to them. (#872)
- Phone Chains edits drafts, like phone Library; code and board preferences move to their own Settings › Board & code page. (#872)
- Change review has one "Request changes" action that opens on writing the note. (#872)
- The docs site: exact error text and config keys lead in search, a generated Unreleased page on `/next/`, concepts that open with their model, guides with one golden path, and a shorter first-time path. (#872)

- New: a demo of the web UI on the docs site, on sample data in your browser, with no install, server or agents. Each release's docs link to the demo of that release. (#909)

- The item page's status cards fold to one line from their title, and start folded in a node's view. (#937)

- Diffs and code in review comments and gate documents are now coloured by Shiki in 60 languages, including Java, PHP, Python, Perl, Ruby and Jinja. (#944)

### Fixes

- Fix: the board's bulk Pause now includes items waiting on an agent rate limit. (#646)

- Fix: a worker session that ended in a merge conflict or an infrastructure stop is drawn as failed on the item's graph, not as done. (#647)

- Fix: a gate review verdict is now ignored unless the review session finished (`done` or `done_with_concerns`), so a session that was capped out, paused or errored can no longer approve or reject a gate. (#650)

- Fix: a fix loop with more than one repair task, such as the merge-request feedback loop's `repair` and `sync`, drew its first task off the loop on the node canvas. A loop step with several tasks now draws as one box that opens into its parallel tasks. (#656)

- Fix: an item's badge no longer goes stale after an abandon, a gate decision, an archive or an escalation turn, and a slow refresh can no longer erase an event that arrived while it was loading. (#657)

- Fix: the work brief names the checks that did not run and how many repair attempts were allowed, and no longer adds sections that only say there is nothing to report. (#658)

- Fix: `notify.yaml` refuses an event type it does not know instead of accepting a typo that never notifies. A file that already has one stops loading until the name is fixed. (#660)

- Fix: what a task flagged about its own work is shown again where a gate is decided: in the gate's panel, in `kraft view show`, and in the `get_work_item` tool. (#662)

- Fix: a malformed webhook URL such as `http://[x` is refused by Settings instead of answering 500. `kraft admin doctor` reports a `notify.yaml` that does not load or is enabled with no webhook URL. (#664)

- Fix: a node measured again no longer reads the findings, or the pending question, of a step that did not run this time. (#665)

- Fix: a queued start that fails now says so in the item's timeline instead of dropping out of the queue silently, and raise-budget, skip and escalate tell a queued or blocked item how to take it out. (#666)

- Fix: a queued or blocked item that is stopped or moved by something other than the queue now says so in its timeline, and pausing an item the queue is starting says it is starting instead of that it is paused. (#667)

- Fix: a shutdown that lands while Kraft is starting a queued item is no longer lost: the server stops, and the item goes back in the queue in its place for the next start. (#668)

- On the review page, a comment on an unchanged line stays under its line after a reload. (#673)

- On an item's page, a test-scopes frame for an item in one repository shows only its scopes, without the repository's number, name and status, and every such frame is now only as wide as its contents. (#680)

- Fix: on an item's page, a task's token count left out cached tokens, so a running Claude task could read "28". It now counts them and shows new and cached tokens apart, with every kind on hover. (#685)

- Fix: a task, step or node skipped while it waits on CI or a review no longer stays "waiting" on the item page; a skipped task now reads "skipped". (#686)

- Fix: a node's or item's token total now says when its output count is missing a session's, as `at least N out` or `out not known`, instead of presenting the sum as complete. (#689)

- Fix: a waiting item's row on the board now names its node ("verification · next check in 1m") instead of showing only the time. (#690)

- A test task reads failed when one of its scopes failed, even if a later one passed. On the desktop, a scope that a round ran more than once offers its earlier runs, and a one-repository item's test task no longer counts or names its repository. A scope link that matches nothing says why. (#697)

- On the desktop, the fix-loop round and the pass a node shows are in the page's address, so a link opens on them, as it does on a phone. (#699)

- A pass that a gate's reviewer started by fixing the work itself says "after a fix at …", not "after a reject at …". (#702)

- Fix: on the phone, a blocked item's card links each item it waits on, and its text says that Unblock starts the item without them. (#705)

- Fix: a work item waiting on another item before its first node is listed under Not started, not Running, on the board and in the VS Code extension. (#706)

- Fix: the MCP gate and lifecycle tools (`approve_gate`, `reject_gate`, `resume_work_item`, `retry_work_item`, `raise_budget`, `skip_work_item`, `complete_work_item`, `cancel_work_item`) no longer return the item's frozen chain, saving about 25k tokens of agent context per call. (#712)

- Fix: a finished item's card on the board shows its whole chain instead of a shortened one. (#713)

- Fix: a work item whose GitHub pull request conflicts with its base branch is rebased at once, instead of waiting for CI that GitHub never starts until the wait times out. (#717)

- Fix: a pause, skip or cancel no longer waits out the kill grace when a process was forked at the moment of the stop. (#719)

- The docs now live at https://kraft-sdlc.dev. (#730)

- Fix: when a restart from VS Code doesn't happen because Kraft is still running (you answered no to the running-agents question), the notification says Kraft is still running instead of offering Start Kraft. (#747)

- Build(deps-dev): Bump vite from 8.3.2 to 8.3.4 in /frontend (#775)

- Build(deps-dev): Bump @playwright/test from 1.63.0 to 1.64.0 in /frontend (#778)

- Build(deps-dev): Bump @vitejs/plugin-react from 6.1.1 to 6.1.2 in /frontend (#781)

- Build(deps): Bump fastembed from 0.8.1 to 0.9.0 (#782)

- Build(deps-dev): Bump ruff from 0.16.10 to 0.17.0 (#785)

- Build(deps): Bump pydantic from 2.13.5 to 2.14.1 (#786)

- Build(deps): Bump idna from 3.19 to 3.20 (#787)

- Build(deps): Bump lucide-react from 1.51.0 to 1.55.0 in /frontend (#788)

- Build(deps-dev): Bump @types/node from 26.6.4 to 26.6.5 in /frontend (#789)

- Build(deps): Bump fastapi from 0.142.2 to 0.143.0 (#790)

- Dashboard polish: menus and bars lift off the page in the light theme, backdrops dim, keyboard focus rings are no longer cut off and focus returns after in-place edits, long names and paths fit on the review page and phone, phone Chains show node names, and every write refuses while Kraft is offline. (#891)

- Dashboard consistency: buttons, link buttons, selects, empty states and section heads look and behave the same everywhere; phone and desktop word the same things identically; icon sizes and corner radii follow one scale; the sidebar and switches respect reduced motion. (#902)

- Chips and badges look the same across the dashboard, desktop and phone: read-only labels are square-cornered badges in one set of tones, and things you press are round chips that fill when on. (#907)

- Fix: `server.log` holds each log record on one line, so `grep` finds whole records; the terminal keeps its rendering. (#914)

- Gates read Review everywhere and a queued item offers Remove from queue; the board list is one Tab stop with j/k, g and a keys and rows lead with their reason; Appearance › Density works; a bad payload shows a reload message instead of a blank page; approving a gate no longer stalls when the semantic-search model cannot be downloaded; accessibility fixes in the Library, task panel, phone sign-in, review ranges and light-mode chips; the docs site keeps readers on its own origin and its LLM text renders diagrams. (#916)

- Fix: the chain canvas keeps the chain in view (a mouse wheel scrolls along a chain instead of off it) and a long chain's canvas fills the pane; Settings › Harnesses fills a wide screen instead of floating in the middle. (#919)

- Resume, retry, gate approval and `kraft admin stop` handle a slow or hung git checkout and rebase without leaving files, processes or a stuck item behind. `kraft item abandon` asks why and records it on the item and its bead, cancel closes the item's bead too, and saving repos, policy and intake settings keeps your comments and layout. (#928)

- Fix: after a retry, an item's history no longer shows "run forked" and "cap counters reset", and a gate the retry reopened, or a steer that never reached an agent, now reads in words (web item page and console). (#930)

- Fix: the node canvas no longer shows an "on failure" line on a pass where the on-failure handler never ran. (#935)

- Fix: an item page's Recent no longer says a session "is running" after a pause, cancel, skip or Stop escalation ended it; a stopped escalation turn reads "escalation stopped". (#938)

- Fix: an item's history no longer shows a raw event name for a cancel, an abandon, a Mark complete, a skipped task or step, or a session stopped, lost or resumed. (#941)

- Fix: pausing, cancelling, skipping or stopping an escalation in the instant an agent was starting no longer leaves that agent running or writes a "session started" event after the pause. (#942)

- Fix: a merge request whose description lacks a section CI requires is now repaired in the item's description document and its failed checks re-run, instead of stopping the item. (#946)

- Fix: a merge request stays a draft through CI repairs until the chain's `mark_ready` step, so the final gate comes before publication. A custom chain that merges without a `mr.mark_ready` step must now add one. (#948)

- Fix: `kraft repo library` prints its review on separate lines instead of one line with literal `\n`. (#960)

- Fix: a start held by the storage limit says so, with usage and how to free space, instead of "N of M slots are busy"; `kraft view show` names an in-place item, the item holding its checkout, and a `checkout` stop. (#962)

- Fix: in `kraft console`, an item paused from the Board offers `p` to resume it, instead of no action until it is reopened. (#963)

- Fix: `kraft item create --autostart` for an in-place item that waits for the checkout says which item is using it, instead of "N of M slots are busy". (#965)

- Fix: the worktree storage limit counts a worktree a start just created at once, so a burst of starts released together can no longer pass the limit several times over. (#966)

- Fix: `kraft view docs` lists the spec or plan a pending gate is about, not only after the next node runs. (#967)

- Fix: a gate is named by what it decides everywhere: the default chain's last two gates read "approve local review" and "approve final review" on the web UI, phone and console, as in VS Code, instead of naming the brief. (#968)

## 2.0.0

### Highlights

- **Kraft 2.0: a place to work, not just an engine.** Kraft 1.0 shipped the engine: chains that take your coding agent from spec to merge request and stop only where a decision is yours. 2.0 is built around those decisions. Since 1.4, more than 180 pull requests have changed over 1,500 files, and most of that is what you see and touch. (#400)

  - **A new interface, built around what needs you.** Open Kraft at the same address and you get the redesigned interface; the old one is gone. The board keeps 1.4's four groups and its one button per row, you can act on several items at once, and an item's page draws its chain. ⌘K (Ctrl+K) search and the phone layout are redesigned to match.
  - **Review the way you would on a code host.** Each item has a **Review** page with the diff, the comment threads and the gate decision. Comment on a line or a range, suggest a change in place, and send a whole round of comments at once with **Finish review**.
  - **Shape the work from its page.** Read the spec and plan an item was filed with, set the item's and its nodes' model, effort and limits beside the values its chain would use, change a running item's chain, and raise the cap or budget that stopped it. Chains, the library, harnesses, repos and policy are edited as a draft that you review, then publish.
  - **Connect a repo in one step.** `kraft repo connect` proposes the setup and test commands from the repo's own task runner, its toolchain's files and its CI, explains each choice, and rehearses them with `--verify`.
  - **Safer to share.** No other site can frame the board, an image from another site in a document or review thread loads only when you click it, and off loopback Kraft answers a browser only at a name you listed.

  **Why 2.0 so soon after 1.0?** Because Kraft keeps its stability promise. Making the interface and the API consistent changed some `--json` fields and exit codes, and the database moves to a schema 1.4 can't open. A minor version would have hidden that, so this is a major one.

  **Upgrading from 1.4?** **Breaking changes** below lists what to check, and [Upgrading from 1.4](https://itsomidkarami.github.io/kraft/guides/run/upgrade-from-1-4#update-from-14) lists every change and how to move without ending a running agent.

  **On a 1.5.0 release candidate?** Those candidates were 2.0's pre-releases; no 1.5.0 was released. On 1.5.0rc14, `kraft admin update` follows the rc channel and keeps `[vector]` and your Python. On rc13 it follows it too but drops both: use the `uv tool install` command in [Upgrading from 1.4](https://itsomidkarami.github.io/kraft/guides/run/upgrade-from-1-4#update-from-14), as on any earlier candidate. If a candidate already converted your `theme.yaml`, the original is `theme.yaml.pre-1.5` or `theme.yaml.pre-ux2`, not `theme.yaml.pre-2.0`. The VS Code extension on the Marketplace stays at 1.4 until 2.0.0 and is read-only against a 2.0 release candidate: install the `kraft-<version>.vsix` attached to the candidate's release with `code --install-extension`. See [Upgrading from a 1.5.0 release candidate](https://itsomidkarami.github.io/kraft/guides/run/upgrade-from-0-x-or-a-release-candidate#upgrading-from-a-150-release-candidate).

  **Looking ahead.** The sandbox backend that has run tasks under Docker and Podman since 1.2, and the Docker Sandbox Kits added in 1.4, are what richer sandboxes and remote workers are meant to build on during 2.x.

### Breaking changes

- Updating from 1.4 changes some things a script or a habit may rely on. These are the ones to check first; [Upgrading from 1.4](https://itsomidkarami.github.io/kraft/get-started/install#upgrading-from-14) lists every change and how to move. (#489)
  - **The database upgrade is one-way.** The first start of 2.0 upgrades `orchestrator.db` to a schema 1.4 can't open; 1.4's `run/logs/server.log` then says "database schema v52 is newer than code v44". Back it up first. 2.0 also keeps a copy as `orchestrator.db.pre-v52-<time>`.
  - **Update with your install's own tool, not with 1.4's `kraft admin update`.** On a uv or `install.sh` install it installs 2.0 without `[vector]` and on uv's default Python, and on a pipx install it adds a second Kraft with uv. A 1.4 server left running then serves 2.0's interface and misreads its board until you run `kraft admin restart`. On Homebrew, `brew upgrade kraft` then `kraft admin restart` does it, and 1.4's update runs the same command.
  - **`--json` and API shapes changed.** `agent_overrides` is an object, not JSON text (and so are `node_overrides` and `policy_override` in action answers); `budget_cap.cap_usd` is the cap that stops the item first; `kraft view events -f --json` prints one object per line. `kraft item approve`, `reject`, `pause`, `resume`, `retry`, `raise-budget`, `skip`, `complete`, `cancel`, `escalate`, `set-chain`, `resolve` and `reopen`, and `kraft item review approve` or `request-changes` at a pending gate, print one line now; add `--json` for the fields.
  - **Exit codes and refusals changed.** `kraft admin restart` with no server running exits 1. `kraft repo disconnect` is refused (409) while the repo has open items. A work item title must be one line of plain text, not blank (422; the right-to-left and left-to-right marks in pasted Persian, Arabic and Hebrew text are allowed). A model override that isn't a model id, a review comment on a path outside the repository, an escalation of an item a spend cap stopped, and a cap raised to what the item has spent are refused where 1.4 stored or started them.
  - **Host checks are stricter.** A tunnel or reverse proxy in front of a loopback-bound Kraft now gets 403, and a board opened from another device needs its name in `allowed_hosts` (wildcards aren't supported).
  - **Some behaviour changed.** Cancel keeps the item's branch and worktree (`kraft item abandon ID --yes` deletes them). A merge request closed without merging stops its item. `test_command: ""` means no tests. A repo entry's `submodules:` list is no longer read. Connecting a connected repo again saves what it left undecided. A schedule's day of week `7` fires on Sundays.
  - **The VS Code extension 2.0 needs Kraft 2.0.** VS Code updates it on its own; against a 1.4 server it shows the board and disables every action. Update Kraft too.

- **The config directory is `$KRAFT_HOME/config/`.** The first start renames 1.4's `templates/` to it, every file as it was, and leaves `templates` as a link so a 1.4 process still running finds its files. A `templates` that is itself a link to another directory (a dotfiles repo, say) is not moved or read: set `KRAFT_CONFIG_DIR` to its target, which the start and `kraft admin doctor` name. `KRAFT_CONFIG_DIR` names the directory and `KRAFT_TEMPLATES_DIR` is still read when it is unset, but if it names the old `templates/` and you also made a `config/`, 2.0 refuses to start until you merge `templates/` into `config/` and remove it. (#501)
- **Keys moved between files.** `policy.yaml`'s `triggers:` are now `schedules:` in `intake.yaml`, and an `intake.yaml` `max_concurrent` moves to `policy.yaml` unless it already sets one. The first start moves both and leaves the two files readable by you alone (`0600`). (#501)
- **A chain is a chain, not a template.** A repo entry's `default_chain_template` is `default_chain`, `kraft item set-chain` takes `--chain`, and `create_work_item` takes `chain`. The MCP tool `set_chain_template` is now `set_chain`: an agent prompt or skill that names the old tool needs the new one. Every other old name is still read, and `kraft admin doctor`'s `moved keys` row names any a home still has. `kraft repo list --json`, `kraft repo connect --json`, the MCP tool `ensure_repo` and `GET /api/repos` answer `default_chain`. (#501)
- **Your theme is converted once.** The first start rewrites `theme.yaml`: `palette` becomes `surface`, `accent` and `colour_amount`, which draw the same colours. The original is kept as `theme.yaml.pre-2.0`. (#501)

- A sandbox with no `network:` policy is now refused for every harness; add a `network:` policy, or set `unrestricted_network: true` to run it with open egress and gates not enforced (Claude, and Codex or Cursor with a tool policy, are still refused). (#639)

### New

- Kraft's plugin now installs on Cursor (`agent plugin marketplace add https://github.com/itsOmidKarami/kraft`, then `/plugins`) and on Antigravity (`agy plugin import` from a clone), with its skills and the `kraft` MCP server. Amp can add the skills with `amp skill add`. The install page and the agent-integration guide gain an Antigravity tab, and say that Gemini CLI works only with an API key or Gemini Code Assist since 2026-06-18. (#342)

- New `antigravity` harness runs agent tasks on Google's Antigravity CLI (`agy`), the replacement for Gemini CLI on individual Google accounts. It reads tokens, the conversation id for resume, and quota stops from its stream-json log. `prices.json` now includes Google's Gemini models, so a session launched with a base model id and `effort` gets a dollar estimate. (#344)

- Chains take three new optional keys: `description` on a chain, shown in the chain list; `icon` on nodes, steps and tasks, drawn on the board; and `artifact_required` on a gate, which refuses approval while the gate's document is missing. (#347)

- Every stopped item now says why. `kraft view show`, the API and the MCP tools report its stop: the kind (a question, a cap, a budget, a failure, a merge conflict, a closed merge request and so on), the facts behind it, and when it resumes, plus the status the board shows for it, which now includes Failed and Waiting. An item stopped on a merge request closed without merging can be picked up again: `POST /api/work-items/{id}/reopen-mr` reopens the merge request and retries the node. New API routes duplicate an item; pause, cancel, archive or restore several at once; preview what a cancel keeps and close the merge request with it; report today's spend; and dry-run filing an item. (#348)

- `kraft view diff` and `kraft view compare` take `-w` (`--ignore-whitespace`), and so does the `compare_changes` MCP tool. The review API also remembers which files you marked viewed, and says which node a rejection restarts from (`GET /api/work-items/{id}/fix-target`). (#349)

- `kraft admin reload` (and `POST /api/templates/reload`) now also rereads `intake.yaml`. (#362)

- `GET /api/health` reports `uptime_s`, the seconds since the server started. (#406)

- `kraft repo connect` proposes setup and test commands for any repo: from its own task runner (just, make, Taskfile, mise, scripts), its toolchain's lockfile (40 detectors across 17 language ecosystems and build systems), or its CI. It explains each choice, takes `--test-command`/`--setup-command`/`--no-tests` (`--no-tests` saves the repo enabled; the `ensure_repo` MCP tool takes `test_command` and `setup_command` only, and `test_command: ""` saves the repo disabled for a person to enable), rehearses the result with `--verify`, and learns your conventions from `detectors.yaml`. A self-hosted GitLab or GitHub remote is recognised by its host name. `test_command: ""` now means the repo has no tests, so its test step passes where it used to stop; see **Breaking changes** for an entry that already has it. (#445)

- The review page's line comments work like GitLab's: the composer reads "Comment on lines −2 to +2"; dragging the handles on the shaded range, or Shift-clicking, changes its lines; a hint says how to pick several; and a range can run from a removed line to its replacement. (#474)

- `kraft item comment` takes `--start-side` for a range across sides, and MCP `add_review_comment` takes `start_side` and `quote`. A comment sent without a quote is quoted from the diff, so the agent gets the lines, as for one made on the review page. A suggestion on an old-side range is refused, and so is a file path outside the repository. (#488)
- Review threads carry their side wherever they are named: `calc.py:+8`, `calc.py:-3 to -4`, `calc.py:-2 to +2`, in `kraft view threads` and in the agent's note. (#488)
- `kraft view docs ID --attachment spec|plan` (MCP: `get_attachment`) prints the spec or plan an item was filed with, through the pager unless `--no-pager` is given, as `view doc` does. (#488)
- `kraft view show` on a budget stop the item can raise names `kraft item raise-budget ID --usd N`. (#488)

- **Open in editor** offers only the editors found on the server, and a new **Default editor** setting (`editor` in `theme.yaml`) picks one for every browser. 1.4 remembered the last editor in each browser. (#502)
- In ⌘K, an item waiting at a gate opens its review instead of approving the gate in place, as 1.4's palette did. (#502)
- A document opened from search highlights the matches; ↑ and ↓ step through them. (#502)

- Schedules take ranges and steps: each cron field is `*`, a number, a range (`1-5`), a step (`*/15`, `10-40/10`, `5/20`) or a list of those, and each value is checked against its field. A schedule Kraft can't run is named on its field in **Settings › Auto-intake**, `kraft admin reload` refuses the file (exit 1), and `/api/health` reads degraded with `invalid_intake`; the other schedules keep firing. 1.4 accepted only `*` and lists of numbers. (#517)
- A title with a lone surrogate is refused (422) like other control characters, and `kraft view show` no longer prints a stored title's escape sequences raw. (#517)

- A work item's spend line shows its running time against its time cap ("$2.41 of $5.00 · 1h 12m of 8h"), and **Settings › Auto-intake** says when the next check is. (#518)
- API: `GET /api/repos` adds `suggested`, the git checkout the server was started in when it isn't connected yet; `GET /api/work-items/{id}` adds `running_time` (`{running_s, cap_minutes}`). (#518)

- A gate's document opens in your editor from its viewer, as other documents do; 1.4 offered no **Open in editor** or **Copy path** for a gate's artifact. (#523)

- Item pages now say whether each fix-loop round committed a change. (#524)

- Item page: the gate pane and failed card show the verification's test result, and a failed infrastructure stop names its cause (a bad forge token points at Repos, a stranded item says Retry). The API gains `test_result` and `facts.cause`. (#525)

- The task pane shows how far the implementing task is through its plan's sub-tasks, with each one's commit, and picks an attempt from a menu in its subtitle. (#533)

- Node view: a fix loop's repair and judge now sit on its arc with a round selector, and `test_changed_scopes` opens into its repositories and scopes. (#536)

- New: a task's **Output** leads with the document it wrote, such as the work brief, and `GET /api/work-items/{id}/artifacts/{kind}` (with `POST …/open`) reads it, whether or not a gate is pending on it. (#540)

### Fixes

- Approving a chain-revision gate from a review now works: the review submit takes the revision's digest. (#355)

- A resumed Cursor or Amp session now records the tokens it spent; before, they were reduced by the earlier session's spend, often to zero. The `mcp server` row in `kraft admin doctor` now says it checks Kraft's registration with Claude Code only, and names the agents it does not check. (#359)

- A gate's `auto_review` can extend a library task (`extends:`). Before, the chain failed to load with `auto_review.kind: Field required`. (#379)

- If an item's worktree was removed from disk, `kraft view diff`, `kraft view compare` and `kraft repo open` now say "worktree was removed from disk" instead of "no worktree yet". Retry recreates it. (#385)

- Kraft now requires httpx below 1.0. httpx 1.0, so far a pre-release, drops the client the `kraft` command uses, and an install that picked it up failed on every command. (#409)

- The `kraft` MCP server now reports its version to the agent that connects; it was empty. (#416)

- Kraft now checks the hostname of every request on a loopback bind, and of every browser request on a non-loopback bind, so a web page can no longer reach the board under an unlisted name. (#419)

- `kraft admin doctor` now fails when a chain would launch a Claude worker that nothing registers Kraft's MCP server for, even with a repo connected. It also fails when the `kraft` command isn't on your `PATH`. Before, it could pass while every Claude worker would be refused. (#421)
- The API docs at `/docs` and `/openapi.json` now name Kraft and its version instead of "FastAPI 0.1.0". (#421)
- When `kraft admin start` refuses a network bind because no password is set, it now says how to set one. (#421)

- The Cursor permission hook's note in `.git/info/exclude` no longer carries an internal tracker id; an existing note is rewritten in place. (#433)
- `kraft admin update` and the server's refusals call the old template format "Kraft 0.x template configuration" instead of "pre-V1". (#433)
- `kraft repo connect` says when it found no setup command, and how to declare one. (#433)
- `install.sh` reports the installed version even when uv's bin directory isn't on PATH yet, and says to run `uv tool update-shell`. (#433)
- `kraft admin doctor`'s `agent:` row names the chains a missing agent CLI stops, instead of always saying no chain can run. (#433)
- `kraft admin templates library NAME` answers an ambiguous bare name with a 409 listing each full id, instead of a 404. (#433)
- Clearer `--help` for `kraft item raise-budget`, `kraft item create`'s title and `kraft admin permission-hook`. (#433)

- VS Code extension: updates its bundled `ws`. (#436)

- `kraft repo connect` proposes `uv sync` and `uv run pytest` only for a repo with a `uv.lock`. A repo with a `pyproject.toml` and no lockfile connects disabled until you set its test command; `kraft repo connect` says how. A `uv.lock` or `Cargo.lock` that the setup command writes in a repo that commits none is no longer committed by every work item, and the item's events say it was left out. A lockfile the agent writes, or its edit to the one the setup wrote, is still committed. (#442)

- A board opened over the network at a name in `allowed_hosts` now gets live updates. Its event connection was refused, so it showed "reconnecting…" and never updated on its own. (#447)

- A failed `kraft admin start --detach` (and `restart`, `update --restart`) names the error that stopped the server, such as `database schema vN is newer than code vM`, instead of only the end of a traceback that could cut it off. (#449)
- `kraft admin restart` and `kraft admin update --restart` list the active items whose agents a restart would end and ask before going on (`-y` skips the question); `kraft admin stop` lists them. Their help and the upgrade docs say to pause running items first. (#449)

- MCP tools now tell the agent why a call was refused (a 404, a 409, or the worker self-action guard), instead of only "Error executing tool". (#450)
- The board no longer shows a skipped gate, or the gate of an item that ended, as pending, on load or live. (#450)
- CLI errors start with a single `kraft: ` instead of `kraft: kraft 404:`. (#450)
- Piping a `kraft` command into `head` no longer ends in a BrokenPipeError traceback. (#450)

- Archiving an item, by hand or automatically, no longer deletes a branch with commits that were never pushed. It keeps the branch and says how many commits it kept. (#451)
- `kraft view list --include-abandoned`, `--status abandoned` and the MCP `list_work_items(status="abandoned")` now list abandoned and cancelled items. (#451)
- Archiving keeps commits made on a detached HEAD in the item's worktree, on a new `kraft/rescued/<id>` branch. (#451)

- A sandboxed task no longer fails with "Permission denied" when rootless Podman or Docker answers Kraft's first `info` slowly: Kraft asks the runtime again instead of assuming it is rootful, and refuses the launch if there is still no answer, rather than run it as container root. A runtime whose daemon is down is named as such, not reported as slow to answer. (#452)

- A monorepo's nested test scopes now name their own directory: `kraft repo connect` writes them as `sh -c 'cd frontend && npm test'`, `sh -c 'cd backend && uv run pytest'` and the like. Before, a nested scope's bare command ran from the repository root and could not find its project. Connecting again doesn't rewrite scopes a repo already has: if 1.4 saved them, give each its directory in **Settings › Repos**, or in its `repos.yaml` entry. (#453)

- The board and API can no longer be framed by another site. Every response sends `Content-Security-Policy: frame-ancestors 'self'` and `X-Frame-Options: SAMEORIGIN`, which closes a clickjacking hole on the no-login loopback board. (#455)
- An image from another site in a document, review thread or gate page now shows as a link (`image: host/path`) and loads only when clicked, so a worker can no longer get data out through your browser. Same-origin and inline `data:` images still show. (#455)
- An `allowed_hosts` entry saved with a port, capitals, a scheme or a trailing dot now matches. Kraft stores the bare lowercase name, maps a Unicode name the way your browser does, and refuses a new wildcard or anything else that is not one host, with a message naming the entry. An entry like that already in `access.yaml` no longer blocks saving the list, and `kraft admin doctor` names it. (#455)
- `/docs` and `/redoc` load Swagger UI and ReDoc pinned to exact releases with Subresource Integrity hashes, instead of the newest 5.x and 2.x from the CDN, and no longer fetch their icon from FastAPI's site. (#455)
- `kraft admin start --host ::1` no longer crashes with an invalid-URL error. IPv6 addresses are bracketed wherever Kraft builds a URL from its bind, including the restart address on the Access screen. (#455)

- The wheel and the VS Code extension now ship `THIRD_PARTY_LICENSES.txt`, with the license of every open-source package they bundle (react, lucide-react, the Inter font, ws and the rest). (#461)
- `install.sh` now stops with a clear message when it can't download or run the uv installer, instead of failing later with `uv: not found`. (#461)

- Archiving or abandoning an item whose repository was moved or deleted no longer fails with a 500: its worktree is removed and the answer names the missing path (`repo_missing`), and one such item no longer stops the hourly auto-archive. (#462)
- `kraft item raise-budget` (and MCP `raise_budget`) now raises a stop on the item-wide `budget_usd` of the item's policy too, keeping the policy's other fields, and changes nothing when every slot is busy; the hints that still point at `set-policy` warn that it replaces the whole override. (#462)
- A browser opening a network-bound board at a name not in `allowed_hosts` now gets a page naming that name and how to allow it, and `kraft admin doctor` warns about a network bind with no `allowed_hosts`. (#462)

- Security: the Cursor permission hook no longer imports Python modules from the worktree or from a `PYTHONPATH` in the worker's environment, so a planted file can no longer answer it in Kraft's place. The server adds this to the hook entry in existing worktrees when it starts. `kraft admin start --detach` and `restart` now work from a directory holding a file such as `mcp.py`. (#463)
- Security: search no longer indexes a file reached through a symlink in a repository's `.engineering/` folder, and indexes a worker's session summary only from its own worktree and only as Markdown. So neither a repository nor a worker can point search at a file such as a token outside the repo or your checkout's `.env`. (#463)
- `kraft` and the MCP tools now encode a work item, thread or document id in the request path, so a malformed id gets a not-found error instead of reaching another route. (#463)
- `/docs` and `/redoc` no longer load ReDoc's logo from a third-party site. (#463)

- `kraft view diff` now titles the committed changes "the change under review" and the working tree "uncommitted", so an empty working tree no longer looks like an empty review. (#464)
- `kraft admin update` on a release-candidate, beta or alpha install follows its own channel instead of reporting the newest stable release. (#464)
- The missing-setup-command stop, the doctor `setup` row and `kraft repo connect` now also point to the **No setup needed** checkbox under Settings › Repos. (#464)

- A repository whose `.gitmodules` is crafted to be slow to parse no longer freezes the Kraft server when you connect it or an agent calls `ensure_repo`. (#473)
- The permission gate denies a Cursor worker's direct Write or Delete of `.cursor/hooks.json` (in any case, or through a symlink), and a Shell call whose text names `.cursor` or `hooks.json`, where Kraft's permission hook sits. A script it runs can still reach the file; each launch with policy writes the entry back. (#473)
- A new home's config files are readable by you alone (`0600`). (#473)
- `install.sh` runs nothing if its download is cut short. (#473)

- A `.venv` the repo does not ignore stays out of a work item's commits, even with `status.showUntrackedFiles=all`, and `kraft repo connect --verify` warns about it. (#482)
- Filing a work item on a repo with no setup or test command warns that the item will stop, and `kraft item create --autostart` says why it filed the item paused. (#482)

- A 422 for a request body the API can't read now names each field and what is wrong with it, in `kraft` commands and MCP results, instead of a Python list. (#483)
- The permission hook's error line reads `kraft permission-hook: unavailable: 404: unknown session`, without a second `kraft` lead. (#483)
- When a gate's review agent leaves the decision to a person, its `gate_auto_review_skipped` event now gives the reason in a `note` field, shown in `kraft view events`. (#483)

- `kraft admin update` keeps the `vector` extra and the Python you chose, on the minor version Kraft runs on, so `uv python upgrade` carries it along. It installs from PyPI and pins the release it chose, so `uv tool upgrade` leaves it as it is. On a pipx, pip or source install it prints the command that updates that install, instead of adding a second copy. (#484)
- `kraft admin health` shows the version the server runs. From 2.0 on, after an update without `--restart`, health, doctor and the web UI say a restart is pending and the server is still running the old version, and the old server no longer serves the new interface. (Updating from 1.4 runs 1.4's code: see **Breaking changes**.) (#484)
- `kraft admin stop` and `restart` no longer signal an unrelated process left in a stale `kraft.pid`, even one whose command line mentions "kraft", and a stale pidfile no longer keeps Kraft from starting. (#484)
- Search falls back to text search, and says why, when the vector model cannot be loaded, instead of failing. (#484)
- A config directory you create before the first start no longer stops Kraft from seeding its defaults. (#484)
- `kraft-sdlc` requires `pyyaml>=6.0.1`, which installs on Python 3.12, and its release wheel is reproducible from the tag. (#484)

- Kraft rebases a work item onto its base branch before opening its merge request, and on resume and retry, even when the worktree holds untracked files such as Kraft's own session notes. An untracked file the base would overwrite stops the item and names the file. (#486)
- `kraft admin stop` ends a setup command that is still running. (#486)
- `kraft admin doctor` stops reporting orphaned agent sessions once their items are retried or end. (#486)
- A budget stop names the cap as it was set, and `kraft view show` prints dollars the same way. (#486)

- A rebase cut short by its time cap or a server restart no longer lets the item carry on without its commits. Retry and resume stop for a person and say how to get the branch back, and a hung smudge filter or hook is killed along with the rebase it held up. (#500)
- An agent task that finishes while the server is restarting has its uncommitted work committed, the same as one that finishes under the server that started it. (#500)
- The review diff no longer fails for a whole work item when a file in it is not UTF-8. (#500)
- "the 'vector' extra is not installed" names the command for your install: the version you run, on the Python it runs on, with uv, pipx or pip as you installed it. Homebrew installs are told the formula does not ship the extra, instead of being given a second install. (#500)
- Retrying or resuming an item stopped at a node with `on_base_changed` leaves the rebase to that node, so a moved base restarts its span instead of skipping it. (#500)
- The note an agent gets after a base-change restart names the base branch, not the item's own branch. (#500)

- `kraft item resume` on an item that stopped now says how to go on: `kraft item retry ID` (which takes `--steer` too), or `approve` or `reject` when it waits at a gate. 1.4 said only "not paused". (#503)
- `kraft item resolve` and `kraft item reopen` print one line naming the thread and where it sits, such as `resolved thread a893… on calc.py:+9 to +11`, not the whole thread. `--json` is unchanged. (#503)
- `kraft view list` shows the first line of a title stored with a line break, instead of wrapping the row under its ID column, and leaves out control characters and bidi embeddings, overrides and isolates. (#503)
- A schedule's title (`intake.yaml`; a `policy.yaml` trigger before 2.0) is cleaned up rather than filed as written: with a line break, its first line is the title and the rest goes to the top of the description; a tab becomes a space and other control characters, and bidi embeddings, overrides and isolates, are dropped; a blank title takes the description's first line, and a schedule with neither is skipped with a warning. 1.4 kept a block scalar's trailing line break (`title: >`) in the title. (#503)
- Before an item starts, `kraft view docs ID` (and `--json`) lists the spec and plan it was filed with as `attachment:ID:spec` and `attachment:ID:plan`, and `kraft view doc` prints them. They are read from the copy Kraft stored at filing, which is what the item's worktree gets, not from the file in your checkout as in 1.4. Opening one in an editor (`--open`) waits until the item has started. (#503)
- An HTTP `422` from a request body Kraft refuses no longer starts the message with pydantic's `Value error, `. (#503)
- `kraft item pause` now pauses an item waiting out a rate limit, which 1.4 refused with a 409, and `kraft item retry` on a paused item says to resume it instead of "work item is not stopped". (#503)

- Pausing or cancelling an item while Kraft rebases its branch (`mr_rebase`), or stopping the server then, now stops the rebase: Kraft ends git, puts the branch back where it was, and only then returns the files it set aside. Before, the rebase carried on alone and could rewrite a cancelled item's branch, and the next start found it half done. (#514)

- A failing test on a changed-test-scope verify (such as `quick-task`'s) now stops with the failing command, its scope and exit code in the reason (``task failed in node verify: test_changed_scopes [builtin] — tests failed: `npm test` (scope `**`, exit 1)``), and the same detail in the stop's `facts` with the session holding its output. The same reason text also goes into the `work_item_needs_human` event and the auto-escalation's prompt, so any secret written inline in a `test_command` now appears there too. (#515)
- `kraft view logs ID` on a stopped item now shows the session that stopped it, not the auto-escalation that started right after; stderr names the newer session and how to read it. `-f` still follows the newest session. (#515)

- Fix: the Kraft and Kraft Lite plugin skills and the worker methods say what they do as well as when to use them, and several stated facts that no longer matched Kraft (the status of an item waiting at a gate, where a rejected gate re-enters, which node runs the test suite, what `kraft admin restart` does with no server). (#542)

- Fix: a sandboxed worker with a `network:` policy can read its own work item's events (`kraft view events`), so a work brief or review brief written in a sandbox has the test, review and fix-loop history. (#545)

- Fix: six cases the shipped skills left unsettled, among them what a gate reviewer reports when the final review has no document, and where a failed code review says why. (#556)

- Fix: a sandboxed worker now sees only its own work item's files in Kraft's results folder, instead of every work item's diffs, findings and instructions. (#559)

- Fix: the Analytics screen's captions now match what is computed (By node minutes are a mean per session, Lead time runs to completion, the cost notes say Kraft's estimates are included, fix rounds and the By repo column are named for what they count), and "open MR → checks done" no longer reads 0s on the shipped default chain. (#633)

- Fix: the Analytics screen counts repairs (rounds 1 and up) in the Overview and By repo, with one definition on desktop and phone; the cost-per-completed caption reads plainly; the cost note appears once, under By node. (#640)

## 1.4.0

### New

- The dollar caps (`budget.work_item_usd`, `budget.daily_usd`, `--budget`) now count Codex sessions at an estimate from the model they were launched with, now that Kraft's price table includes OpenAI models. They also estimate Amp sessions on a priced model. Spend Kraft still cannot price, such as Cursor or a model missing from the table, is counted as $0 as before, but the item's timeline and `kraft admin doctor` now warn about it. Use `token_budget` to bound that spend. (#314)

- Sandbox credentials take `phase` (only the setup command or only agent sessions get them) and `source` (read the value from a named daemon variable, which never reaches the container). (#325)

- Sandbox `kind: kit`: run a Docker Sandbox Kit you built, pinned by digest, with exactly the egress, credentials and limits it declares; `sandbox.yaml` binds each Kit credential to a daemon variable. (#332)

- `kraft item set-policy ID --policy budget_usd=none` clears an item's dollar cap, which is the way past a stop on spend a harness never reported. It is refused under a `maxima.work_item.budget_usd`.
- A session that sends more than a model's long-context size, for example OpenAI's 272k tokens, is now estimated at that higher rate. This applies when its log shows each request (Claude, Amp). Codex is still estimated at the base rate. (#336)

### Fixes

- `kraft view list --status` rejects an unknown status instead of showing an empty board.
- `kraft item create --skip-nodes` refuses a node marked `skippable: false`.
- `kraft admin templates lint` reports an agent task its harness can't launch (for example `profile: fast` on Codex), instead of leaving it to fail at launch.
- `kraft admin doctor`: no capabilities upgrade guide on a fresh home, adopted capabilities are no longer listed, and a repo without Kraft's MCP registration is a warning naming the harness that would be refused.
- `kraft admin harnesses` shows which chains select each harness; `kraft admin start --host` says how other commands reach the instance. (#323)

- The VS Code extension's Marketplace page now explains what Kraft is, how to get started, and what each feature does, with screenshots and links to the docs. (#328)

- Raise-budget's refusal for a stopped item's policy cap now points at `set-policy` instead of a `policy.yaml` edit that can't reach an already-filed item; the board's Done group no longer claims a fixed 30-day auto-archive window; a few other refusal messages no longer leak an internal ruling citation. (#330)

- VS Code: **Review Changes** in a gate document's title bar now opens the diff; before, it did nothing.
- VS Code: each review finding is listed once in the Problems panel instead of twice.
- VS Code: the activity-bar icon shows a K instead of a solid grey square. (#331)

- The review diff (web UI, VS Code, `kraft view diff`) no longer lists Kraft's own untracked session notes as changed files.
- VS Code: review findings are marked on the diff's lines, with the message beside the line, so minor findings show on added lines too. (#340)

## 1.3.1

### Fixes

- Repo lockfile update (urllib3 2.8.0). No change to the installed package. (#318)

## 1.3.0

### New

- Kraft now runs on Python 3.12 and 3.13 as well as 3.14. (#316)

### Fixes

- The seeded `policy.yaml` and `quick-task.yaml` comments now describe each setting in user terms, with no internal notes. Existing installs keep their own copies.
- Troubleshooting now covers the `budget_usd cannot be checked` stop, and a `budget_usd` cap set on one node, step or task. (#313)

## 1.2.2

### Fixes

- The VS Code extension no longer goes read-only when it connects to a Kraft daemon running from a source checkout (a `.devN` or `+local` version). (#308)

- `/api/health`, the sidebar and the empty board now show the address the server actually listens on. Before, a server started with `--port` or `KRAFT_PORT` still showed `access.yaml`'s port.
- `kraft admin start --port N` now says when other `kraft` commands will still dial a different port, and how to reach this instance (`KRAFT_PORT=N`, or `port: N` in `access.yaml`).
- `kraft admin doctor` on a home where Kraft has never run now says so first. Its `harnesses.yaml` row says to start `kraft` once instead of showing a raw file-not-found error. (#310)

## 1.2.1

### Fixes

- Fix: a release publishes to PyPI, the VS Code Marketplace and Homebrew again. v1.2.0 reached only the GitHub release, because PyPI rejected the extension package the release put next to the wheel. (#305)

## 1.2.0

### New

- Four new kraft plugin skills (triage, review, steer, doctor); skill descriptions and guidance corrected: stale CLI verbs, gate/start safety checks. (#221)

- Add: `POST /api/templates/check` validates an unsaved config file as its save would, and template lint issues (API and `kraft admin templates lint`) report line and column. (#232)

- Add: a VS Code extension for Kraft: a sidebar board, gates, diff review with findings and line comments, and config-file diagnostics. (#233)

- New: cut alpha, beta and rc pre-releases from the release workflow, and install them with `kraft admin update --channel`. (#234)

- Add `kraft item reply` and a review-flow API — line-anchored comment threads on a pending gate, review submission with a must-fix gate on approval, a compare endpoint for any two attempts, and an agent that answers threads after a plain "comment" review. (#236)

- Comment and request-changes threads now work at any point in a run, not just at a pending gate; new `kraft view threads`/`compare`, `kraft item comment`/`resolve`/`reopen`, and `kraft item review` verbs (and matching MCP tools) for reviewing a change headlessly. (#240)

- **Behaviour change: the docker sandbox now keeps workers off your other branches and never runs a tool policy unenforced.** A sandboxed worker's ref changes stay in a store of its own, and only its item branch reaches your repository. A sandboxed Cursor or Codex task with `allowed_tools`, `deny_tools` or a grant beyond `git-commit` now stops at launch, because their permission hook cannot run in a container; use Amp or OpenCode for a sandboxed policy, or remove the policy. Sandboxed workers now get their own `HOME`, credentials named in `env_passthrough`, and your git identity, so every shipped harness that can authenticate by env runs in a sandbox. `kraft admin doctor` checks the docker daemon and image. (#245)

- **Sandboxed tasks run on Podman and on rootless Docker and Podman, and on SELinux hosts when you say how.** A new optional `sandbox.yaml` picks the container CLI (`cli: podman`) and what to do where SELinux enforces (`selinux: relabel` or `disable`). Without an answer there, a sandboxed task now stops with a message naming both, instead of failing on denied mounts. On rootless runtimes, what a worker writes is now yours rather than owned by a subordinate uid. A `docker` that is Podman underneath is recognised. `kraft admin doctor` names the runtime it found. (#247)

- **Sandboxed tasks work behind a corporate proxy and CA.** The daemon's proxy settings are forwarded into the container; a proxy on the host's loopback cannot work from a container, and `kraft admin doctor` now says so. An extra root CA, from the new `sandbox.yaml` `ca_bundle` or the daemon's `SSL_CERT_FILE`, is combined with the image's own roots and trusted by every common CLI in the container. Host workers now also keep `REQUESTS_CA_BUNDLE`, `NODE_EXTRA_CA_CERTS`, `GIT_SSL_CAINFO`, `CURL_CA_BUNDLE`, `SSL_CERT_DIR` and `ALL_PROXY`. (#248)

- **Sandboxed tasks can have resource limits.** `sandbox.resources: {cpu, memory, pids}` becomes `--cpus`, `--memory` (swap included where the runtime can limit it) and `--pids-limit`, and every sandboxed run gets a default of 4096 processes. A limit the runtime cannot enforce stops the task with a message naming the fix instead of being silently dropped. A task killed by its memory limit is recorded (`sandbox_oom_killed`) and stops for a person naming the limit, rather than counting as the agent failing. `kraft admin doctor` shows which limits the runtime enforces. (#249)

- Feature: sandboxed workers get deny-by-default egress (`sandbox.network`, including Docker Desktop and podman machine), callbacks to Kraft from inside the container, and proxy-injected credentials (`sandbox.credentials`) so API keys never enter the container. (#256)

- Add `kraft item raise-budget` and the MCP `raise_budget` tool, which raise a stopped item's own dollar cap and retry it, like the board's Raise budget button.
- Add `ci_checks: false` to `repos.yaml`: on a repo with no CI, the CI waits before and after the merge pass at once instead of waiting on checks that never come. (#279)

- Security: failed logins are throttled per address (429 after 5 in 15 minutes), the session cookie is `Secure` over HTTPS, and a new `run/trigger-token` authenticates `POST /api/triggers` only, for CI and webhooks. (#284)

- Change: workspace members are checked out as worktrees of their connected repositories, and a workspace whose root or members set a sandbox now runs sandboxed (it was refused before). (#289)

- **Changed default:** `POST /api/work-items` now files the item paused unless the body sets `autostart: true`. Before, a raw API caller started the item, and spent tokens, by default. The board, `kraft item create` and the MCP tool are unaffected.
- **Changed default:** a repo's `default_chain_template` in `repos.yaml` now applies to every way of filing work: `kraft item create`, the MCP `create_work_item` tool, the board's New work item dialog, `POST /api/work-items` and `POST /api/triggers`. Before, it applied only to auto-intake. Naming a chain still wins.
- Fixed: `kraft repo connect .`, and any other relative path given to `repo connect`/`disconnect`, `item create --repo`, `admin reindex --repo` or `view list`/`watch --repo`, is read from where you stand instead of from the Kraft server's directory. `POST /api/repos` refuses a relative path with a 422. (#290)

### Fixes

- Fix: a database connection could be left open when the writer failed or the search index was corrupt. (#220)

- Fix: the plugin READMEs and skills are corrected and link to the current docs. (#222)

- `findings_measured` events now include a `dropped` count when a reviewer's malformed findings were discarded. Internal skills trimmed of contracts Kraft already injects. (#223)

- Fix: after a gate rejection sends work back to implementation, the item page no longer shows the plan's task list and progress bar for a run that isn't following the plan. (#237)

- Fix: review submission, attempt comparison and the reply agent handle refusals, renamed files and agent failures correctly. (#238)

- Fix: a running agent session's spend now shows as a live estimate (`~$X (est.)`) instead of a stale `$0.666+`, priced correctly against Claude Code's own 1-hour cache-write rate, and a dollar budget cap can stop a long session before it exits -- or after a crash that reported no final cost -- instead of losing that spend to a blank total, without double-counting a paused-then-resumed session's spend. (#239)

- Fix: `base_ref` no longer goes stale on retry/resume after a branch is manually rebased onto a new upstream head outside Kraft. (#242)

- Docs: the Kraft plugin's gates and review skills now leave line-level review threads and submit reviews, and the agent guide lists the review MCP tools. (#243)

- Fix: the chain-review step now raises the implementation time cap when the plan has more tasks than the cap can hold, instead of letting the run stop mid-plan. (#244)

- Fix: Kraft works with only the Claude Code plugin installed, and `kraft admin init` is no longer needed. Workers use the permission tool the plugin registers, and a Claude launch with no Kraft MCP server registered is refused with the fix named instead of stopping with 0 tokens. (#260)

- Fix: Kraft reads a repository's committed Claude Code plugin settings the way Claude Code does, so a repository that disables the Kraft plugin is no longer treated as having it. (#264)

- Fix: a session killed by its sandbox memory limit is no longer sometimes recorded as an ordinary failure. (#265)

- Fix: an escalation turn's `git-push` grant now covers only a push to its work item's own branch, and allows `--force-with-lease` but not a plain `--force`. (#268)

- Fix: the API also refuses a worker session's approve, reject, pause, resume, skip, abandon or retry on its own work item, and the security docs say plainly what that does and does not stop. (#269)

- Fix: a sandboxed worker can no longer move your branches or stash by planting git state in its worktree; Kraft stops for you instead. (#272)

- Fix: `kraft admin start --detach` now waits for the server to actually answer `/api/health`, not just for its pidfile to appear. (#273)

- Fix: opening `/docs` or `/redoc` in a browser shows FastAPI's API docs instead of the board.
- Fix: the Analytics "Throughput by week" chart says it counts merged items, and reads "nothing merged in this range" instead of contradicting the Completed count.
- Fix: `$KRAFT_HOME/run` is now `0700`, tightened on every start, and new databases and session logs in it are `0600`. (#275)

- Fix: a session a sandbox memory limit killed is no longer sometimes recorded as an ordinary failure when Docker drops its out-of-memory flag; it stops as an unconfirmed memory-limit kill instead. (#277)

- Fix: the board and docs site no longer load fonts from Google; the API refuses a worker's complete, cancel, escalate and attachment, override, policy and budget changes on its own item; and an escalation turn can no longer approve or reject its own item's gates. (#280)

- Security: bump PyJWT to 2.15.1 (Dependabot #18). (#281)

- Fix: an escalation turn can no longer raise or change its own work item's budget or policy; like a gate, that's a person's decision. (#282)

- Fix: Raise budget appears only when the item's own dollar cap stopped it. A stop on a policy `budget_usd`, a `token_budget` or the daily cap names that cap and how to raise it, and `kraft item raise-budget` refuses it. (#283)

- Fix: Claude workers are no longer refused when Kraft's MCP server is registered at local scope or in a managed `managed-mcp.json`; a Kraft plugin enabled but not installed now counts as not registered, and `kraft admin doctor` checks each connected repo. (#285)

- Fixed: every server route that takes a repo path refuses a relative one instead of reading it against the server's directory: `POST /api/work-items` and `POST /api/triggers` answer 422, `PATCH`/`DELETE /api/repos?path=` answer 404. Fixed: analytics filtered to the `default` chain now counts items filed without naming a chain. (#291)

- Fix: Kraft no longer force-pushes over commits a person pushed to an item's merge request branch; it stops and says how to bring them in. Fix: connecting a workspace root reuses a member you already connected on its own instead of adding an empty entry for its submodule, and `kraft admin doctor` warns about existing duplicates. (#292)

- The `list_work_items` MCP tool now names the statuses you can filter on, including `needs_human`, and no longer lists `failed`, which never matched anything.
- The docs site's canonical links now point at the real pages under `/kraft/`. The dead "Add MCP Server" and "Copy MCP Server URL" menu items are gone, `robots.txt` exists, and the search dialog has a proper accessible name.
- The PyPI page lists classifiers: Beta, console, developers, macOS and Linux, Python 3.14.
- The docs say that `--auto-gate` is on by default, explain how to install the VS Code extension, and cover an agent that isn't logged in and a port that is already in use. (#304)

## 1.1.0

### New

- New harness: Cursor's agent CLI (`agent -p`), checked with real runs on
  cursor-agent 2026.09.18-9a7762b (Kraft-bosip). It runs in `--auto-review`,
  Cursor's classifier mode; `permission_mode: force` overrides it. Every
  launch points `CURSOR_CONFIG_DIR` at a Kraft-owned directory under
  `$KRAFT_HOME/run`, rewritten with Cursor's default config and commit
  attribution off, so a worker's commits carry no `Co-authored-by: Cursor`
  trailer and the classifier no longer refuses them (Kraft-umakq). Your own
  `~/.cursor` is untouched. Tokens are read off the log; Cursor reports no cost. (#192)

- **Behaviour change: the never-signal rule is no longer on every agent launch.** It is now an opt-in steering profile, `never-signal-processes-you-didnt-start`, that a repository names in `repos.yaml` (`steering: [never-signal-processes-you-didnt-start]`). Its text is unchanged. **Existing installs lose it on upgrade until you act.** Templates are never reseeded: an install first set up on 1.0.x has no such profile, and one upgraded from 0.x has it but no repo names it. If any of your repositories run tests that start their own servers, run `kraft admin doctor` after updating: it prints the exact YAML for the library profile (skip that part if your library.yaml already has one) and for the `repos.yaml` line. An item already in flight froze its steering at intake, so it runs without the rule until it is retried or re-filed. (#193)

- Codex workers now work on a default install. Codex's sandbox refused
  writes outside the worktree, so a worker could not write its result file
  under `~/.kraft/run/results` or commit (a linked worktree commits into the
  main checkout's `.git`), and every codex item failed. Kraft now grants
  both directories on every launch through a new `writable_dirs` capability
  (Kraft-rs9pk).
- Codex runs in approve-for-me mode by default: the workspace-write sandbox
  plus Codex's automatic reviewer for anything outside it, the counterpart of
  Claude's `auto`. `permission_mode` still overrides it per harness profile or
  task.
- Fix: resuming a codex session failed at argument parsing, because
  `codex exec resume` rejects `-s` after `resume`. Every codex option is now a
  `-c` config key, which parses on both paths.
- Fix: a codex usage limit crashed the run instead of parking the item as
  rate limited. (#194)

- New harness: OpenCode (`opencode run`), for any provider OpenCode knows,
  including a ChatGPT login and OpenCode's free models (Kraft-nv1f1). Checked
  against opencode 2.0.15 with real Kraft work items on `opencode/big-pickle`
  and `openai/gpt-5.6-luna`. Every launch passes `--auto`, since `run`
  otherwise rejects every permission request. There is no `effort`: name a
  variant in the model id (`provider/model#high`). Usage comes from
  `opencode session export`, because opencode 2.x's JSON log leaves out the
  last step's tokens (Kraft-ihoen). (#195)

- New harness: Amp (`amp -x`), with Amp's mode (`low` to `ultra`) as
  `effort` (Kraft-gvrke). Checked with a real Kraft work item on a logged-in
  amp. Resuming works: every launch passes `--no-archive-after-execute`,
  since Amp archives a thread after `-x` and refuses to continue an
  archived one. Amp reports no cost Kraft can read, so none is recorded. (#196)

- Kraft's permission gate now answers Codex workers too. When a task's
  policy has something to enforce, the launch passes Codex a `PreToolUse`
  hook with `-c` and trusts only that hook, by the hash `codex app-server`
  reports; `--dangerously-bypass-hook-trust` is never used, and a launch
  whose hook Codex won't trust is refused. `deny_tools` and `allowed_tools`
  now work on Codex (`apply_patch` is checked as `Write` and `Edit`), each
  decision is logged on the timeline, and a resumed thread keeps the hook.
  Codex's web search never reaches the hook, so policy that must deny
  `WebSearch` refuses the launch (Kraft-4in7z.3).
- OpenCode and Amp workers now honour a task's `deny_tools` and
  `allowed_tools`: Kraft writes them into that launch's own config (OpenCode's
  `OPENCODE_CONFIG_CONTENT` with `--standalone`, a per-session Amp
  `--settings-file`), and the CLI enforces them. Denying `Bash` also denies
  OpenCode's code mode. An allowlisted tool on Amp is allowed outright, past
  Amp's own built-in asks. A denied tool name the CLI has no tool for refuses
  the launch; an allowlisted one grants nothing. These decisions aren't logged on the timeline, and grants aren't
  applied (Kraft-4in7z.4, Kraft-4in7z.2).
- A Codex, Cursor or other non-Claude worker that outlived a Kraft restart
  now has its tokens read with its own harness's log reader instead of
  Claude's, which found none; each session now records its harness, and
  older sessions keep Claude's reader (Kraft-9elw1).
- Kraft's permission gate now answers Cursor workers too: a `preToolUse`
  hook, written into the worktree's `.cursor/hooks.json` (never committed)
  when the task's policy has something to enforce, applies `deny_tools` and
  `allowed_tools` (which Cursor launches can now use) and logs each decision
  on the item's timeline, with the harness and Cursor's own tool name.
  Everything policy doesn't decide is left to Cursor's classifier, and a hook
  allow doesn't override it (Kraft-4in7z, Kraft-4in7z.6). New `grants:` in
  policy (`git-commit`, `git-rebase`, `git-push`) let a task's gate allow
  exactly one plain git invocation of that operation, even outside
  `allowed_tools`; a commit message with `$` or `!`, or anything chained,
  goes to the classifier when there is no allowlist, and is denied under
  one. A granted push must name a plain remote, and `--delete`, `--mirror`,
  `--all`, `--prune`, `--repo` and git's `-C` are never granted. A grant is
  the gate's logged allow: Cursor's classifier can still refuse the call
  (Kraft-4in7z.6), and a Claude task under an allowlist without `Bash` has no
  shell tool to make it with (Kraft-4in7z.12). Grants accumulate down the
  layers, and a work item's own override, or a retry's, can drop a grant but
  never add one. An
  escalation turn is granted all three by default, so it can rebase and
  push; `defaults.escalation_grants` in `policy.yaml` narrows that.
- New `policy.yaml` key `escalation_harness` picks the harness an escalation
  turn runs on (Kraft-wge0e). Unset, it is `claude`, as before. Set it in
  `defaults:`, on a repository, chain or node, or for one item with
  `kraft item set-policy`; `item` follows the harness the item's own work
  last ran on. An unknown profile is refused when `policy.yaml` is read. A
  resumed escalation or paused task now finds its session id with its own
  harness's reader, and a resumed codex thread records only what it added. (#216)

### Fixes

- Before a workspace item's draft merge requests open, each changed member is
  now rebased onto its own default branch, and the root's pointer is updated to
  match. Member drafts no longer open on the stale base they were cut from.
- The pre-MR rebase's `git rebase --abort` now has its own 30-second limit. A
  git hook that hangs during the abort stops the item for a human, with a
  message saying the worktree was left mid-rebase, instead of holding the
  worker slot forever. (#208)

- `kraft admin templates lint --dir PATH` lints a template directory
  in-process, with no server and no `$KRAFT_HOME`. It doesn't check an
  installed skills override or `policy.yaml` ceilings. (#210)

- A workspace item whose root rebase conflicts only because the root's base
  branch also moved a member's pointer now stops with a sentence naming the
  member and saying how to resolve it, after git's own conflict text. (#211)

## 1.0.8

- Fix: a `chain_revision_approval` gate now gets the same board, action-bar
  and search Approve treatment `human_review_approval` has -- its own prompt
  text, and Approve routes to the item page instead of firing a blind
  request that always 409s (the gate's Approve needs a digest only the
  artifact pane carries).

- Fix: a `read_only_violated` event (a read_only step or node changed the
  worktree) now shows what changed on the Timeline instead of the bare event
  name with no detail.

## 1.0.7

- Fix: an in-flight work item's own repository steering no longer silently
  drops if `repos.yaml`'s `path:` for that repository is hand-edited while it
  runs. The launch now finds it by the repo the item was filed against, not
  only by the repository's current path. (A workspace item's fanned-out
  member repositories are still looked up by their live path only, so a
  member's path edited mid-flight can still lose its steering -- Kraft-ku1um.)
- Fix: `kraft admin doctor` now fails a row for a connected repo whose
  `steering:` in repos.yaml names a profile the template library does not
  define, naming the repo and the missing profile. Previously a hand-edited
  repos.yaml (or a library edited outside Kraft) read healthy until the next
  work item's intake refused it.

## 1.0.6

- Fix: a gate's agent reviewer no longer approves a chain revision that
  changed after it read it — its approval is now bound to the digest of
  what it actually read, the same way a person's approval already is.
- Fix: a gate whose `auto_review` task selects an agent profile carrying its
  own `fallback:` list is now refused at launch, naming the profile, instead
  of silently ignoring the list and leaving a rate-limited review undecided.

## 1.0.5

- **Fix: a `policy.yaml` cron trigger naming an unconnected repo is now
  skipped, not filed.** `POST /work-items` and `POST /triggers` already
  refused a repo Kraft has not connected (`kraft repo connect`, Kraft-ta8nv);
  `triggers.tick` called intake directly and missed that door. It now skips
  the trigger with a logged warning and still fires the other due triggers in
  the same tick.

## 1.0.4

- Fix: `kraft item set-overrides` (and MCP `set_agent_overrides`) now refuses
  a `model`, `escalate_model` or `effort` that any agent task's harness in the
  item's chain would refuse, at the door instead of hours later when that
  task launches -- the same check a per-node override already got.

- Fix: `kraft admin doctor` now tells an install first set up on 1.0.1 or
  1.0.2 to add the pre-MR rebase from 1.0.3. The capability was recorded
  as 1.0.1, so doctor only flagged installs seeded before that.

## 1.0.3

- **Fix: the default chain's draft merge request now rebases before it
  opens.** `draft_merge_request` opened against the item's base branch as it
  stood when the worktree was cut, not wherever the base moved to while the
  item ran -- Template Schema V1 had dropped the pre-MR rebase every earlier
  chain had. `draft_merge_request` now runs a `kraft.mr_rebase` builtin task
  first, then opens the draft.
  - **This does not reach any existing install on its own.**
    `$KRAFT_HOME/templates/` is seeded once, at first run, and never
    overwritten -- `kraft admin update` replaces Kraft itself, not your
    templates. So **every install running before this release**, not only a
    hand-customized chain, keeps opening draft MRs on a stale base until you
    add the task yourself: run `kraft admin doctor` after updating, which
    lists this (and every other capability your templates are missing) with
    the exact YAML to paste in. An item already running when you update keeps
    the chain it was filed against; only an item filed after you update the
    template gets the fix.

## 1.0.2

- Fix: a session log too big to read whole now shows where it was cut off,
  with a link to the full plain-text log, and offers a download instead of
  copying the whole log into the page (Kraft-qmjk1).
- Codex: Kraft reads codex's `--json` log for token usage, the session id
  and usage limits (Kraft-w3kot).

## 1.0.1

- Fix: the Appearance settings page's palette, mode, density and board
  controls now show as disabled while your theme is still loading, instead of
  silently doing nothing if you clicked one in that window.

## 1.0.0

Kraft 1.0 makes the chain a piece of data you can read, lint, and reason
about. Chains are typed YAML under Template Schema V1. Policy is layered from
the instance down to a single task and enforced on every agent launch, and
every scope can be bounded in time and spend. The plan can revise the rest of
the chain, and a person approves the revision before it applies. Agent tasks pick
a named model tier, and can fall back to another harness or model when one is
rate-limited or unavailable. A person, not an agent, decides whether to skip,
abandon, or give more room.

### Before you upgrade from 0.x

- **Finish or abandon every in-flight work item first.** An item filed under
  0.x has no V1 chain, and 1.0 refuses to run it.
- **`kraft admin update` replaces a pre-V1 template home**, after asking (or
  with `-y`). The old home is moved to `~/.kraft/templates.pre-v1-<timestamp>`.
  There is no migration of chains: re-apply your tuning (model and effort
  pins, custom nodes) by hand from that backup.
  - Carried across unchanged: `access.yaml`, `notify.yaml`, `theme.yaml`,
    `repos.yaml`, `intake.yaml`, `steering/`, `harnesses/`.
  - `policy.yaml` keeps your value for every key V1 still has, and prints every
    key it drops.
- **Steering files become library steering profiles.** On its first start,
  1.0 adds each `templates/steering/<name>.md` to `library.yaml` as
  `steering: {<name>: {instructions: <the file's text>}}` and moves the
  directory to `templates/steering.pre-1.0/`. `repos.yaml`'s `steering:` names
  keep working. A name `library.yaml` already defines keeps the library's
  text; that file (and any empty one) is only in the moved-aside copy, and the
  log says so. An item already in flight keeps its steering: it reads its
  repository's names against the library at each launch, as it read the
  files before.
- **Harnesses are renamed:** `codex_default` → `codex`, `claude_review`
  → `claude`. A chain or policy that names an old harness must be updated.
- **Chain API routes moved** from `/api/templates/{id}` to
  `/api/templates/chains/{id}` (and `/resolved`). The old paths answer 404.
- **Check for a second `kraft` on your PATH**, such as an old Homebrew
  install. MCP servers run `kraft` by name; `kraft admin doctor` now fails when
  another install shadows this one.
- **Restart any agent session that uses Kraft's MCP tools** after upgrading.

### Highlights

- **Chains are data.** Nodes, steps, tasks and gates are typed and ordered.
  Recovery handlers, fix loops with a judge, and stuck escalation are part of
  the chain rather than hidden in code. A reusable **Library** of tasks, steps,
  nodes and steering lets chains extend shared parts. The Library has a
  Settings page, an API and a CLI.
- **Policy reaches every launch.** Policy is layered instance → repository →
  work item → chain → node → step → task. It applies to dispatch, gate
  review, escalation, the judge and recovery alike. A work item can carry its
  own policy override and its own base branch.
- **Caps at every level.** `time_cap_minutes` (running time),
  `total_time_cap_minutes` (wall clock), gate timeouts, `token_budget` and
  `budget_usd` can be set on any scope. `policy.yaml` sets defaults and maxima
  per level: `work_item`, `nodes`, `steps`, `tasks`. A child scope can't exceed
  its parent. Hitting a cap stops the item for a person and is never recorded
  as a code failure.
- **The plan can revise the chain.** After planning, a `chain_revision` node
  proposes the rest of the chain, and a gate shows you the change before it
  applies. A revision can never drop the merge-request nodes. A revision
  computed from a chain that has since changed is refused. The final gate is
  now called `final_review`.
- **Stops tell you what to do next.** A stopped item carries a
  `suggested_action` (skip, retry or abandon, with a reason). The API, the CLI
  and escalation all show it. Only a person may skip, abandon, or reset a
  limit. An escalation agent may retry its own work, and says so when it
  isn't allowed to do more.
- **Harnesses you can see.** A Harnesses page, `/api/harnesses/profiles` and
  `/providers`, and `kraft admin harnesses` show each harness, its provider,
  and which tasks use it. Each provider lists its capabilities: the CLI flag
  each one becomes, what it accepts, and what every launch forces.
- **Model tiers and fallback.** Agent profiles (`deep`, `strong`, `fast`) name
  a model tier once, with a model per provider, and tasks select a tier
  instead of spelling out a model. An opt-in fallback list moves a rate-limited
  or unavailable launch to another harness, tier or model at once, and every
  switch is logged where you will see it.
- **One steering store.** Steering profiles live in the Library. A task or a
  repository names them, and their text is frozen into the item at intake.

### Added

- **Agent profiles:** `harnesses.yaml` gains `profiles:`, named model tiers
  (`deep`, `strong`, `fast`) with a model per provider. A library task picks
  one with `profile:` instead of its own `model:`/`effort:`. The profile is
  read live at each launch. A task whose profile names no model for its
  harness's provider fails `kraft admin doctor` and stops for a human, and no
  other model is substituted. The shipped `implementer`, `repair_*` and
  `strict_judge` tasks use `profile: strong`, which is the same `sonnet` at
  `high` effort as before. An existing install keeps its files and runs
  unchanged. `kraft admin doctor` says how to adopt profiles.
- `kraft item create` matches intake: `--skip-nodes`, `--budget`,
  `--node-override`, `--autostart`. An agent asking for autostart is refused.
- Attachments can be replaced until the item starts
  (`kraft item set-attachments`). A gate trimmed for a missing attachment
  comes back once one is attached. Intake warns about a duplicate open item.
- The default chain writes the merge request's title and description before
  it opens the MR.
- **Intent-driven development:** set `intent_dir:` on a repository, and every
  agent launch is told about its intent tree. The spec, plan, code-review and
  work-brief skills apply it.
- `kraft view show` prints a usage line with cached and uncached tokens apart.
- `kraft admin doctor` checks for a shadowing `kraft` on PATH.
- The Library shows a steering profile's text as text.
- One node of a not-yet-started item can get its own `model`, `effort` and an
  `extra_prompt` appended to each of its agent tasks (`kraft item
  set-node-override`, `--node-override`, MCP `set_node_overrides`). The node's
  values beat the item-wide `set-overrides`; one the node's harness refuses is
  refused when you set it.
- `read_only: true` on a step or an exec node: Kraft checks the worktree
  before and after, and stops the item naming any file it changed. It is
  opt-in, and no shipped chain sets it.
- **Launch fallback:** a `fallback:` list, on an agent profile or on a task,
  says where a launch goes when it is rate-limited or its harness is
  unavailable, in the same dispatch: another harness, another profile, or
  another model or effort. Kraft remembers a rate-limited harness and model
  until its reset and skips it on every item, and logs each switch as a
  `launch_fallback` event, a timeline sentence and a board marker. It is opt-in, and no shipped
  task or profile declares one.

### Changed

- **Token accounting.** Spend reads each result's cumulative `modelUsage`, so
  sub-agent tokens and turns killed before their result are counted. A
  resumed CLI session is counted once. Cache writes and cache reads are stored
  apart from uncached input: `tokens_in` now means uncached input. Totals and
  budgets still count all of them. Sessions recorded before 1.0 keep their
  old total and show "cache not split".
- `kraft admin reload` rereads `policy.yaml` too. A file that doesn't validate
  is refused and the running policy is kept.
- Every settings file loads and saves through a typed model: repositories
  (with a typed sandbox), harnesses, notify, access, intake, theme.
  A repository entry without `enabled` counts as enabled.
- Tool lists in policy hold exact tool names.
- Kraft closes a work item's beads only when its branch actually changed
  something, or a member MR merged. Otherwise a `beads_left_open` event says why.
- Every shipped agent task runs on the `claude` harness.
- The never-signal-processes-you-didn't-start rule is built into every agent
  launch instead of seeded as a steering file.
- **One steering store.** A repository's `steering:` in `repos.yaml` names
  steering profiles from `library.yaml`, like a task's. The text is frozen into
  the work item at intake, so editing a profile reaches items filed afterwards.
  A repository save, an intake, and a library save are each refused when a
  repository would name a profile the library doesn't define. Steering
  profiles are created and edited on Settings → Library; the repository
  steering picker lists them.

### Fixed

- **Sandboxing:** the sandbox wraps the whole work item, and `setup_command`
  never runs on the host. Host git never runs code a sandboxed worker could
  plant: it doesn't recurse into nested repositories, and hooks are off. A
  planted repository stops the item for a person.
- **CI and merge requests:**
  - A cancelled CI run is never a verdict, and one with no successor stops
    promptly.
  - No MR is opened with zero commits.
  - A workspace root MR waits for its own approval and merge.
  - Workspace members:
    - each member rebases onto its own origin;
    - the root pointer moves only to what merged;
    - a rebased head waits for its own CI.
- A worker turn that ends with a background job still running fails and names
  the job, instead of hanging. The implementer task ships with a 120-minute cap.
- Session logs: the live tail reads each byte once, off the event loop. Huge
  logs return their last 2 MB behind a truncation marker.
- `kraft admin doctor` no longer fails on the optional embeddings extra.
  `kraft view show --json` returns the full item.
- The connect probe proposes `just test` only for a real `test` recipe.
- `install-service` works on Linux runners and reinstalls cleanly.
- A repo edit that turns on a repo with no test command, or clears the last test
  command of an enabled one, is refused, also when `enabled` is unset in
  `repos.yaml` (unset means enabled).
- `kraft view logs -n 0 -f` prints only lines written after it started, not the
  log's tail.
- A trigger added to a policy that had none at startup (Settings, or
  `kraft admin reload`) fires without a restart.
- `kraft admin doctor` fails when the embeddings extra is installed but its
  model will not load or encode; `/health` reports the last such failure.
- Filing a work item (`POST /work-items`, `POST /triggers`, `kraft item create`,
  MCP `create_work_item`) against a repo that isn't connected is refused with a
  422 that names `kraft repo connect`, instead of accepting any directory.
- Chain revision:
  - approving one applies the revision you read. The approval sends back the
    digest `kraft view artifact` prints (`kraft item approve --digest`), and a
    revision that changed since is refused with 409;
  - a revision can't skip a node whose only merge request work is in its
    recovery steps.

### Removed

- The legacy template system and the legacy intake path.
- `wait_timeout_minutes`. It is still read and migrated to the wait task's
  `total_time_cap_minutes`, with a warning, but it is refused on write.
- The seeded `steering/README.md` and `steering/never-signal-…` files. An
  existing install's copies become library steering profiles, like any other
  steering file.
- `templates/steering/*.md` as a steering store, the Settings → Steering page
  (its address opens the Library), and the `/api/steering` routes.

### Known limits

- Sibling tasks that launch together can each pass a shared budget check and
  overshoot it by their combined cost (Kraft-ib2sn).
- A sandboxed repository with submodule members is refused (Kraft-ju36l).
- The merge step does not pin the exact head its CI verified (Kraft-vomwx).
- An auto-review agent approving a chain revision gate is checked against the
  gate's last recorded view, not a view of its own (Kraft-rndd1).
- Only Claude launches can trigger a fallback: codex and gemini don't report a
  rate limit yet. They can still be fallback targets.

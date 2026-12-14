---
name: onboard
description: "Connects a repository to Kraft and verifies that its test and setup commands work in a fresh worktree. Use when a repo is not yet connected to Kraft, or a newly connected repo has not been verified. Config drift in an onboarded repo belongs to kraft:check, an unhealthy server to kraft:doctor."
---

Kraft's tools come from the `kraft` MCP server. If `kraft` is not on PATH, this
plugin has been installed without the program it drives: say so and point at
https://kraft-sdlc.dev/get-started/install rather than reporting a
connection error.

# Onboarding a repo

Five steps (connect, register, rehearse, narrow the tests only when the repo
has a test-selection tool, verify), each followed by a check against the repo
itself — a zero exit code says the command ran, not that what it did was
right. Then hand off to `kraft:check`.

Connecting and `--verify` both go through the server, so run `kraft admin
health` first: it exits 1 when the server isn't up. If it fails, report that
and stop - `kraft admin start --detach` (or the service) comes first.

1. **Connect.** First learn whether the repo is already connected, without
   calling `ensure_repo` (it saves as soon as it is called): `kraft repo list`
   marks the repo you are in with `*`. If it is listed, the repo keeps the
   commands it has: read them (`kraft repo list --json` carries each repo's
   `test_command`, or its `test_scopes`, and `setup_command`) against the
   repo's docs, and any correction goes to the person (below). Otherwise read
   how the repo says to build and test itself before you connect it: its
   README, CONTRIBUTING, agent instructions (`CLAUDE.md`, `AGENTS.md`) and CI
   config. Look for the command a contributor is told to run, and any rule that
   the raw runner must not be called directly.

   `ensure_repo` saves as soon as it is called, and a second call with commands
   changes nothing, so decide before the first. If the docs name a test or setup
   command, pass it in that call (a wrapper the probe can't know, such as
   `./ci/run-tests`): `ensure_repo(test_command=..., setup_command=...)`. Call it
   bare only when they name none. It then proposes a test and a setup command
   from the repo's own committed files (origin's default branch, or HEAD with no
   origin, so a change not pushed yet is not read), best evidence first:
   - a task runner's `test`/`setup` task (justfile, Makefile, Taskfile, mise,
     `script/test`)
   - the toolchain its lockfile names (pnpm, Poetry, Gradle, Cargo, ...)
   - what CI runs, where neither of those has a test command

   The answer gives each command's source (`test_markers`, `scopes`) and every
   other candidate it saw (`candidates`). Report `missing_setup` (a directory
   with tests and no setup), `stopped` (why no test command was found) and
   `missing_tools` (programs a command needs that PATH lacks) when they aren't
   empty.

   Pass commands through `ensure_repo`, not `kraft repo connect --test-command`
   from your shell: Kraft records that as the person's own call, saves the repo
   enabled and never says `held`. What the call saves:
   - Kraft's own proposal with a test command: saved enabled.
   - Kraft's own proposal with none: saved disabled.
   - Commands you pass: saved disabled (the answer's `held` says so). They run
     for every work item, so you can't file work on it until the person has read
     them in Settings › Repos and enabled it there.

   Either way the person sees the commands only through you. Show them what was
   saved, each command with its source, and the candidates it passed over, then
   ask them to confirm or correct it before the first work item. Say which you
   chose and why.

   An empty command means "deliberately nothing", not an oversight:
   - A repo with nothing to prepare declares `setup_command: ""`. A repo with no
     `setup_command` key at all is a different case: its next work item stops
     rather than guessing.
   - A repo with no tests declares `test_command: ""`. Declare
     no tests only when the person says the repo has none: every work item on
     it passes verification without running a test. `ensure_repo(test_command="")`
     saves the repo disabled for that reason, and the person enables it.

   The setup command prepares every worktree for this repo, so check it as
   hard as the test command. A repo with more than one project in it gets a
   test scope per project, with its commands run from that directory
   (`sh -c 'cd web && npm test'`). Read those back too.

   Once a repo is connected, `ensure_repo` leaves it alone, and its commands
   are a person's to change. To correct them, tell the person
   what to change and why: they change it in Settings › Repos. Don't edit a
   command in `~/.kraft/config/repos.yaml` yourself; a command there runs for
   every work item, so a person sets it. A convention Kraft keeps getting wrong
   across repos belongs in `~/.kraft/config/detectors.yaml` instead: see
   https://kraft-sdlc.dev/reference/configuration/repos/detectors

   If connect fails: a repo with no commit yet is refused, since a work item's
   branch starts from one. A connect that times out may still be saved, so
   check `kraft repo list` before connecting again.

   If the repo has submodules, connect writes each `.gitmodules` path as its
   own repo entry, not a sub-field of this one — run `kraft repo list --all`
   (they're `managed: false` until touched, so plain `kraft repo list` won't
   show them) and say how many landed. Each is a real, disabled repo of its
   own: it needs its own probed `test_command` checked the same way as the
   parent's, and a person enables it in Settings › Repos before any item can
   be scoped to it — connecting the parent does not turn any of them on.

2. **Register.** Nothing to run when this skill came with the Kraft plugin:
   the plugin registers Kraft's MCP server itself, and workers find it there
   (`kraft admin doctor`'s `mcp server` row names the tool they use).
   `kraft admin init` installs this same plugin from Kraft's own copy, in
   every agent it finds. A session without the plugin - Kraft's tools
   unreachable, or the skills installed by hand - needs it: say so and let
   the person run `kraft admin init`, which asks before it changes anything.

3. **Rehearse.** A worktree is a fresh checkout of HEAD: nothing untracked
   comes with it. Find out now, while you can still ask, rather than on the
   repo's first work item.

   `kraft repo connect --verify` cuts a throwaway worktree of the commit a
   work item starts from (origin's default branch), runs the declared
   `setup_command` the way every work item does, then each test scope's
   command, and removes the worktree. It prints each command's result and
   time, and the tail of the output of any that failed. It also fails on a
   command that runs past `--timeout` minutes (a test runner in watch mode),
   and on one that leaves files every work item would commit. These are
   the repo's own commands running on this machine, and the test suite can
   take minutes, not seconds: say what you are about to run and let the
   person decide whether to run it now. A harness's tool timeout can cut a long
   run off, so run it in the background, or give the person the command. If they
   decline, or it can't run here, say onboarding is unverified and still run
   step 5. A sandboxed repo is refused unless the person asks for `--on-host`.

   A failure is the finding, not an error to route around. Run
   `git -C <repo> ls-files --others --directory`: a root-level file it lists
   is a file no worktree gets. A toolchain pin (`.python-version`,
   `.nvmrc`, `.tool-versions`), a `.env`, an `.npmrc` — any of these can
   change what the worktree resolves without changing whether either command
   exits zero, so read the list even when `--verify` passes. A pin is the
   likeliest to fail silently: `requires-python = "~=3.11"` is satisfied by
   3.14 too, so the wrong interpreter can pass every test without saying so.

   Anything the repo genuinely needs goes in its `repos.yaml` entry. Unlike a
   command, `local_files` is yours to add there:

   ```yaml
   local_files:
     - .python-version
   ```

   Kraft copies those into every worktree before it runs `setup_command`, and
   **refuses any entry the repo does not gitignore** — it cannot keep an
   unignored file out of a commit. If a needed file isn't ignored, it needs an
   ignore rule rather than dropping it from `local_files`, and the rule has to
   be on the branch the worktree is cut from (origin's default branch, or HEAD
   with no origin): a local `.gitignore` edit changes nothing for `--verify`.
   That is a commit and push in the person's repo, so ask first; `--verify`
   stays red until it lands. Re-run `kraft repo connect --verify` then, and say
   whether it went green.

   Do not put a directory or a glob in `local_files`; it takes literal file
   paths, and the list is validated on load.

4. **Narrow the tests (only with a test-selection tool).** Verification runs a
   scope's `command`, normally the whole suite, in its first round and in every
   repair round. A repo whose tooling can pick the tests a change affects can
   let verification run only those, and leave the full suite to the merge
   request's CI.

   - **Find the tool.** Look for what the repo already uses to pick tests:
     pytest-testmon, `jest --findRelatedTests`, `nx affected`, Go's package
     graph, Bazel. For each test scope, propose a `targeted_command` beside its
     `command`, as YAML for the person to save in Settings › Repos: it's a
     command, so it's theirs, and so is `carry`. Kraft gives it
     `KRAFT_TEST_BASE` (the branch's base commit) and `KRAFT_CHANGED_FILES` (the
     path of a file listing the changed paths, one per line). It must run more,
     never less, when it cannot see a change: a YAML or a generated file is
     invisible to testmon, so the command runs the full suite for one.
   - **`carry`.** Only for a tool whose state lives in files: testmon's
     `.testmondata` and `.testmondata-wal` (a single-process run leaves the
     WAL, an xdist run does not). Only state that is safe when stale: the tool
     checks file content, runs more when unsure, and updates on every run. A
     tool that trusts its cache by timestamp alone does not belong in `carry`.
     The rules are `local_files`': literal file paths, and git must ignore them.

     ```yaml
     carry:
       - .testmondata
     test_scopes:
       - paths: ["src/**", "tests/**"]
         command: <the full suite>
         targeted_command: <the tool's command>
     ```

   - **Check the command for these.** testmon needs xdist to be fast, and
     `--testmon-forceselect` because `-m`, `-k`, `--lf` or a `file::test`
     argument silently turn its selection off. Tests that check committed
     generated files should always run, since testmon cannot see the import-time
     code that makes them stale.
   - **Warn about CI.** Targeted verification leaves the full suite to the
     merge request's CI. When the repo has no forge remote, sets
     `ci_checks: false`, or its default chain opens no merge request (like
     `quick-task`), the full suite then runs nowhere. Say so, and point at the
     `suite: full` option of the verification task, in a second verification
     node after `verification`.
   - **Check that it narrows.** Run the targeted command once to warm it,
     touch one source file, run it again, and confirm the second run ran far
     fewer tests than the full command. Do it in the person's own checkout only
     with their go-ahead, since it writes the tool's state there; otherwise in
     a scratch worktree.
   - **No such tool:** say so, and leave both fields out.

   Once they've saved it, finish with `kraft repo connect --verify`. It seeds
   the carried files as a work item would, runs the targeted command against the
   changes of `HEAD^1` (a repo with a single commit skips that run and says so),
   and lists each carried file with where it came from and whether git ignores
   it.

5. **Verify.** Run `kraft admin doctor` - confirm `mcp server` and the
   `repo <name>` row both read `ok`. If either doesn't, stop and report the
   exact line rather than declaring onboarding done with a known problem still
   open. Then report: the commands saved and their source, the candidates
   passed over, the `--verify` result per command, the untracked root files
   found and any `local_files` added, and what the person still owes (enabling
   the repo in Settings › Repos).

Finish by handing off into `kraft:check` for the full drift report against
this install's library and chains — that skill already owns the diff, no need
to repeat it here.

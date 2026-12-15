"""`kraft repo connect --verify`: rehearse a repo's declared commands once, in
a throwaway worktree, while a person is still watching.

A work item's worktree is a fresh checkout of the commit the probe read
(`detect.source_ref`: origin's default branch, else HEAD) with nothing
untracked in it but the entry's `local_files`. So this runs exactly what a
work item would -- the entry's `setup_command` through a shell, then each
test scope's command split into argv, from the worktree's root, with the
worker's allowlisted environment and nothing more (no `CI=true`: workers do
not get one either, and a rehearsal that differs proves less) -- and reports
each one's outcome and time.

Two things a work item would trip over are checked on the way:

- a step that does not finish in `timeout` minutes, the usual cause being a
  test runner in watch mode, which a work item would wait on too;
- a step that leaves files git would commit (an unlocked `uv sync` writing
  uv.lock, a `build/` directory nobody ignored): every work item would commit
  them into its merge request.

On the host, always. A sandboxed repo's commands run in its sandbox when a
work item runs them, so rehearsing them on the host is refused unless the
caller says `on_host`.
"""

from __future__ import annotations

import os
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

from kraft import builtins as builtins_mod
from kraft import config as config_mod
from kraft import detect
from kraft.adapters.forge.git import LOCK_COMMANDS
from kraft.paths import RunDirs, default_run_dir
from kraft.worker.env import TEST_ENV, worker_env

#: Lines of a failed command's output shown; the rest is in the log it names.
_TAIL = 20
#: Fields the API tells beside an entry, which the entry itself does not have.
_TOLD = {
    "already_connected",
    "test_markers",
    "candidates",
    "scopes",
    "missing_setup",
    "read_from",
    "stopped",
}


def _run(
    argv: list[str] | str, cwd: Path, env: dict, log: Path, timeout_s: float
) -> tuple[str, float]:
    """("passed" | "failed" | "timed out", seconds). A step that times out,
    or is interrupted (Ctrl-C), is killed with every process it started:
    `sh -c` dying alone would leave its npm and node children writing into a
    worktree being removed. Its own session keeps the terminal's SIGINT from
    reaching it, so the kill is this function's to do."""
    started = time.monotonic()
    with log.open("w") as out:
        try:
            proc = subprocess.Popen(
                argv,
                cwd=cwd,
                env=env,
                shell=isinstance(argv, str),
                stdout=out,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError as exc:  # a test command whose program is not installed
            out.write(f"{exc}\n")
            return "failed", time.monotonic() - started
        try:
            code = proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            return "timed out", time.monotonic() - started
        except BaseException:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            raise
    return ("passed" if code == 0 else "failed"), time.monotonic() - started


def _tail(log: Path) -> str:
    lines = log.read_text("utf-8", "replace").splitlines()
    return "\n".join(f"    {line}" for line in lines[-_TAIL:])


def _changed(worktree: Path, *, setup: bool = False) -> tuple[set[str], set[str]]:
    """(what `git add -A` would stage, the installs left out of it). The
    first: untracked files git does not ignore, and tracked files changed,
    less Kraft's own roots and an untracked virtualenv or `node_modules`,
    which Kraft's sweep leaves out (`forge.git.work_product_pathspec`), and,
    after the `setup` step, a lockfile it wrote, which the sweep leaves out
    too. The second: those installs, by directory or file. The agent commits
    on its own too, and a `git add -A` of its takes one the repo does not
    ignore."""
    from kraft.adapters.forge.git import WRITTEN_LOCKFILES, is_environment

    out = subprocess.run(
        ["git", "status", "--porcelain=v1", "-z", "--untracked-files=all"],
        cwd=worktree,
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    entries = [(entry[:2], entry[3:]) for entry in out.split("\0") if len(entry) > 3]
    kraft_roots = tuple(f"{r}/" for r in config_mod.KRAFT_ROOTS)

    def install(path: str) -> str | None:
        parts = path.split("/")
        if setup and parts[-1] in WRITTEN_LOCKFILES:
            return path
        for n in range(1, len(parts)):
            if is_environment(worktree.joinpath(*parts[:n])):
                return "/".join(parts[:n])
        return None

    changed: set[str] = set()
    installs: set[str] = set()
    for code, p in entries:
        if p.startswith(kraft_roots):
            continue
        where = install(p) if code == "??" else None
        if where is None:
            changed.add(p)
        else:
            installs.add(where)
    return changed, installs


def _scopes(entry: config_mod.RepoEntry) -> list[tuple[str | None, str | None, str, str | None]]:
    """(label, setup to run first, command, targeted command) per test scope,
    the repository's then each area's -- `dispatch._select_scopes`' table, with
    every scope selected, as a change touching everything would."""
    scopes = [
        (", ".join(s.paths), None, s.command, s.targeted_command) for s in entry.test_scopes or ()
    ]
    if not scopes and entry.test_command:
        scopes = [(None, None, entry.test_command, None)]
    for name, area in entry.areas.items():
        for s in (area.get("verification") or {}).get("test_scopes") or []:
            scopes.append(
                (
                    f"area {name}: {', '.join(s['paths'])}",
                    area.get("setup"),
                    s["command"],
                    s.get("targeted_command"),
                )
            )
    return scopes


def _change(worktree: Path, logs: Path) -> dict[str, str] | None:
    """What a targeted command is handed in place of a work item's change: the
    last commit, against its first parent (so a merge commit works). The paths
    go in a file beside the logs, outside the worktree, as a work item's do.
    None for a repo with a single commit, which has no change to hand."""
    base = config_mod.git_read(
        worktree, "rev-parse", "--verify", "-q", "HEAD^1", expected_failure=True
    )
    if not base:
        return None
    listed = config_mod.git_read(
        worktree,
        "-c",
        "core.quotePath=false",
        "diff",
        "--name-only",
        "--no-renames",
        "HEAD^1",
        "HEAD",
        strip=False,
    )
    changed = logs / "changed-files"
    changed.write_text(listed or "", encoding="utf-8")
    return {"KRAFT_TEST_BASE": base, "KRAFT_CHANGED_FILES": str(changed)}


def _steps(
    entry: config_mod.RepoEntry, say, change: dict[str, str] | None
) -> tuple[list[tuple[str, list[str] | str, dict[str, str] | None]], bool]:
    """The commands to run, in order, each with the extra environment of a
    targeted step (`change`, see `_change`), and whether the entry declares
    enough for a work item to start at all."""
    ok = True
    steps: list[tuple[str, list[str] | str, dict[str, str] | None]] = []
    if entry.setup_command is None:
        say("  setup: none declared -- a work item on this repo stops before it starts")
        ok = False
    elif entry.setup_command:
        steps.append(("setup", entry.setup_command, None))
    else:
        say('  setup: "" (nothing to prepare)')
    scopes = _scopes(entry)
    if not scopes:
        if entry.test_command == "":
            say('  tests: "" (this repo declares no tests)')
        else:
            say("  tests: none declared -- verify stops every work item here")
            ok = False
    ran_setups: set[str] = set()
    for label, area_setup, command, targeted in scopes:
        step = "test" if label is None else f"test [{label}]"
        refused = [
            (cmd, op)
            for cmd in (area_setup, command, targeted)
            if cmd and (op := config_mod.shell_operator(cmd)) is not None
        ]
        for cmd, op in refused:
            say(
                f"  {step}: {cmd!r} runs without a shell, so {op!r} is passed to it "
                "as an argument and the rest never runs; write it as sh -c '...' in repos.yaml"
            )
            ok = False
        if refused:
            continue
        if area_setup and area_setup not in ran_setups:
            ran_setups.add(area_setup)
            steps.append((f"area setup ({label})", shlex.split(area_setup), None))
        steps.append((step, shlex.split(command), None))
        if targeted and change is None:
            say(
                f"  targeted {step}: skipped: the repo has a single commit, "
                "so there is no change to hand it"
            )
        elif targeted:
            steps.append((f"targeted {step}", shlex.split(targeted), change))
    return steps, ok


def verify(stored: dict, *, say=print, timeout_minutes: float = 30, on_host: bool = False) -> bool:
    """Run `stored`'s (a repos.yaml entry, as the API returns it) setup and
    test commands in a fresh worktree; True when every one passed and left
    nothing for a commit to pick up."""
    entry = config_mod.RepoEntry.model_validate(
        {k: v for k, v in stored.items() if k not in _TOLD},
        context={"unrecognised_keys_reported": True},
    )
    repo = Path(entry.path)
    if entry.effective_sandbox is not None and not on_host:
        say(
            "verify: this repo runs sandboxed, and --verify would run its commands on this "
            "machine instead; pass --on-host to do that anyway"
        )
        return False
    env = worker_env(entry)
    ref = detect.source_ref(repo) or "HEAD"
    logs = Path(tempfile.mkdtemp(prefix="kraft-verify-logs-"))
    worktree = Path(tempfile.mkdtemp(prefix="kraft-verify-")) / "checkout"
    added = subprocess.run(
        ["git", "-C", str(repo), "worktree", "add", "--detach", "-q", str(worktree), ref],
        capture_output=True,
        text=True,
        check=False,
    )
    if added.returncode != 0:
        shutil.rmtree(worktree.parent, ignore_errors=True)
        shutil.rmtree(logs, ignore_errors=True)
        say(f"verify: could not cut a worktree of {ref}: {added.stderr.strip()}")
        return False
    say(f"verify: a fresh worktree of {ref} at {worktree}")
    try:
        ok = _rehearse(entry, repo, worktree, env, logs, timeout_minutes, say)
    finally:
        subprocess.run(
            ["git", "-C", str(repo), "worktree", "remove", "--force", str(worktree)],
            capture_output=True,
            check=False,
        )
        shutil.rmtree(worktree.parent, ignore_errors=True)
    if ok:  # a failure's output is named above, for the person to read
        shutil.rmtree(logs, ignore_errors=True)
    say("verify: passed" if ok else "verify: failed -- fix the entry in repos.yaml and run again")
    return ok


def _seed_carry(entry, repo, worktree, say) -> bool:
    """Seed the `carry` files as a work item's worktree is seeded, and say where
    each came from. False when git does not ignore one, which a work item would
    refuse. Never saves a copy back."""
    if not entry.carry:
        return True
    run_dirs = RunDirs(Path(os.environ.get("KRAFT_RUN_DIR") or default_run_dir()))
    carry_in = builtins_mod._carry_set(run_dirs, repo, worktree, list(entry.carry), None)
    where = "saved copy" if carry_in.source == "saved" else "checkout"
    if carry_in.torn:
        say("  carry: the checkout's files changed while they were copied; the tool starts cold")
    ok = True
    for rel in entry.carry:
        if rel in carry_in.refused or (
            rel not in carry_in.carried
            and not carry_in.torn
            and not builtins_mod._is_ignored(worktree, rel)
        ):
            say(
                f"  carry: {rel} not carried: git does not ignore it, "
                "so a work item would refuse it"
            )
            ok = False
        elif rel in carry_in.carried:
            say(f"  carry: {rel} <- the {where} (git ignores it)")
        elif carry_in.torn:
            continue
        elif carry_in.source == "none":
            say(
                f"  carry: {rel} <- no saved copy and none in the checkout; "
                "the tool starts cold (git ignores it)"
            )
        else:
            say(
                f"  carry: {rel} <- not in the {where}; the tool starts without it (git ignores it)"
            )
    return ok


def _rehearse(entry, repo, worktree, env, logs, timeout_minutes, say) -> bool:
    # The worker's own copy, with its guards: a file the repo does not
    # ignore, or one that would land outside the worktree, is not carried.
    _, refused = builtins_mod._carry_local_files(repo, worktree, list(entry.local_files))
    ok = not refused
    for rel in refused:
        say(f"  local_files: {rel} not carried: it is not a file, or the repo does not ignore it")
    ok = _seed_carry(entry, repo, worktree, say) and ok
    baseline, installed = _changed(worktree)
    steps, declared = _steps(entry, say, _change(worktree, logs))
    ok = ok and declared
    for n, (label, argv, extra) in enumerate(steps):
        shown = argv if isinstance(argv, str) else shlex.join(argv)
        say(f"  {label}: {shown} ...")
        log = logs / f"{n:02d}.log"
        # Dispatch runs an area's setup and a test with `TEST_ENV` on top, so
        # the bytecode a Python test would write is no file a work item leaves.
        step_env = env if label == "setup" else {**env, **TEST_ENV, **(extra or {})}
        outcome, took = _run(argv, worktree, step_env, log, timeout_minutes * 60)
        say(f"    {outcome if outcome == 'passed' else outcome.upper()} in {took:.1f}s")
        if outcome != "passed":
            ok = False
            say(_tail(log))
            say(f"    full output: {log}")
        if outcome == "timed out":
            say(
                f"    it did not finish in {timeout_minutes:g} minutes, and a work item would "
                "wait on it too. A test runner in watch mode is the usual cause: give it its "
                'run-once flag, or `env: {CI: "true"}` in the repo\'s repos.yaml entry, which '
                "workers get too"
            )
        changed, installs = _changed(worktree, setup=label == "setup")
        left = sorted(changed - baseline - installed)
        for where in sorted(installs - installed):
            # Not a failure: Kraft's own commits leave it out.
            if (worktree / where).is_file():
                say(
                    f"    left {where}, a lockfile the repo does not commit: Kraft's commits "
                    "leave it out, but an agent's `git add -A` would commit it. Commit one "
                    f"({LOCK_COMMANDS[Path(where).name]}), so every work item installs the "
                    "same versions"
                )
                continue
            say(
                f"    left {where}/, an install the repo does not ignore: Kraft's commits "
                "leave it out, but an agent's `git add -A` would commit it. Ignore it "
                "(.gitignore)"
            )
        installed |= installs
        if left:
            ok = False
            more = f" and {len(left) - 8} more" if len(left) > 8 else ""
            say(
                f"    left files every work item would commit: {', '.join(left[:8])}{more}. "
                "Ignore them (.gitignore), or have the command not write them (commit its "
                "lockfile)"
            )
            baseline |= set(left)
        if outcome != "passed" and label == "setup":
            say("  the tests were not run: nothing after a failed setup can be trusted")
            break
    return ok

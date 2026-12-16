"""What `kraft item takeover` asks and does with the worktree when a person leaves the
agent of a takeover at a review gate: the uncommitted files they left, and the question
that sits at the prompt. Plain git and `input`: the CLI is a client, so nothing here
reaches the server's store, adapters or takeover code."""

from __future__ import annotations

import subprocess
import sys


def _git(cwd: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "--no-optional-locks", *args], cwd=cwd, capture_output=True, text=True, check=False
    )


def _must(cwd: str, *args: str) -> str:
    done = _git(cwd, *args)
    if done.returncode != 0:
        raise ValueError(f"git {args[0]} failed: {(done.stderr or done.stdout).strip()}")
    return done.stdout.strip()


def dirty_files(cwd: str) -> list[str]:
    """The files `git status` lists as changed or untracked in `cwd`."""
    out = _git(cwd, "status", "--porcelain", "--untracked-files=all").stdout
    return [line[3:] for line in out.splitlines() if len(line) > 3]


def commit_all(cwd: str, wid: str) -> None:
    """Everything in the worktree, as one commit. Raises ValueError when git refuses."""
    _must(cwd, "add", "-A")
    _must(cwd, "commit", "-q", "-m", f"Fix by hand in a takeover of {wid}")


def stash_to_ref(cwd: str, wid: str) -> str:
    """Everything uncommitted, kept as a commit under `refs/kraft/takeover/<wid>`, or `-2`,
    `-3`... when an earlier stash holds that name (nothing is overwritten), and cleared from
    the worktree. Never the shared stash stack, which other worktrees and sessions push to
    and pop from. Returns the ref."""
    base = f"refs/kraft/takeover/{wid}"
    _must(cwd, "add", "-A")
    sha = _must(cwd, "stash", "create")
    if not sha:  # nothing to keep: only ignored files, or a tree that cleaned itself
        raise ValueError("nothing uncommitted to stash")
    ref, n = base, 1
    while _git(cwd, "rev-parse", "--verify", "--quiet", ref).returncode == 0:
        n += 1
        ref = f"{base}-{n}"
    _must(cwd, "update-ref", ref, sha)
    _must(cwd, "reset", "-q", "--hard", "HEAD")
    return ref


def ask(question: str, choices: str, default: str) -> str:
    """One letter of `choices`, `default` for a blank or other answer. Without a terminal, at
    the end of input or on Ctrl-C the answer is `default` too: nobody is there to decide
    anything that can't be undone."""
    if not sys.stdin.isatty():
        return default
    try:
        answer = input(f"{question} ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return default
    return answer[0] if answer and answer[0] in choices else default

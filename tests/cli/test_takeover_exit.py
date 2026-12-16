"""`kraft.cli.takeover_exit`: what the CLI does to the worktree and the prompt when a person
leaves the agent of a takeover at a review gate."""

from __future__ import annotations

import builtins

import pytest
from support.harness import git, make_repo, write

from kraft.cli import takeover_exit


def test_dirty_files(tmp_path):
    repo = make_repo(tmp_path)
    assert takeover_exit.dirty_files(str(repo)) == []
    write(repo, "README.md", "changed\n")
    write(repo, "new/dir/file.txt", "new\n")

    assert sorted(takeover_exit.dirty_files(str(repo))) == ["README.md", "new/dir/file.txt"]


def test_commit_all_moves_the_tip(tmp_path):
    repo = make_repo(tmp_path)
    before = git(repo, "rev-parse", "HEAD")
    write(repo, "new.txt", "x\n")

    takeover_exit.commit_all(str(repo), "w1")

    assert git(repo, "rev-parse", "HEAD") != before
    assert git(repo, "log", "-1", "--format=%s") == "Fix by hand in a takeover of w1"
    assert takeover_exit.dirty_files(str(repo)) == []


def test_commit_all_says_why_git_refused(tmp_path):
    repo = make_repo(tmp_path)

    with pytest.raises(ValueError, match="git commit failed"):
        takeover_exit.commit_all(str(repo), "w1")  # nothing to commit


def test_stash_to_ref_keeps_the_changes_off_the_branch(tmp_path):
    repo = make_repo(tmp_path)
    tip = git(repo, "rev-parse", "HEAD")
    shared = git(repo, "stash", "list")
    write(repo, "README.md", "changed\n")
    write(repo, "untracked.txt", "u\n")

    ref = takeover_exit.stash_to_ref(str(repo), "w1")

    assert ref == "refs/kraft/takeover/w1"
    assert takeover_exit.dirty_files(str(repo)) == []
    assert git(repo, "rev-parse", "HEAD") == tip
    kept = git(repo, "show", ref, "--stat", "--format=")
    assert "README.md" in kept and "untracked.txt" in kept
    assert git(repo, "stash", "list") == shared  # the shared stash stack is untouched


def test_a_second_stash_keeps_the_first(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "one.txt", "1\n")
    first = takeover_exit.stash_to_ref(str(repo), "w1")
    write(repo, "two.txt", "2\n")

    second = takeover_exit.stash_to_ref(str(repo), "w1")

    assert (first, second) == ("refs/kraft/takeover/w1", "refs/kraft/takeover/w1-2")
    assert "one.txt" in git(repo, "show", first, "--stat", "--format=")
    kept = git(repo, "show", second, "--stat", "--format=")
    assert "two.txt" in kept and "one.txt" not in kept


def test_stash_to_ref_with_nothing_to_keep_says_so(tmp_path):
    repo = make_repo(tmp_path)

    with pytest.raises(ValueError, match="nothing uncommitted"):
        takeover_exit.stash_to_ref(str(repo), "w1")


def _raises(exc):
    def fail(prompt=""):
        raise exc

    return fail


@pytest.mark.parametrize(
    ("tty", "typed", "expected"),
    [
        pytest.param(False, "c", "k", id="not-a-terminal"),
        pytest.param(True, EOFError(), "k", id="end-of-input"),
        pytest.param(True, KeyboardInterrupt(), "k", id="ctrl-c"),
        pytest.param(True, "", "k", id="blank-is-the-default"),
        pytest.param(True, "x", "k", id="another-letter-is-the-default"),
        pytest.param(True, "S", "s", id="a-choice-in-any-case"),
        pytest.param(True, "commit", "c", id="a-word-is-its-first-letter"),
    ],
)
def test_ask_takes_the_default_without_a_terminal(monkeypatch, tty, typed, expected):
    monkeypatch.setattr(takeover_exit.sys.stdin, "isatty", lambda: tty)
    monkeypatch.setattr(
        builtins,
        "input",
        _raises(typed) if isinstance(typed, BaseException) else (lambda prompt="": typed),
    )

    assert takeover_exit.ask("what?", "csk", "k") == expected

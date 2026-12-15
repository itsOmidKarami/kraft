"""`kraft repo connect --verify`: a repo's declared commands, rehearsed once in
a throwaway worktree."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import pytest
from support.harness import commit_all, git, make_repo, write

from kraft import carried
from kraft.cli import verify


def _entry(repo, **fields) -> dict:
    return {"path": str(repo), "setup_command": "", "test_command": None, **fields}


def _verify(entry, **kw) -> tuple[bool, str]:
    lines: list[str] = []
    return verify.verify(entry, say=lines.append, **kw), "\n".join(lines)


def _gone(pid: str) -> bool:
    """Whether process `pid` is dead or a zombie within a few seconds: a
    SIGKILL is delivered, not instantly done, on a loaded machine."""
    status = Path(f"/proc/{pid}/status")
    for _ in range(500):
        try:
            lines = status.read_text().splitlines()
            state = next(line for line in lines if line.startswith("State:"))
        except (OSError, StopIteration):
            return True
        if "zombie" in state or "dead" in state:
            return True
        time.sleep(0.01)
    return False


def _repo(tmp_path, files: dict[str, str] | None = None, name: str = "sample") -> Path:
    repo = make_repo(tmp_path, name=name)
    for rel, text in (files or {}).items():
        (repo / rel).write_text(text)
    commit_all(repo)
    return repo


def _worktrees(repo) -> int:
    listed = subprocess.run(
        ["git", "-C", str(repo), "worktree", "list", "--porcelain"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return listed.count("worktree ")


@pytest.mark.parametrize(
    "scoped, label", [(False, "test"), (True, "test [**]")], ids=["test-command", "explicit-glob"]
)
def test_setup_runs_first_in_a_fresh_worktree_and_the_tests_see_it(tmp_path, scoped, label):
    repo = _repo(tmp_path, {".gitignore": "prepared\n"})
    (repo / "untracked.txt").write_text("not in a worktree")
    command = "test -f prepared -a ! -f untracked.txt"
    fields = (
        {"test_scopes": [{"paths": ["**"], "command": command}]}
        if scoped
        else {"test_command": command}
    )
    entry = _entry(repo, setup_command="touch prepared", **fields)
    ok, said = _verify(entry)
    assert ok, said
    assert "setup: touch prepared ...\n    passed" in said
    assert f"  {label}: test -f prepared" in said
    assert _worktrees(repo) == 1, "the throwaway worktree is removed"


def test_a_failing_test_fails_verify_showing_its_output(tmp_path):
    repo = _repo(tmp_path)
    ok, said = _verify(_entry(repo, test_command="sh -c 'echo boom >&2; exit 3'"))
    assert not ok
    assert "FAILED" in said and "boom" in said
    assert said.endswith("verify: failed -- fix the entry in repos.yaml and run again")
    assert _worktrees(repo) == 1


def test_a_pass_leaves_no_logs_behind_and_a_failure_keeps_the_one_it_names(tmp_path, monkeypatch):
    scratch = tmp_path / "tmp"
    scratch.mkdir()
    monkeypatch.setattr(verify.tempfile, "tempdir", str(scratch))
    repo = _repo(tmp_path)
    ok, _ = _verify(_entry(repo, test_command="true"))
    assert ok and list(scratch.glob("kraft-verify-*")) == []
    ok, said = _verify(_entry(repo, test_command="false"))
    named = said.split("full output: ")[1].splitlines()[0]
    assert not ok and Path(named).is_file()


def test_a_failed_setup_runs_no_tests(tmp_path):
    repo = _repo(tmp_path)
    ok, said = _verify(_entry(repo, setup_command="exit 1", test_command="true"))
    assert not ok
    assert "the tests were not run" in said
    assert ": true ..." not in said


def test_a_test_program_that_is_not_installed_is_a_failure_not_a_crash(tmp_path):
    ok, said = _verify(_entry(_repo(tmp_path), test_command="no-such-runner-xyz"))
    assert not ok
    assert "No such file" in said


def test_an_undeclared_setup_or_test_command_fails_verify(tmp_path):
    repo = _repo(tmp_path)
    ok, said = _verify({"path": str(repo), "setup_command": None, "test_command": "true"})
    assert not ok and "setup: none declared" in said
    ok, said = _verify(_entry(repo))
    assert not ok and "tests: none declared" in said


def test_a_repo_declaring_no_tests_passes(tmp_path):
    ok, said = _verify(_entry(_repo(tmp_path), test_command=""))
    assert ok, said
    assert 'tests: "" (this repo declares no tests)' in said


def test_local_files_reach_the_worktree_as_they_would_a_work_items(tmp_path):
    repo = _repo(tmp_path, {".gitignore": ".python-version\n"})
    (repo / ".python-version").write_text("3.12\n")
    entry = _entry(repo, local_files=[".python-version"], test_command="test -f .python-version")
    ok, said = _verify(entry)
    assert ok, said


def test_a_local_file_the_repo_does_not_ignore_is_refused_as_a_worker_refuses_it(tmp_path):
    repo = _repo(tmp_path)
    (repo / ".env").write_text("X=1\n")
    ok, said = _verify(_entry(repo, local_files=[".env"], test_command="true"))
    assert not ok
    assert "local_files: .env not carried" in said


@pytest.mark.parametrize(
    ("ignored", "checkout", "saved", "test_command", "expect_in_said", "ok"),
    [
        (
            True,
            "co",
            None,
            "test -f .testmondata",
            "carry: .testmondata <- the checkout (git ignores it)",
            True,
        ),
        (
            True,
            "co",
            "saved",
            "grep -q saved .testmondata",
            "carry: .testmondata <- the saved copy (git ignores it)",
            True,
        ),
        (True, None, None, "true", "the tool starts cold", True),
        (
            False,
            "co",
            None,
            "true",
            "carry: .testmondata not carried: git does not ignore it",
            False,
        ),
    ],
    ids=["from-the-checkout", "from-the-saved-copy", "cold", "not-ignored"],
)
def test_carry_is_seeded_and_listed_as_a_work_item_would_seed_it(
    tmp_path, monkeypatch, ignored, checkout, saved, test_command, expect_in_said, ok
):
    run_dirs = tmp_path / "run"
    monkeypatch.setenv("KRAFT_RUN_DIR", str(run_dirs))
    repo = _repo(tmp_path, {".gitignore": ".testmondata\n"} if ignored else None)
    if checkout is not None:
        write(repo, ".testmondata", checkout)
    if saved is not None:
        write(tmp_path / "scratch", ".testmondata", saved)
        carried.save(
            verify.RunDirs(run_dirs),
            repo,
            tmp_path / "scratch",
            [".testmondata"],
            tmp_path / "scratch-record.json",
        )
    result, said = _verify(_entry(repo, carry=[".testmondata"], test_command=test_command))
    assert expect_in_said in said
    assert result is ok, said


def test_verify_never_saves_a_carried_copy(tmp_path, monkeypatch):
    monkeypatch.setenv("KRAFT_RUN_DIR", str(tmp_path / "run"))
    repo = _repo(tmp_path, {".gitignore": ".testmondata\n"})
    ok, said = _verify(
        _entry(repo, carry=[".testmondata"], test_command="sh -c 'echo db > .testmondata'")
    )
    assert ok, said
    store = carried.store_dir(verify.RunDirs(tmp_path / "run"), repo)
    assert carried.current_generation(store) is None


def test_a_command_written_for_a_shell_is_refused_not_run_as_its_first_word(tmp_path):
    repo = _repo(tmp_path)
    ran = tmp_path / "ran"
    entry = _entry(repo, test_scopes=[{"paths": ["**"], "command": f"touch {ran} && true"}])
    ok, said = _verify(entry)
    assert not ok
    assert "runs without a shell" in said and "sh -c '...'" in said
    assert not ran.exists()


def test_an_areas_setup_runs_before_its_scope(tmp_path):
    repo = _repo(tmp_path, {".gitignore": "web-ready\n"})
    area = {
        "paths": ["web/**"],
        "setup": "touch web-ready",
        "verification": {"test_scopes": [{"paths": ["web/**"], "command": "test -f web-ready"}]},
    }
    ok, said = _verify(_entry(repo, test_command="true", areas={"web": area}))
    assert ok, said


def _targeted(command: str) -> dict:
    """A scope whose full command passes and whose targeted one is `command`."""
    return {"paths": ["**"], "command": "true", "targeted_command": command}


@pytest.mark.parametrize("where", ["repo-scope", "area-scope"])
def test_a_targeted_command_is_rehearsed_against_the_last_commit(tmp_path, where):
    repo = _repo(tmp_path, {"a.txt": "x"})
    out = tmp_path / "OUT"
    scope = _targeted(
        f'sh -c \'cp "$KRAFT_CHANGED_FILES" {out}; echo "$KRAFT_TEST_BASE" > {out}.base\'',
    )
    where_scope = (
        {"test_scopes": [scope]}
        if where == "repo-scope"
        else {
            "areas": {
                "web": {
                    "paths": ["a.txt"],
                    "setup": "true",
                    "verification": {"test_scopes": [scope]},
                }
            }
        }
    )

    ok, said = _verify(_entry(repo, **where_scope))

    assert ok, said
    assert out.read_text() == "a.txt\n"
    assert Path(f"{out}.base").read_text().strip() == git(repo, "rev-parse", "HEAD^1")
    assert "test [" in said and "targeted test [" in said


def test_a_single_commit_repo_skips_the_targeted_command_and_says_so(tmp_path):
    repo = make_repo(tmp_path)

    ok, said = _verify(_entry(repo, test_scopes=[_targeted("false")]))

    assert ok, said
    assert "skipped" in said and "single commit" in said
    assert "FAILED" not in said


def test_a_failing_targeted_command_fails_verify(tmp_path):
    repo = _repo(tmp_path, {"a.txt": "x"})

    ok, said = _verify(_entry(repo, test_scopes=[_targeted("false")]))

    assert not ok
    assert "FAILED" in said


def test_a_step_that_leaves_files_a_commit_would_take_fails(tmp_path):
    """Every work item's `git add -A` would put them in its merge request:
    a new file nobody ignored, or a tracked file the step rewrote."""
    repo = _repo(tmp_path)
    entry = _entry(repo, setup_command="touch build.out", test_command="sh -c 'echo >> calc.py'")
    ok, said = _verify(entry)
    assert not ok
    assert "setup: touch build.out ...\n    passed" in said
    assert "left files every work item would commit: build.out." in said
    assert "left files every work item would commit: calc.py." in said


def test_an_unignored_install_is_not_a_file_a_commit_would_take(tmp_path):
    """A work item's commits leave an untracked virtualenv or `node_modules`
    out (`forge.git.work_product_pathspec`), so verify does not count one
    either; a file written beside it still fails."""
    repo = _repo(tmp_path)
    setup = (
        "mkdir -p .venv/lib .venv/bin node_modules/x && touch .venv/pyvenv.cfg .venv/bin/python "
        "node_modules/.package-lock.json node_modules/x/i.js"
    )
    ok, said = _verify(_entry(repo, setup_command=setup, test_command="true"))
    assert ok, said
    stray = f"{setup} && touch stray.txt"
    ok, said = _verify(_entry(repo, setup_command=stray, test_command="true"))
    assert not ok
    assert "left files every work item would commit: stray.txt." in said


def test_an_unignored_install_is_named_though_it_does_not_fail(tmp_path):
    """Kraft's sweep leaves it out, but the agent commits on its own too,
    and its `git add -A` takes a `.venv` the repo does not ignore: verify
    hid that. An ignored one is not named."""
    repo = _repo(tmp_path)
    setup = (
        "mkdir -p .venv/lib .venv/bin && touch .venv/pyvenv.cfg .venv/bin/python .venv/lib/site.py"
    )
    ok, said = _verify(_entry(repo, setup_command=setup, test_command="true"))
    assert ok, said
    assert "left .venv/, an install the repo does not ignore" in said
    assert "would commit it. Ignore it (.gitignore)" in said
    ignored = _repo(tmp_path, {".gitignore": ".venv/\n"}, name="ignored")
    ok, said = _verify(_entry(ignored, setup_command=setup, test_command="true"))
    assert ok and ".venv" not in said.replace(setup, ""), said


def test_a_uv_lock_the_setup_wrote_is_named_as_a_lockfile_not_a_change(tmp_path):
    """`uv sync` in a repo that commits no `uv.lock` writes one, which Kraft's
    commits leave out: not a failure, and the advice is to commit one."""
    repo = _repo(tmp_path)
    ok, said = _verify(_entry(repo, setup_command="echo v1 > uv.lock", test_command="true"))
    assert ok, said
    assert "left uv.lock, a lockfile the repo does not commit" in said
    assert "Commit one (uv lock)" in said


def test_a_cargo_lock_the_setup_wrote_is_named_with_cargos_advice(tmp_path):
    """Connect proposes `cargo fetch` for a crate, which writes a `Cargo.lock`
    where none is committed, and `--verify` then failed on it."""
    repo = _repo(tmp_path)
    ok, said = _verify(_entry(repo, setup_command="echo v1 > Cargo.lock", test_command="true"))
    assert ok, said
    assert "left Cargo.lock, a lockfile the repo does not commit" in said
    assert "Commit one (cargo generate-lockfile)" in said


def test_a_test_writes_no_bytecode_as_a_work_items_test_does_not(tmp_path):
    """Dispatch runs a test with PYTHONDONTWRITEBYTECODE=1; verify did not,
    and reported `__pycache__/` as files every work item would commit."""
    repo = _repo(tmp_path)
    ok, said = _verify(_entry(repo, test_command="python3 -c 'import calc'"))
    assert ok, said
    assert "__pycache__" not in said


def test_a_step_that_does_not_finish_is_killed_with_its_children(tmp_path):
    repo = _repo(tmp_path)
    pidfile = tmp_path / "child.pid"
    command = f"sh -c 'sleep 60 & echo $! > {pidfile}; wait'"
    ok, said = _verify(_entry(repo, test_command=command), timeout_minutes=0.02)
    assert not ok
    assert "TIMED OUT" in said and "watch mode" in said
    assert _gone(pidfile.read_text().strip()), "the child was left running"


def test_it_rehearses_the_commit_a_work_item_starts_from(tmp_path):
    """origin's default branch: a commit not pushed yet is not in a worktree."""
    origin = _repo(tmp_path, name="origin")
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True)
    (clone / "local-only").write_text("")
    commit_all(clone, "not pushed")
    ok, said = _verify(_entry(clone, test_command="test ! -f local-only"))
    assert ok, said
    assert "a fresh worktree of refs/remotes/origin/main" in said


def test_a_sandboxed_repo_is_rehearsed_on_the_host_only_when_asked(tmp_path):
    repo = _repo(tmp_path)
    entry = _entry(repo, test_command="true", sandbox={"kind": "docker", "image": "x:1"})
    ok, said = _verify(entry)
    assert not ok and "pass --on-host" in said
    ok, said = _verify(entry, on_host=True)
    assert ok, said


def test_an_interrupted_step_is_killed_with_its_children(tmp_path, monkeypatch):
    """Its own session keeps Ctrl-C from reaching it, so `_run` kills it:
    a watch-mode runner interrupted by hand must not outlive verify."""
    pidfile = tmp_path / "child.pid"
    real = verify.subprocess.Popen

    class Interrupted(real):
        def wait(self, timeout=None):
            if timeout is None:
                return super().wait()
            for _ in range(200):  # until the child has said who it is
                if pidfile.exists() and pidfile.read_text().strip():
                    break
                time.sleep(0.01)
            raise KeyboardInterrupt

    monkeypatch.setattr(verify.subprocess, "Popen", Interrupted)
    argv = ["sh", "-c", f"sleep 60 & echo $! > {pidfile}; wait"]
    with pytest.raises(KeyboardInterrupt):
        verify._run(argv, tmp_path, dict(os.environ), tmp_path / "log", 60)
    assert _gone(pidfile.read_text().strip()), "the child was left running"

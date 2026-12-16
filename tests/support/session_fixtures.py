"""Fixtures for a launched session's pieces, loaded for every test through
`tests/conftest.py`'s `pytest_plugins`."""

import contextlib
import os
import signal
import subprocess

import pytest

from support.harness import git


@pytest.fixture
def worktree(repo, tmp_path):
    """A Kraft-shaped linked worktree of the cached `repo` on its own branch, `kraft/item-1`."""
    wt = tmp_path / "wt"
    git(repo, "worktree", "add", "-q", "-b", "kraft/item-1", str(wt))
    return wt


@pytest.fixture
def leader():
    """A `sleep` in a session of its own, as a launch starts one; its group is killed and it
    is reaped when the test ends."""
    proc = subprocess.Popen(["sleep", "30"], start_new_session=True)
    yield proc
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()

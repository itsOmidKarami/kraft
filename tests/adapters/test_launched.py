"""`Launched.turn_end_sync`: the end of a turn of a session that goes on publishes what
it left and forgets nothing of the session."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest
from support.fake_backend import Remote
from support.harness import git

from kraft import ids
from kraft.adapters import subprocess as sp
from kraft.adapters.launched import Launched
from kraft.worker import refstore
from kraft.worker.backends import bwrap, seatbelt

BRANCH = "kraft/item-1"


def _launched(tmp_path, backend, refs) -> Launched:
    return Launched(
        db=None,
        session_id="s1",
        work_item_id="w1",
        proc=None,
        pgid=0,
        run=None,
        backend=backend,
        network=None,
        refs=refs,
        log_path=tmp_path / "log",
        result_path=tmp_path / "result.json",
        reader=None,
        group_kill_grace=0,
        flush_grace=0,
        run_dirs=None,
        node_id="n1",
        hook_point="work",
        files=None,
        cidfile=tmp_path / "cid",
        agent=None,
        runner=None,
        require_result_file=False,
        rate_limit_key=None,
        post_resolve=None,
        stop=threading.Event(),
        watcher=None,
    )


@pytest.mark.parametrize(
    ("backend", "refs", "touched"),
    [
        (True, (SimpleNamespace(branch=BRANCH),), ["collect", "code_out"]),
        (False, (SimpleNamespace(branch=BRANCH),), []),
        (True, (), []),
    ],
    ids=["collects-then-publishes-for-no-session", "no-backend", "no-refs"],
)
async def test_turn_end_sync_collects_then_publishes_without_naming_the_session(
    tmp_path, backend, refs, touched
):
    fake = Remote(tmp_path)
    await _launched(tmp_path, fake if backend else None, refs).turn_end_sync()

    assert fake.touched == touched
    assert fake.code_out_ids == ([None] if touched else [])


@pytest.fixture
def worktree(repo, tmp_path):
    wt = tmp_path / "wt"
    git(repo, "worktree", "add", "-q", "-b", BRANCH, str(wt))
    return wt


@pytest.mark.parametrize("final", [False, True], ids=["turn-keeps-the-mount-record", "final"])
async def test_the_mount_record_of_the_session_outlives_a_turn_sync_only(
    tmp_path, worktree, monkeypatch, final
):
    monkeypatch.setattr(bwrap.sys, "platform", "linux")
    store = refstore.prepare(tmp_path / "run", worktree, BRANCH, session_id="s1")
    launch = _launched(tmp_path, bwrap.OsBackend(), (store,))
    assert refstore._read_meta(store.shadow)["sessions"] == ["s1"]

    if final:
        await sp._sync_refs(None, launch.backend, launch.refs, "w1", "s1")
    else:
        await launch.turn_end_sync()

    assert refstore._read_meta(store.shadow)["sessions"] == ([] if final else ["s1"])


@pytest.mark.parametrize("final", [False, True], ids=["turn", "final"])
async def test_a_live_seatbelt_marker_is_a_problem_only_for_the_final_sync(
    tmp_path, run_dirs, worktree, monkeypatch, final
):
    monkeypatch.setattr(bwrap.sys, "platform", "darwin")
    monkeypatch.setenv("KRAFT_RUN_DIR", str(run_dirs.base))
    markers = seatbelt.markers_dir(bwrap._run_dirs().base)
    markers.mkdir(parents=True, exist_ok=True)
    (markers / ids.qualified("w1", "s1")).touch()
    recorded = []

    async def record(db, branch, work_item_id, session_id, problem):
        recorded.append(problem)

    monkeypatch.setattr(sp, "_record_unsynced", record)
    stores = refstore.prepare_direct(run_dirs.base, worktree, None)
    launch = _launched(tmp_path, bwrap.OsBackend(), stores)

    if final:
        await sp._sync_refs(None, launch.backend, launch.refs, "w1", "s1")
    else:
        await launch.turn_end_sync()

    assert [("outlived it" in p) for p in recorded] == ([True] if final else [])

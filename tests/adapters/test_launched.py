"""`Launched.turn_end_sync`: the end of a turn of a session that goes on publishes what
it left and forgets nothing of the session."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import threading
from dataclasses import asdict
from types import SimpleNamespace

import psutil
import pytest
from support.fake_backend import Remote
from support.worktree import make_item

from kraft import caps, ids, item_paths, store
from kraft.adapters import subprocess as sp
from kraft.adapters.launched import Launched
from kraft.worker import refstore
from kraft.worker.backends import LaunchKey, bwrap, seatbelt

BRANCH = "kraft/item-1"


def _launched(tmp_path, backend, refs, *, pgid=0, start=None, run=None) -> Launched:
    return Launched(
        db=None,
        session_id="s1",
        work_item_id="w1",
        proc=None,
        pgid=pgid,
        key=LaunchKey("w1-s1", pgid, start),
        run=run,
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
        (True, (), ["collect"]),
    ],
    ids=["collects-then-publishes-for-no-session", "no-backend", "no-refs-still-collects"],
)
async def test_turn_end_sync_collects_then_publishes_without_naming_the_session(
    tmp_path, backend, refs, touched
):
    fake = Remote(tmp_path)
    await _launched(tmp_path, fake if backend else None, refs).turn_end_sync()

    assert fake.touched == touched
    assert fake.code_out_ids == ([None] if "code_out" in touched else [])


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


@pytest.mark.parametrize(
    ("how", "alive"),
    [
        ("unsandboxed-running", True),
        ("unsandboxed-killed", False),
        ("sandboxed-asks-the-backend", True),
        ("sandboxed-backend-says-gone", False),
        ("remote", None),
    ],
)
async def test_a_launch_is_alive_by_its_backend_or_else_its_process_group(
    tmp_path, leader, how, alive
):
    start = psutil.Process(leader.pid).create_time()
    fake = Remote(tmp_path)
    fake.session_alive = alive
    launch = _launched(
        tmp_path,
        fake if how.startswith("sandboxed") else None,
        (),
        pgid=leader.pid,
        start=start,
        run=object() if how == "remote" else None,
    )
    if how == "unsandboxed-killed":
        os.killpg(leader.pid, signal.SIGKILL)
        leader.wait()
    if how == "remote":
        with pytest.raises(RuntimeError):
            await launch.alive()
        return

    assert await launch.alive() is alive
    assert fake.touched == (["alive"] if how.startswith("sandboxed") else [])


async def _two_turns(database, tmp_path, *, paused: str | None = None):
    """Rows for the launch's own turn `s1` and later ones; `paused` was stopped by a person."""
    await make_item(database, "/r")
    for sid in ("s1", "s2", "s3"):
        await database.write(
            lambda c, sid=sid: store.create_session(
                c,
                id=sid,
                work_item_id="w1",
                node_id="n1",
                hook_point="work",
                log_path=str(tmp_path / f"{sid}.log"),
                result_path=str(tmp_path / f"{sid}.json"),
            )
        )
    if paused:
        await database.write(lambda c: store.stop_escalation_session(c, "w1", paused))


def _events(database, kind) -> list[dict]:
    rows = database.read(
        lambda c: c.execute(
            "SELECT payload FROM events WHERE work_item_id = 'w1' AND type = ?", (kind,)
        ).fetchall()
    )
    return [json.loads(r["payload"]) for r in rows]


def _tokens_in(database, sid) -> int | None:
    return database.read(
        lambda c: c.execute(
            "SELECT tokens_in FROM worker_sessions WHERE id = ?", (sid,)
        ).fetchone()[0]
    )


_RESULT_LINE = json.dumps({"type": "result", "subtype": "success", "usage": {"input_tokens": 7}})


async def test_a_stop_on_a_later_turn_reads_the_turn_row_not_the_launch_row(database, tmp_path):
    """An open agent's turn 2 has its own row: a Stop writes that row `paused`, so
    `finish_turn` must read it there, and not the launch row, which still reads running."""
    await _two_turns(database, tmp_path, paused="s2")
    launch = _launched(tmp_path, None, ())
    launch.db = database
    (tmp_path / "log").write_text("")

    status = await launch.finish_turn("s2", tmp_path / "log", returncode=0)

    assert status == "paused"


@pytest.mark.parametrize("through", ["teardown", "finish_turn"])
async def test_a_stop_on_a_later_turn_keeps_that_turns_usage_on_its_row(
    database, tmp_path, through
):
    """The usage a stop interrupted is read from that turn's own log and written on its row,
    never the launch's (turn 1's): `teardown` for a turn the supervisor winds down, `finish_turn`
    for one it ends by the log with the agent still open."""
    await _two_turns(database, tmp_path, paused="s2")
    leader = subprocess.Popen(["sleep", "30"], start_new_session=True)  # `teardown` reaps it
    launch = _launched(tmp_path, None, (), pgid=leader.pid, start=None)
    launch.db, launch.proc, launch.reader = database, leader, "claude-stream-json"
    launch.log_path.write_text(_RESULT_LINE.replace("7", "3") + "\n")  # turn 1's own log
    turn_log = tmp_path / "s2.log"
    turn_log.write_text(_RESULT_LINE + "\n")

    try:
        if through == "teardown":
            await launch.teardown(cancelled=False, turn_sid="s2", turn_log=turn_log)
        else:
            assert await launch.finish_turn("s2", turn_log, returncode=0) == "paused"
    finally:
        with contextlib.suppress(OSError):
            os.killpg(leader.pid, signal.SIGKILL)
        leader.wait()

    assert (_tokens_in(database, "s2"), _tokens_in(database, "s1")) == (7, None)


async def test_a_turn_that_left_a_job_running_fails_on_its_own_row(database, tmp_path, run_dirs):
    """`fail_abandoned_jobs` names the turn's row, not the launch's."""
    await _two_turns(database, tmp_path)
    launch = _launched(tmp_path, None, ())
    launch.db, launch.reader, launch.run_dirs = database, "claude-stream-json", run_dirs
    launch.files = item_paths.session_files(run_dirs, "w1", "s1")
    launch.require_result_file = True
    launch.result_path.write_text('{"status": "done"}')
    call = {
        "type": "assistant",
        "message": {
            "content": [
                {
                    "type": "tool_use",
                    "id": "tu1",
                    "name": "Bash",
                    "input": {"command": "sleep 600", "run_in_background": True},
                }
            ]
        },
    }
    log = tmp_path / "s2.log"
    log.write_text(json.dumps(call) + "\n" + _RESULT_LINE + "\n")

    status = await launch.finish_turn("s2", log, returncode=0)

    assert status == "failed"
    assert [e["session_id"] for e in _events(database, "background_jobs_abandoned")] == ["s2"]


@pytest.mark.parametrize("armed_by", ["the-supervisor", "the-remote-run"])
async def test_a_time_cap_is_one_turns_and_names_its_row(database, tmp_path, run_dirs, armed_by):
    """The cap that stopped a turn is on that turn's row and event, and the next turn, which a
    person's Stop pauses, starts clear of it: neither the launch's flags nor a remote run's
    standing cap carry over."""
    await _two_turns(database, tmp_path)
    launch = _launched(tmp_path, None, ())
    launch.db, launch.run_dirs = database, run_dirs
    hit = caps.Hit("work", "time_cap_minutes", 5, 0.0)
    if armed_by == "the-supervisor":
        launch.capped, launch.hit = True, hit
    else:
        launch.run = SimpleNamespace(capped=asdict(hit))
    log = tmp_path / "s2.log"
    log.write_text("")

    assert await launch.finish_turn("s2", log, returncode=0) == caps.TIME_CAPPED
    assert [e["session_id"] for e in _events(database, "time_cap_reached")] == ["s2"]
    assert database.read(lambda c: store.session_status(c, "s2", work_item_id="w1")) == "capped_out"

    await database.write(lambda c: store.stop_escalation_session(c, "w1", "s3"))
    log3 = tmp_path / "s3.log"
    log3.write_text("")
    assert await launch.finish_turn("s3", log3, returncode=0) == "paused"

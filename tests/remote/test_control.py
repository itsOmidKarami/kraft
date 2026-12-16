"""The worker's end of a driver's control channel: two pipes that never block its loop."""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import time

import pytest
from support.local_worker import bare_env, open_fds

from kraft.remote.local_jobs import LocalJobs

#: A stand-in driver: its two descriptors come from the environment, as the real driver's do.
_FDS = "IN=${KRAFT_CONTROL_FDS%,*}; OUT=${KRAFT_CONTROL_FDS#*,}; "


async def _until(predicate, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.01)
    return False


def _spawn(tmp_path, script):
    jobs = LocalJobs(tmp_path / "state")
    log = tmp_path / "session.log"
    log.write_bytes(b"")
    spawned = jobs.spawn(
        "w/s",
        ["/bin/sh", "-c", _FDS + script],
        cwd=str(tmp_path),
        env=bare_env(),
        log_path=str(log),
        control=True,
    )
    assert spawned.control
    return jobs, jobs.control("w/s"), spawned


async def test_spawn_control_hands_the_child_two_working_pipes(tmp_path):
    before = open_fds()
    jobs, control, spawned = _spawn(tmp_path, 'read x <&$IN; echo "$x" >&$OUT')
    got: list = []
    control.attach(asyncio.get_running_loop(), lambda seq, body: got.append((seq, body)))
    assert control.send({"t": "ping"}) == (True, None)
    assert await _until(lambda: got)
    assert got == [(1, {"t": "ping"})]
    # Only the worker's two ends are left open here: the child's copies live in the child.
    assert open_fds() == before + 2
    # The child exits, and with no parent copy of its write end, the worker sees EOF.
    assert await _until(lambda: not control.alive)
    assert control.send({"t": "late"}) == (False, "closed")
    assert await _until(lambda: jobs.reap() == ["w/s"])
    assert open_fds() == before
    assert spawned.pid > 0


@pytest.mark.timeout(20)
async def test_a_stuck_driver_never_blocks_the_loop(tmp_path):
    jobs, control, spawned = _spawn(tmp_path, "sleep 30")
    ticks = 0

    async def tick():
        nonlocal ticks
        while True:
            ticks += 1
            await asyncio.sleep(0.005)

    ticker = asyncio.create_task(tick())
    try:
        control.attach(asyncio.get_running_loop(), lambda seq, body: None)
        answers = []
        for _ in range(10):  # 5 MiB toward a driver that never reads
            answers.append(control.send({"t": "message", "text": "x" * (1 << 19)}))
            await asyncio.sleep(0)
        assert answers[0] == (True, None)
        assert (False, "backlog") in answers
        seen = ticks
        await asyncio.sleep(0.05)
        assert ticks > seen
        # Once the driver goes, the queued frames are dropped, not retried.
        os.killpg(spawned.pid, signal.SIGKILL)
        assert await _until(lambda: not control.alive)
        assert control.send({"t": "x"}) == (False, "closed")
    finally:
        ticker.cancel()
        with contextlib.suppress(OSError):  # already killed, and a zombie refuses a second one
            os.killpg(spawned.pid, signal.SIGKILL)
        assert await _until(lambda: jobs.reap() == ["w/s"])


@pytest.mark.parametrize(
    "script, frames",
    [
        pytest.param(
            "head -c 1100000 /dev/zero | tr '\\0' x >&$OUT; sleep 30",
            [(1, {"t": "gone", "why": "line over 1 MiB"})],
            id="a-line-over-1-MiB-ends-the-channel",
        ),
        pytest.param(
            'echo \'{"t":"turn_end","turn":1}\' >&$OUT',
            [(1, {"t": "turn_end", "turn": 1})],
            id="the-last-frame-is-drained-when-the-job-is-reaped",
        ),
    ],
)
async def test_control_reader_caps_the_line_and_drains_on_close(tmp_path, script, frames):
    jobs, control, spawned = _spawn(tmp_path, script)
    got: list = []
    control.attach(asyncio.get_running_loop(), lambda seq, body: got.append((seq, body)))
    if "sleep" in script:
        assert await _until(lambda: got)
        assert not control.alive  # the driver saw EOF on its in-pipe
        assert control.send({"t": "x"}) == (False, "closed")
        with contextlib.suppress(OSError):
            os.killpg(spawned.pid, signal.SIGKILL)
    jobs._children["w/s"].wait()  # blocks the loop on purpose: no reader callback has run
    assert await _until(lambda: jobs.reap() == ["w/s"])
    assert got == frames

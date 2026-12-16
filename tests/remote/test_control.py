"""The worker's end of a driver's control channel: two pipes that never block its loop."""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import time

import pytest
from support.local_worker import bare_env, driver_argv, open_fds

from kraft.remote import control as control_mod
from kraft.remote.control import Control
from kraft.remote.local_jobs import LocalJobs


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
        driver_argv(script),
        cwd=str(tmp_path),
        env=bare_env(),
        log_path=str(log),
        control=True,
    )
    assert spawned.control
    return jobs, jobs.control("w/s"), spawned


async def test_spawn_control_hands_the_child_two_working_pipes(tmp_path):
    before = open_fds()
    jobs, control, spawned = _spawn(tmp_path, 'read x <&$IN; say "$x"')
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
            'say \'{"t":"turn_end","turn":1}\'',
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


async def test_a_wakeup_takes_one_bounded_read_and_close_drains_the_rest(monkeypatch):
    monkeypatch.setattr(control_mod, "_READ", 16)
    out_r, out_w = os.pipe()
    in_r, in_w = os.pipe()
    control = Control(in_w, out_r)
    got: list = []
    control.attach(asyncio.get_running_loop(), lambda seq, body: got.append(seq))
    try:
        os.write(out_w, b'{"a":1}\n' * 4)  # 32 bytes: two reads of 16
        control._readable()  # no await since attach: the loop has not called it
        assert got == [1, 2]  # a loop here would have taken all four
        control._readable()
        assert got == [1, 2, 3, 4]
        os.write(out_w, b'{"a":1}\n' * 3)
        control.close()  # the one drain that does loop
        assert got == [1, 2, 3, 4, 5, 6, 7]
    finally:
        control.close()
        os.close(out_w)
        os.close(in_r)


async def test_a_partial_line_at_eof_is_counted_as_dropped(tmp_path):
    jobs, control, _ = _spawn(tmp_path, "printf '{\"t\":' >&$OUT")
    control.attach(asyncio.get_running_loop(), lambda seq, body: None)
    assert await _until(lambda: not control.alive)
    assert control.drops == 1
    assert await _until(lambda: jobs.reap() == ["w/s"])


async def test_closing_leaves_no_writer_registered_on_the_closed_descriptor(tmp_path):
    jobs, control, spawned = _spawn(tmp_path, "sleep 30")
    loop = asyncio.get_running_loop()
    control.attach(loop, lambda seq, body: None)
    fd = control._in_w
    try:
        assert control.send({"t": "message", "text": "x" * (1 << 19)}) == (True, None)
        assert fd in loop._selector.get_map()  # the driver reads nothing: a writer waits
        control.close()
        assert fd not in loop._selector.get_map()  # or it would fire on whatever reuses the fd
    finally:
        os.killpg(spawned.pid, signal.SIGKILL)
        assert await _until(lambda: jobs.reap() == ["w/s"])

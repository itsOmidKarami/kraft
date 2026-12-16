"""The server's link to the local worker, against an in-process worker."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import threading
import time

import psutil
import pytest
from support.local_worker import (
    RunningWorker,
    bare_env,
    driver_argv,
    kill_group,
    open_driver_argv,
)
from support.remote import until

from kraft.adapters import subprocess as sp
from kraft.remote import local_link, local_serve, protocol
from kraft.remote.local_jobs import LocalJobs
from kraft.remote.local_link import DirectLink, LocalLink, LocalProc


@pytest.fixture(autouse=True)
def _quick_worker_restarts(monkeypatch):
    monkeypatch.setattr(local_link, "_START_EVERY_S", 0.1)


def _gone(pid: int) -> bool:
    return not psutil.pid_exists(pid) or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE


def _until_zombie(pid, timeout=5.0):
    deadline = time.monotonic() + timeout
    while psutil.Process(pid).status() != psutil.STATUS_ZOMBIE:
        assert time.monotonic() < deadline, "the child never exited"
        time.sleep(0.01)


async def _until(predicate, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.02)
    return False


class _Rig:
    """A link whose `start_worker` starts an in-process worker after `delay` seconds."""

    def __init__(self, run_base, delay=0.0):
        self.run_base, self.delay, self.workers, self.starts = run_base, delay, [], 0
        self.link = LocalLink(
            run_base, kraft_version="2.3.0", start_worker=self.start, retry_s=0.05
        )
        self.task = None

    def start(self):
        self.starts += 1

        async def later():
            await asyncio.sleep(self.delay)
            worker = RunningWorker(self.run_base, idle_exit_s=60)
            self.workers.append(worker)

        asyncio.get_running_loop().create_task(later())

    async def __aenter__(self):
        self.task = asyncio.create_task(self.link.run())
        return self

    async def __aexit__(self, *exc):
        self.task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await self.task
        for worker in self.workers:
            await worker.close()


@pytest.mark.parametrize(
    "exit_file, code",
    [("0", 0), ("3", 3), (None, -9), ("²", -9)],
    ids=["clean", "failed", "wrapper-killed", "planted-garbage"],
)
def test_proc_poll(tmp_path, exit_file, code):
    exit_path = tmp_path / "result.exit"
    if exit_file is not None:
        exit_path.write_text(exit_file)
    proc = LocalProc(2_000_000_000, None, exit_path)
    assert proc.returncode is None
    assert proc.poll() == code
    exit_path.write_text("7")
    assert proc.poll() == code and proc.returncode == code  # cached once the process is gone


def test_proc_poll_reaps_a_leader_that_dies_during_the_check(tmp_path, monkeypatch):
    """Kraft-e0bg7: the leader exits between the reap and the liveness check (a SIGTERM
    landing). A code cached without a reap leaves a zombie in the group, which Linux counts
    as a member, so `_kill_group` paid its whole grace."""
    child = subprocess.Popen(["sleep", "30"], start_new_session=True)
    real = local_link.identity_ok
    first = [True]

    def dies_now(pid, start):
        if first[0]:
            first[0] = False
            child.kill()
            _until_zombie(pid)
        return real(pid, start)

    monkeypatch.setattr(local_link, "identity_ok", dies_now)
    proc = LocalProc(
        child.pid, psutil.Process(child.pid).create_time(), tmp_path / "x.exit", reap=child.poll
    )
    try:
        assert proc.poll() == -9
        assert child.returncode is not None  # reaped: no zombie left in the group
    finally:
        child.kill()
        child.wait()


def test_proc_poll_alive_without_a_start_time(tmp_path):
    assert LocalProc(os.getpid(), None, tmp_path / "x.exit").poll() is None


async def test_spawn_waits_for_the_worker_and_says_so_once(tmp_path):
    log = tmp_path / "log"
    log.write_bytes(b"")
    heard = []

    async def hear(text):
        heard.append(text)

    async with _Rig(tmp_path / "run", delay=0.3) as rig:
        proc = await asyncio.wait_for(
            rig.link.spawn(
                "w/s",
                ["sleep", "30"],
                cwd=str(tmp_path),
                env=bare_env(),
                log_path=log,
                exit_path=tmp_path / "x.exit",
                on_wait=hear,
            ),
            10,
        )
        try:
            assert heard == ["waiting for local"]
            assert psutil.Process(proc.pid).ppid() == os.getpid()
            assert rig.link.peer_version == "2.3.0"
        finally:
            kill_group(proc.pid)


async def test_cancel_while_waiting_starts_nothing(tmp_path):
    link = LocalLink(tmp_path / "run", kraft_version="2.3.0", start_worker=lambda: None)
    task = asyncio.create_task(
        link.spawn(
            "w/s",
            ["sleep", "30"],
            cwd=str(tmp_path),
            env=bare_env(),
            log_path=tmp_path / "log",
            exit_path=tmp_path / "x.exit",
        )
    )
    await asyncio.sleep(0.1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not (tmp_path / "log").exists()


async def test_cancel_after_the_spawn_frame_stops_what_the_worker_started(tmp_path, monkeypatch):
    real, started = local_serve._Worker._frame, []

    async def slow(self, t, frame):
        if frame.get("t") == "spawn":
            await asyncio.sleep(1.0)  # the answer is late; the session starts, then the stop comes
        await real(self, t, frame)
        if frame.get("t") == "spawn":
            started.append(self.jobs._children[frame["id"]].pid)

    monkeypatch.setattr(local_serve._Worker, "_frame", slow)
    log = tmp_path / "log"
    log.write_bytes(b"")
    async with _Rig(tmp_path / "run") as rig:
        await asyncio.wait_for(rig.link.wait_connected(), 10)
        task = asyncio.create_task(
            rig.link.spawn(
                "w/s",
                ["sleep", "30"],
                cwd=str(tmp_path),
                env=bare_env(),
                log_path=log,
                exit_path=tmp_path / "x.exit",
            )
        )
        await asyncio.sleep(0.2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 5)
        assert await _until(lambda: started, 4), "the worker never started the session"
        assert await _until(lambda: _gone(started[0]), 3)
        assert _worker_idle(rig)


def _worker_idle(rig) -> bool:
    return not list((local_serve.state_dir(rig.run_base) / "jobs").glob("*.json"))


@pytest.mark.parametrize(
    "drops, stops_answered",
    [(1, True), (99, True), (1, False)],
    ids=["resent-once-the-stop-is-answered", "gives-up-after-three", "stop-unanswered"],
)
async def test_a_dropped_answer_stops_the_session_after_reconnecting(
    tmp_path, monkeypatch, drops, stops_answered
):
    real, spawns, started, workers = local_serve._Worker._frame, [], [], []
    monkeypatch.setattr(local_link, "_STOP_ANSWER_S", 0.5)

    async def drop(self, t, frame):
        workers.append(self)
        if frame.get("t") == "spawn":
            spawns.append(frame["id"])
            if len(spawns) <= drops:
                started.append(self._spawn(frame["id"], frame)["pid"])  # no answer comes
                raise protocol.Closed("dropped")
        if frame.get("t") == "stop" and not stops_answered:
            return
        await real(self, t, frame)

    monkeypatch.setattr(local_serve._Worker, "_frame", drop)
    log = tmp_path / "log"
    log.write_bytes(b"")
    async with _Rig(tmp_path / "run") as rig:
        await asyncio.wait_for(rig.link.wait_connected(), 10)
        spawn = rig.link.spawn(
            "w/s",
            ["sleep", "30"],
            cwd=str(tmp_path),
            env=bare_env(),
            log_path=log,
            exit_path=tmp_path / "x.exit",
        )
        try:
            if drops == 1 and stops_answered:
                proc = await asyncio.wait_for(spawn, 15)
                assert len(spawns) == 2
                assert _gone(started[0]) and proc.pid != started[0]  # one session, not two
            else:
                with pytest.raises(OSError, match="went away"):
                    await asyncio.wait_for(spawn, 15)
                assert len(spawns) == (3 if stops_answered else 1)
                if stops_answered:
                    assert await _until(lambda: _worker_idle(rig), 5)
        finally:
            for pid in [*started, *(c.pid for c in workers[0].jobs._children.values())]:
                if not _gone(pid):
                    kill_group(pid)


async def test_link_reconnects_after_the_worker_dies(tmp_path):
    log = tmp_path / "log"
    log.write_bytes(b"")
    async with _Rig(tmp_path / "run") as rig:
        await asyncio.wait_for(rig.link.wait_connected(), 10)
        proc = await rig.link.spawn(
            "w/s",
            ["sleep", "30"],
            cwd=str(tmp_path),
            env=bare_env(),
            log_path=log,
            exit_path=tmp_path / "x.exit",
        )
        try:
            await rig.workers[0].close()  # the worker is gone, the session runs on
            assert await _until(lambda: not rig.link.connected, 5)
            assert await _until(lambda: len(rig.workers) == 2 and rig.link.connected, 10)
            held = await rig.link.hold([("w/s", proc.pid, proc.pid_start_time)])
            assert held == {"w/s": True}
        finally:
            kill_group(proc.pid)


async def test_hold_falls_back_to_identity_when_no_worker_comes(tmp_path):
    link = LocalLink(tmp_path / "run", kraft_version="2.3.0", start_worker=lambda: None)
    mine = psutil.Process(os.getpid()).create_time()
    held = await link.hold(
        [("w/live", os.getpid(), mine), ("w/dead", 2_000_000_000, 1.0)], timeout=0.2
    )
    assert held == {"w/live": True, "w/dead": False}


def test_install_and_current():
    link = LocalLink("/nowhere", kraft_version="2.3.0")
    local_link.install(link)
    try:
        assert local_link.current() is link
    finally:
        local_link.install(None)
    assert local_link.current() is None


class _Launches:
    """`subprocess.Popen` as `_start_worker` calls it: each argv kept, and what `systemd-run`
    exits with."""

    def __init__(self, systemd_run_exits: int | None) -> None:
        self.argvs, self.systemd_run_exits = [], systemd_run_exits
        self.fell_back = threading.Event()

    def __call__(self, argv, **kwargs):
        self.argvs.append(list(argv))
        assert kwargs["start_new_session"] is True
        if len(self.argvs) > 1:
            self.fell_back.set()
        exits = self.systemd_run_exits if argv[0] == "systemd-run" else None

        class Process:
            def wait(self, timeout=None):
                if exits is None:
                    raise subprocess.TimeoutExpired(argv, timeout)
                return exits

        return Process()


@pytest.mark.parametrize(
    ("systemd", "exits", "starts"),
    [
        (True, None, ["systemd-run"]),
        (True, 1, ["systemd-run", "worker"]),
        (False, None, ["worker"]),
    ],
    ids=["service-linux", "systemd-run-fails", "detached"],
)
def test_start_worker_goes_out_of_the_units_cgroup_under_systemd(
    tmp_path, monkeypatch, systemd, exits, starts
):
    launches = _Launches(exits)
    monkeypatch.setattr(local_link.subprocess, "Popen", launches)
    monkeypatch.setattr(local_link, "_under_systemd", lambda: systemd)
    monkeypatch.setattr(local_link, "_SYSTEMD_RUN_S", 0.05)
    monkeypatch.setenv("KRAFT_HOME", "/home/k")

    local_link._start_worker(tmp_path / "run", "2.3.0-abcd1234")
    if exits:
        assert launches.fell_back.wait(2)

    first = launches.argvs[0]
    assert [
        ("systemd-run" if a[0] == "systemd-run" else "worker") for a in launches.argvs
    ] == starts
    worker = launches.argvs[-1]
    assert worker[-6:] == [
        "worker",
        "local",
        "--run-dir",
        str(tmp_path / "run"),
        "--install",
        "2.3.0-abcd1234",
    ]
    if systemd:
        assert first[:5] == ["systemd-run", "--user", "--scope", "--collect", "--quiet"]
        assert "--setenv=KRAFT_HOME=/home/k" in first
        assert first[-len(worker) :] == worker


def test_a_local_limit_hands_out_that_many_slots_and_takes_one_back_on_release():
    row = local_link._Row()
    row.capacity = 1
    assert row.take("w/a") and row.take("w/a")  # holding one already is a success
    assert not row.take("w/b") and not row.free()
    row.release("w/a")
    assert row.take("w/b")
    row.release("w/missing")  # not held: nothing happens
    assert row.snapshot_row(0)["capacity"] == 1


def test_no_limit_takes_any_number_and_an_adopted_session_counts_past_the_limit():
    row = local_link._Row()
    assert all(row.take(f"w/{i}") for i in range(20)) and row.snapshot_row(0)["capacity"] is None
    row.capacity = 1
    row.adopt("w/adopted")
    row.adopt("w/also")
    assert not row.free() and not row.take("w/new")


async def test_a_session_waiting_for_a_slot_says_so_once_and_takes_it_when_one_frees():
    row = local_link._Row()
    row.capacity = 1
    row.take("w/a")
    said = []

    async def on_wait(text):
        said.append(text)

    waiter = asyncio.create_task(row.take_waiting("w/b", on_wait, poll_s=0.01))
    await asyncio.sleep(0.1)
    assert said == ["waiting for local (1 of 1 running)"] and not waiter.done()
    row.release("w/a")
    assert await asyncio.wait_for(waiter, 1) >= 0.05
    assert not row.free()
    cancelled = asyncio.create_task(row.take_waiting("w/c", None, poll_s=0.01))
    await asyncio.sleep(0.05)
    cancelled.cancel()
    await asyncio.gather(cancelled, return_exceptions=True)
    row.release("w/b")
    assert row.free()  # the cancelled wait took nothing


async def test_a_disabled_local_worker_takes_no_session_and_one_waits_saying_so_until_enabled():
    row = local_link._Row()
    row.enabled = False
    assert not row.free() and not row.take("w/a")
    assert row.snapshot_row(0)["enabled"] is False
    said = []

    async def on_wait(text):
        said.append(text)

    waiter = asyncio.create_task(row.take_waiting("w/a", on_wait, poll_s=0.01))
    await asyncio.sleep(0.1)
    assert said == ["waiting for local (disabled)"] and not waiter.done()
    row.enabled = True
    await asyncio.wait_for(waiter, 1)
    assert row._held == {"w/a"}


async def test_a_concurrency_group_runs_one_scope_at_a_time_whatever_the_capacity():
    row = local_link._Row()  # no capacity limit: only the group holds anything back
    assert row.take("w1/a", "heavy") and row.take("w1/a", "heavy")  # holding it is a success
    assert not row.take("w2/b", "heavy")
    assert row.take("w2/c", "light") and row.take("w2/d")  # another group, or none, runs beside
    said = []

    async def on_wait(text):
        said.append(text)

    waiter = asyncio.create_task(row.take_waiting("w2/b", on_wait, poll_s=0.01, group="heavy"))
    while not said:
        await asyncio.sleep(0.01)
    assert said == ["waiting for test group heavy: w1 is running it"] and not waiter.done()
    row.release("w1/a")
    await asyncio.wait_for(waiter, 1)
    row.release("w2/b")
    row.adopt("w3/kept", "heavy")  # a session running before a restart holds its group again
    assert not row.take("w4/new", "heavy")
    row.release("w3/kept")
    assert row.take("w4/new", "heavy")


@pytest.mark.parametrize(
    ("hold", "group"),
    [
        pytest.param(
            lambda row: (setattr(row, "capacity", 1), row.take("w1/a")), None, id="capacity-full"
        ),
        pytest.param(lambda row: row.take("w1/a", "heavy"), "heavy", id="group-held"),
    ],
)
async def test_a_waiting_take_stands_down_when_abandoned(hold, group):
    row = local_link._Row()
    hold(row)
    gone = {"now": False}
    waiter = asyncio.create_task(
        row.take_waiting("w2/b", None, poll_s=0.01, group=group, abandon=lambda: gone["now"])
    )
    await asyncio.sleep(0.1)
    assert not waiter.done()  # still waiting while the item is not paused
    gone["now"] = True
    row.release("w1/a")  # the slot frees in the same step the item is paused: no await between
    with pytest.raises(protocol.StepAbandoned):
        await asyncio.wait_for(waiter, 1)
    assert row._held == set() and row._groups == {}  # it took nothing


#: A stand-in driver that says hello, then one `turn_end` for each file `go<n>` that appears.
_TURNS = (
    'say \'{"t":"hello","v":1}\'; '
    "for n in 1 2; do while [ ! -f go$n ]; do sleep 0.05; done; "
    'say "{\\"t\\":\\"turn_end\\",\\"turn\\":$n}"; touch said$n; done; sleep 30'
)


async def _cut(link):
    """Cut `link` from its worker, and keep it from finding the worker again until `_mend`."""
    link.install, link._installed = "nowhere", link.install
    await link._t.close()
    assert await _until(lambda: not link.connected)


async def _mend(link):
    link.install = link._installed
    assert await _until(lambda: link.connected, 10)


@pytest.fixture(params=["direct", "local"])
async def driver_link(request, tmp_path):
    """`(link, cut, mend, seqs)`: a connected link, how to cut it from the worker and join it
    again, and the `seq`s a subscriber sees across the cut. A `DirectLink` has no connection:
    it is marked down and up, and its frames are not lost."""
    if request.param == "direct":

        async def down(link):
            link.set_connected(False)

        async def up(link):
            link.set_connected(True)

        yield DirectLink(LocalJobs(tmp_path / "state")), down, up, [1, 2, 3]
        return
    async with _Rig(tmp_path / "run") as rig:
        await asyncio.wait_for(rig.link.wait_connected(), 10)
        yield rig.link, _cut, _mend, [1, 3]


async def _driver(link, tmp_path, script):
    log = tmp_path / "log"
    log.write_bytes(b"")
    return await link.spawn(
        "w/s",
        driver_argv(script),
        cwd=str(tmp_path),
        env=bare_env(),
        log_path=log,
        exit_path=tmp_path / "x.exit",
        control=True,
    )


async def test_subscribe_survives_a_reconnect_and_sees_a_gap(driver_link, tmp_path):
    link, cut, mend, seqs = driver_link
    sub = link.subscribe("w/s")  # before `spawn`, or `hello` can be missed
    proc = await _driver(link, tmp_path, _TURNS)
    seen = []
    try:
        assert proc.control
        seen.append((await asyncio.wait_for(anext(sub), 5))["seq"])
        await cut(link)
        (tmp_path / "go1").touch()  # frame 2 is written while no server is connected
        assert await _until((tmp_path / "said1").exists)
        await asyncio.sleep(0.2)
        await mend(link)
        (tmp_path / "go2").touch()
        while seen[-1] != 3:
            seen.append((await asyncio.wait_for(anext(sub), 5))["seq"])
        assert seen == seqs
    finally:
        await sub.aclose()
        kill_group(proc.pid)


async def test_send_after_disconnect_raises_closed(driver_link, tmp_path):
    link, cut, mend, _ = driver_link
    proc = await _driver(link, tmp_path, 'say \'{"t":"hello","v":1}\'; sleep 30')
    try:
        assert link.has_control("w/s")
        assert await link.send("w/s", {"t": "message"}) == (True, None)
        await cut(link)
        assert not link.has_control("w/s")  # unknown until the next `hold`
        with pytest.raises(protocol.Closed):
            await link.send("w/s", {"t": "message"})
        await mend(link)
        assert not link.has_control("w/s")
        assert await link.hold([("w/s", proc.pid, proc.pid_start_time)]) == {"w/s": True}
        assert link.has_control("w/s")
    finally:
        kill_group(proc.pid)


async def test_a_released_session_is_forgotten_and_an_empty_subscription_list_goes(
    driver_link, tmp_path
):
    link, *_ = driver_link
    sub = link.subscribe("w/s")
    proc = await _driver(link, tmp_path, "sleep 30")
    try:
        assert link.has_control("w/s")
        link.release("w/s")
        assert not link.has_control("w/s") and "w/s" not in link._control
        other = link.subscribe("w/s")
        await sub.aclose()
        assert "w/s" in link._subscriptions  # another subscriber is still listening
        await other.aclose()
        assert "w/s" not in link._subscriptions
    finally:
        kill_group(proc.pid)


async def test_releasing_a_slot_keeps_the_control_an_open_agent_still_has(driver_link, tmp_path):
    link, *_ = driver_link
    proc = await _driver(link, tmp_path, "sleep 30")
    try:
        assert link.take("w/s") and link._held == {"w/s"}
        link.release_slot("w/s")
        assert link._held == set() and link.has_control("w/s")
        link.forget("w/s")
        assert not link.has_control("w/s")
    finally:
        kill_group(proc.pid)


@pytest.mark.parametrize("ends", ["close", "exit"])
async def test_the_stand_in_open_driver_runs_a_turn_into_its_own_log_and_then_ends(
    driver_link, tmp_path, ends
):
    link, *_ = driver_link
    sub = link.subscribe("w/s")
    log = tmp_path / "launch.log"
    log.write_bytes(b"")
    script = [{"lines": [{"type": "assistant"}], **({"exit": 3} if ends == "exit" else {})}]
    proc = await link.spawn(
        "w/s",
        sp._wrap_with_exit_file(open_driver_argv(script), tmp_path / "x.exit"),
        cwd=str(tmp_path),
        env={**bare_env(), "KRAFT_RESULT_PATH": str(tmp_path / "result.json")},
        log_path=log,
        exit_path=tmp_path / "x.exit",
        control=True,
    )

    async def frames_until(kind):
        seen = []
        while not seen or seen[-1]["t"] != kind:
            seen.append((await asyncio.wait_for(anext(sub), 5))["body"])
        return seen

    try:
        assert (await frames_until("hello"))[-1]["v"] == 1
        turn_log = tmp_path / "turn1.log"
        assert await link.send("w/s", {"t": "message", "turn": 1, "log": str(turn_log)}) == (
            True,
            None,
        )
        end = (await frames_until("turn_end"))[-1]
        assert (end["turn"], end["stop"], end["code"]) == (1, "end_turn", 0)
        kinds = [json.loads(x).get("type") for x in turn_log.read_text().splitlines()]
        assert kinds == ["system", "assistant", "result"]  # its own log, session line first
        assert log.read_text() == ""  # the launch's log took none of it
        if ends == "close":
            await link.send("w/s", {"t": "close"})
            assert {"t": "gone", "why": "close"} in await frames_until("gone")
        await until(lambda: proc.poll() is not None)
        assert proc.poll() == (3 if ends == "exit" else 0)
    finally:
        await sub.aclose()
        kill_group(proc.pid)


async def test_a_full_subscriber_queue_drops_the_new_frame_and_keeps_the_old(tmp_path):
    link = DirectLink(LocalJobs(tmp_path / "state"))
    sub = link.subscribe("w/s")
    for seq in range(1, local_link._SUBSCRIBER_QUEUE + 3):
        link._deliver("w/s", {"t": "out", "seq": seq})
    kept = [(await anext(sub))["seq"] for _ in range(local_link._SUBSCRIBER_QUEUE)]
    assert kept == list(range(1, local_link._SUBSCRIBER_QUEUE + 1))  # 1025 and 1026 never arrived
    await sub.aclose()
    assert [f async for f in sub] == []


class _Wire:
    """The server's end of a worker connection that never answers by itself."""

    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send(self, frame):
        self.sent.append(frame)


async def test_a_late_answer_to_a_send_that_timed_out_is_dropped(tmp_path):
    link = LocalLink(tmp_path, kraft_version="2.3.0", start_worker=lambda: None)
    link._t = _Wire()
    assert await link.send("w/s", {"n": 1}, timeout=0.01) == (False, "timeout")
    second = asyncio.create_task(link.send("w/s", {"n": 2}, timeout=1))
    await until(lambda: len(link._t.sent) == 2, 1)
    first_seq, second_seq = (f["seq"] for f in link._t.sent)
    assert first_seq != second_seq
    await link._on_frame({"t": "sent", "id": "w/s", "seq": first_seq, "ok": False, "why": "x"})
    await asyncio.sleep(0)
    assert not second.done()  # the late answer was not taken for this send's
    await link._on_frame({"t": "sent", "id": "w/s", "seq": second_seq, "ok": True, "why": None})
    assert await second == (True, None)
    assert not link._pending

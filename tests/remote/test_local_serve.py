"""The local worker process: its socket, and what it does with a frame."""

from __future__ import annotations

import asyncio
import os

import psutil
import pytest
from support.local_worker import (
    INSTALL,
    Inbox,
    RunningWorker,
    connect,
    driver_argv,
    kill_group,
    request,
)
from support.remote import until

from kraft.remote import local_serve
from kraft.remote.local_jobs import LocalJobs


def _spawn(key, argv, cwd, log, **extra):
    return {
        "t": "spawn",
        "id": key,
        "argv": argv,
        "cwd": str(cwd),
        "env": {"PATH": os.environ["PATH"]},
        "log_path": str(log),
        **extra,
    }


@pytest.fixture
async def worker(tmp_path):
    w = RunningWorker(tmp_path / "run", idle_exit_s=60)
    await w.ready()
    t = await connect(tmp_path / "run")
    yield w, t
    await t.close()
    await w.close()


async def test_spawn_frame_starts_the_session_as_the_workers_child(worker, tmp_path):
    _, t = worker
    log = tmp_path / "log"
    log.write_bytes(b"")
    got = await request(t, _spawn("w/s", ["sleep", "30"], tmp_path, log), answer="spawned")
    try:
        assert psutil.Process(got["pid"]).ppid() == os.getpid()
        assert got["pid_start_time"] == pytest.approx(psutil.Process(got["pid"]).create_time())
        assert os.getpgid(got["pid"]) == got["pid"]
    finally:
        kill_group(got["pid"])


@pytest.mark.parametrize("known", [True, False], ids=["own-job", "unknown-dead-pid"])
async def test_hold_frame(worker, tmp_path, known):
    _, t = worker
    log = tmp_path / "log"
    log.write_bytes(b"")
    pid, start = 2_000_000_000, 1.0
    if known:
        got = await request(t, _spawn("w/s", ["sleep", "30"], tmp_path, log), answer="spawned")
        pid, start = got["pid"], got["pid_start_time"]
    try:
        held = await request(
            t, {"t": "hold", "id": "w/s", "pid": pid, "pid_start_time": start}, answer="held"
        )
        assert held["running"] is known
    finally:
        if known:
            kill_group(pid)


@pytest.mark.parametrize(
    "cwd_is, missing",
    [("absent", "working directory"), ("a-file", None)],
    ids=["missing-working-directory", "cwd-is-a-file"],
)
async def test_refused_frames(worker, tmp_path, cwd_is, missing):
    _, t = worker
    log = tmp_path / "log"
    log.write_bytes(b"")
    cwd = tmp_path / "nope"
    if cwd_is == "a-file":
        cwd.write_text("x")
    got = await request(t, _spawn("w/s", ["true"], cwd, log), answer="refused")
    assert got["missing"] == missing and got["reason"]
    held = await request(
        t, {"t": "hold", "id": "w/s", "pid": 2_000_000_000, "pid_start_time": 1.0}, answer="held"
    )
    assert held["running"] is False  # the connection is still open


async def test_unknown_frames_are_ignored(worker, tmp_path):
    _, t = worker
    await t.send({"t": "from-the-future", "id": "x"})
    held = await request(
        t, {"t": "hold", "id": "w/s", "pid": 2_000_000_000, "pid_start_time": 1.0}, answer="held"
    )
    assert held["running"] is False


async def test_stop_frame_ends_the_group(worker, tmp_path):
    _, t = worker
    log = tmp_path / "log"
    log.write_bytes(b"")
    got = await request(
        t, _spawn("w/s", ["/bin/sh", "-c", "sleep 30 & wait"], tmp_path, log), answer="spawned"
    )
    members: list[psutil.Process] = []
    for _ in range(100):  # the shell has to fork its background child
        members = psutil.Process(got["pid"]).children()
        if members:
            break
        await asyncio.sleep(0.02)
    assert members
    stopped = await request(t, {"t": "stop", "id": "w/s"}, answer="stopped")
    assert stopped["had"] is True
    assert not psutil.pid_exists(got["pid"]) or not psutil.Process(got["pid"]).is_running()
    for _ in range(250):  # `stopped` answers once the leader is gone; a member is still dying
        if all(not m.is_running() or m.status() == psutil.STATUS_ZOMBIE for m in members):
            break
        await asyncio.sleep(0.02)
    assert all(not m.is_running() or m.status() == psutil.STATUS_ZOMBIE for m in members)
    again = await request(t, {"t": "stop", "id": "w/s"}, answer="stopped")
    assert again["had"] is False


async def test_a_second_worker_on_the_same_run_dir_returns_at_once(worker, tmp_path):
    other = RunningWorker(tmp_path / "run", idle_exit_s=60)
    await asyncio.wait_for(other.task, 5)
    assert local_serve.socket_path(tmp_path / "run", INSTALL).exists()


async def test_idle_worker_exits(tmp_path):
    w = RunningWorker(tmp_path / "run", idle_exit_s=0.2)
    await asyncio.wait_for(w.task, 5)
    assert not local_serve.socket_path(tmp_path / "run", INSTALL).exists()
    assert not local_serve.pid_path(tmp_path / "run", INSTALL).exists()


async def test_worker_with_a_running_session_does_not_exit_idle(tmp_path, monkeypatch):
    checks = 0
    reap = local_serve.LocalJobs.reap

    def counting_reap(self):
        nonlocal checks
        checks += 1
        return reap(self)

    monkeypatch.setattr(local_serve.LocalJobs, "reap", counting_reap)
    # 1s, not shorter: the worker's idle clock starts before this test can connect, and a
    # loaded machine must not let it run out first
    idle = 1.0
    w = RunningWorker(tmp_path / "run", idle_exit_s=idle)
    await w.ready()
    t = await connect(tmp_path / "run")
    log = tmp_path / "log"
    log.write_bytes(b"")
    got = await request(t, _spawn("w/s", ["sleep", "30"], tmp_path, log), answer="spawned")
    await t.close()
    try:
        # the idle check (one per loop pass) has run for longer than the idle limit since
        # the connection went, so only the session can be what keeps the worker up
        seen, since = checks, asyncio.get_running_loop().time()
        await until(
            lambda: (
                checks >= seen + 8
                and asyncio.get_running_loop().time() - since > idle * 1.5
                or w.task.done()
            ),
            timeout=30,
        )
        assert not w.task.done()
    finally:
        kill_group(got["pid"])
        await w.close()


def test_install_id_differs_for_a_reinstall_of_the_same_version(monkeypatch, tmp_path):
    """A dev build put in place again keeps its version string: its worker is another one."""
    package = tmp_path / "kraft"
    package.mkdir()
    (package / "__init__.py").write_text("")
    monkeypatch.setattr(local_serve.kraft, "__file__", str(package / "__init__.py"))
    first = local_serve.install_id("2.3.0")
    os.utime(package / "__init__.py", ns=(1, 1))

    assert first != local_serve.install_id("2.3.0")
    assert local_serve.install_id("2.3.0") == local_serve.install_id("2.3.0")
    assert local_serve.install_id("2.3.1") != local_serve.install_id("2.3.0")


@pytest.mark.parametrize(
    ("version", "prefix"),
    [("2.3.0", "2.3.0-"), ("2.3.0rc1+g1a2/b c", "2.3.0rc1_g1a2_b_c-")],
    ids=["plain", "odd-characters"],
)
def test_install_id_is_safe_in_a_file_name(version, prefix):
    install = local_serve.install_id(version)
    assert install.startswith(prefix) and len(install) == len(prefix) + 8
    assert "/" not in install


async def test_workers_of_two_installs_run_side_by_side(tmp_path):
    """An update starts a worker of its own; the old one is not displaced."""
    old = RunningWorker(tmp_path / "run", idle_exit_s=60)
    new = RunningWorker(tmp_path / "run", install="2.4.0-aaaaaaaa", idle_exit_s=60)
    await old.ready()
    await new.ready()

    assert not old.task.done() and not new.task.done()
    assert local_serve.socket_path(tmp_path / "run", INSTALL).exists()
    assert local_serve.socket_path(tmp_path / "run", "2.4.0-aaaaaaaa").exists()
    await old.close()
    await new.close()


async def test_two_workers_reaping_one_record_do_not_fail(tmp_path):
    """The old worker started a session and a newer one adopted it: both reap it when it ends."""
    from kraft.remote.local_jobs import LocalJobs

    state = local_serve.state_dir(tmp_path / "run")
    old, new = LocalJobs(state), LocalJobs(state)
    log = tmp_path / "s.log"
    log.write_bytes(b"")
    spawned = old.spawn(
        "w/s",
        ["sleep", "30"],
        cwd=str(tmp_path),
        env={"PATH": os.environ["PATH"]},
        log_path=str(log),
    )
    assert new.recover() == ["w/s"]

    kill_group(spawned.pid)
    for _ in range(100):
        if not psutil.pid_exists(spawned.pid) or old._children["w/s"].poll() is not None:
            break
        await asyncio.sleep(0.02)

    assert old.reap() == ["w/s"]
    assert new.reap() == ["w/s"]
    assert not list((state / "jobs").glob("*.json"))


_DRIVER = 'say \'{"t":"hello","v":1}\'; read x <&$IN; say "$x"; sleep 30'


def _driver(tmp_path, key="w/s", control=True):
    log = tmp_path / "log"
    log.write_bytes(b"")
    return _spawn(key, driver_argv(_DRIVER), tmp_path, log, control=control)


async def test_spawn_send_out_frames(worker, tmp_path):
    _, t = worker
    inbox = Inbox(t)
    spawned = await inbox.ask(_driver(tmp_path), answer="spawned")
    try:
        assert spawned["control"] is True
        sent = await inbox.ask(
            {"t": "send", "id": "w/s", "seq": 7, "body": {"t": "ping"}}, answer="sent"
        )
        assert (sent["ok"], sent["seq"]) == (True, 7)
        outs = await inbox.got("out", id="w/s", count=2)
        assert [(f["seq"], f["body"]) for f in outs] == [
            (1, {"t": "hello", "v": 1}),
            (2, {"t": "ping"}),
        ]
        nobody = await inbox.ask({"t": "send", "id": "w/none", "seq": 1, "body": {}}, answer="sent")
        assert (nobody["ok"], nobody["why"]) == (False, "no control")
    finally:
        kill_group(spawned["pid"])
        inbox.close()


async def test_a_worker_restart_reports_no_control(tmp_path):
    run = tmp_path / "run"
    first = RunningWorker(run, idle_exit_s=60)
    await first.ready()
    t = await connect(run)
    inbox = Inbox(t)
    spawned = await inbox.ask(_driver(tmp_path), answer="spawned")
    held = await inbox.ask(
        {
            "t": "hold",
            "id": "w/s",
            "pid": spawned["pid"],
            "pid_start_time": spawned["pid_start_time"],
        },
        answer="held",
    )
    assert held["control"] is True
    inbox.close()
    await t.close()
    await first.close()  # the worker goes; the session runs on
    second = RunningWorker(run, idle_exit_s=60)
    await second.ready()
    t = await connect(run)
    inbox = Inbox(t)
    try:
        held = await inbox.ask(
            {
                "t": "hold",
                "id": "w/s",
                "pid": spawned["pid"],
                "pid_start_time": spawned["pid_start_time"],
            },
            answer="held",
        )
        assert (held["running"], held["control"]) == (True, False)
        sent = await inbox.ask(
            {"t": "send", "id": "w/s", "seq": 1, "body": {"t": "x"}}, answer="sent"
        )
        assert (sent["ok"], sent["why"]) == (False, "no control")
    finally:
        kill_group(spawned["pid"])
        inbox.close()
        await t.close()
        await second.close()


class _SlowTransport:
    """A server connection that takes every frame and answers none until `gate` opens."""

    def __init__(self) -> None:
        self.gate, self.started = asyncio.Event(), 0

    async def send(self, frame):
        self.started += 1
        await self.gate.wait()


async def test_frames_to_a_slow_server_are_capped_in_flight_and_the_count_comes_back(tmp_path):
    w = local_serve._Worker(LocalJobs(tmp_path / "state"), "2.3.0")
    slow = _SlowTransport()
    w._in_flight[slow] = 0
    for seq in range(1, local_serve.OUT_IN_FLIGHT + 45):
        w._out("w/s", seq, {"t": "x"})
    await asyncio.sleep(0)
    assert slow.started == local_serve.OUT_IN_FLIGHT  # the rest were dropped, not queued
    slow.gate.set()
    await until(lambda: w._in_flight[slow] == 0, 1)
    slow.gate.clear()
    w._out("w/s", 999, {"t": "x"})  # room again: a count that never came back would refuse it
    await asyncio.sleep(0)
    assert slow.started == local_serve.OUT_IN_FLIGHT + 1
    slow.gate.set()
    await asyncio.gather(*w._pushing)


async def test_a_worker_that_stops_ends_its_drivers_control_pipe(tmp_path):
    eof = tmp_path / "eof"
    w = RunningWorker(tmp_path / "run", idle_exit_s=60)
    await w.ready()
    t = await connect(tmp_path / "run")
    inbox = Inbox(t)
    log = tmp_path / "log"
    log.write_bytes(b"")
    script = f"read x <&$IN || touch {eof}; sleep 30"
    spawned = await inbox.ask(
        _spawn("w/s", driver_argv(script), tmp_path, log, control=True), answer="spawned"
    )
    try:
        await w.close()  # sessions run on, but the worker's ends of their pipes are let go
        await until(eof.exists, 2)
        assert eof.exists()
    finally:
        kill_group(spawned["pid"])
        inbox.close()
        await t.close()

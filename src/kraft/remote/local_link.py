"""The server's link to the local worker: how a local session gets started.

`LocalLink.run` keeps a connection to the worker's unix socket (starting the worker when
nothing answers), and `spawn` asks it to start a session, handing back a `LocalProc` with
the `pid`, `poll()` and `returncode` that `_run_task`'s poll loop uses on a `Popen`. The
server goes on supervising the session by pid and by the files it writes; the worker
starts, reaps and holds it. Nothing here starts a session in the server's own process:
tests install a `DirectLink` (the same surface over an in-process job table) instead."""

from __future__ import annotations

import asyncio
import contextlib
import errno
import itertools
import logging
import os
import subprocess
import sys
import threading
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

from kraft import ids, item_paths
from kraft.proc_identity import identity_ok, pid_alive
from kraft.remote import local_serve, protocol
from kraft.remote.local_jobs import LocalJobs, SpawnRefused
from kraft.remote.transport import FRAME_LIMIT, StreamTransport
from kraft.worker.worktree_read import read_no_follow

log = logging.getLogger(__name__)

WAITING = "waiting for local"
_START_EVERY_S = 5.0
_STOP_WAIT_S = 10.0
_STOP_ANSWER_S = 15.0
_SPAWN_TRIES = 3  # a worker that keeps dying mid-spawn is not waited on forever
_ANSWERS = {
    "spawned": "spawn",
    "refused": "spawn",
    "held": "hold",
    "stopped": "stop",
    "sent": "send",
}
_SUBSCRIBER_QUEUE = 1024


class SendResult(NamedTuple):
    """`ok`: the worker accepted the frame into the driver's queue (delivery is not promised);
    otherwise `why` says it did not."""

    ok: bool
    why: str | None = None


class Subscription:
    """The `out` frames of one session, in the order they arrived. Over a full queue the new
    frame is dropped, so a gap in `seq` shows the loss. Close it with `aclose`."""

    def __init__(self, row: _Row, ref: str) -> None:
        self._row, self._ref = row, ref
        self._queue: asyncio.Queue[dict | None] = asyncio.Queue(_SUBSCRIBER_QUEUE)
        self._closed = False

    def _put(self, frame: dict) -> None:
        if not self._closed:
            with contextlib.suppress(asyncio.QueueFull):
                self._queue.put_nowait(frame)  # full: the new frame is the one dropped

    def __aiter__(self) -> Subscription:
        return self

    async def __anext__(self) -> dict:
        frame = None if self._closed and self._queue.empty() else await self._queue.get()
        if frame is None:
            raise StopAsyncIteration
        return frame

    async def aclose(self) -> None:
        if not self._closed:
            self._closed = True
            subs = self._row._subscriptions[self._ref]
            subs.remove(self)
            if not subs:
                del self._row._subscriptions[self._ref]
            with contextlib.suppress(asyncio.QueueFull):
                self._queue.put_nowait(None)  # wakes a reader waiting in `__anext__`


class LocalProc:
    """A session the worker started, with the surface of the `Popen` it replaces. The worker
    reports no exit code (it only reaps), so `poll` reads the exit file the launch wrapper
    writes on the way out, as `reattach` does for a process it did not fork."""

    def __init__(
        self,
        pid: int,
        pid_start_time: float | None,
        exit_path: Path,
        *,
        reap: Callable[[], object] | None = None,
        control: bool = False,
    ) -> None:
        self.pid, self.pid_start_time, self.exit_path = pid, pid_start_time, Path(exit_path)
        self._reap, self._code = reap, None
        self.control = control  # the worker made the driver's control pipes

    def poll(self) -> int | None:
        if self._code is not None:
            return self._code
        if self._reap is not None:
            self._reap()
        alive = (
            identity_ok(self.pid, self.pid_start_time)
            if self.pid_start_time is not None
            else pid_alive(self.pid)
        )
        if alive:
            return None
        if self._reap is not None:
            self._reap()  # a leader that died after the first reap is still a zombie
        self._code = self._exit_code()
        return self._code

    @property
    def returncode(self) -> int | None:
        return self._code

    def _exit_code(self) -> int:
        try:
            code = item_paths.exit_code(read_no_follow(self.exit_path).decode())
        except (OSError, UnicodeDecodeError):
            code = None
        return -9 if code is None else code


def _refusal(missing: str | None, reason: str, cwd: str) -> OSError:
    if missing is not None:
        return FileNotFoundError(errno.ENOENT, reason, cwd)
    return OSError(reason)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


#: How long a `systemd-run` that cannot start the worker (no user manager) has to say so.
_SYSTEMD_RUN_S = 2.0


def _under_systemd() -> bool:
    """Whether this server is a systemd service, whose cgroup a stop of the unit empties."""
    from kraft import apply

    return sys.platform.startswith("linux") and apply.managed()


def _worker_argv(run_base: Path, install: str) -> list[str]:
    return [
        sys.executable,
        "-P",
        "-m",
        "kraft",
        "admin",
        "worker",
        "local",
        "--run-dir",
        str(run_base),
        "--install",
        install,
    ]


def _systemd_scope(argv: list[str]) -> list[str]:
    """`argv` run in a scope of its own, outside the service's cgroup: stopping or restarting
    the unit (`KillMode=control-group`) would end the worker and every session in it otherwise,
    as `apply.spawn_restart` does for its helper. The scope runs the command itself, so the
    worker is not a child of `systemd-run` and the redirect of its output applies to it."""
    from kraft.cli import admin

    env = [f"--setenv={k}={v}" for k, v in admin._instance_env().items()]
    return ["systemd-run", "--user", "--scope", "--collect", "--quiet", *env, *argv]


def _start_worker(run_base: Path, install: str) -> None:
    """Start the worker of install `install` as a process of its own, outliving this server.

    A session lives in the worker's process group, which `start_new_session` takes out of the
    server's (launchd leaves it alone). Under a systemd service it is started in a scope of its
    own; where there is no user manager to do that (`systemd-run` fails at once) it starts the
    plain way."""
    logs = Path(run_base) / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    log_path = logs / "local-worker.log"
    argv = _worker_argv(run_base, install)

    def launch(command: list[str]) -> subprocess.Popen:
        with open(log_path, "ab") as out:
            return subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=out,
                start_new_session=True,
                env=os.environ.copy(),
            )

    if not _under_systemd():
        launch(argv)
        return
    scoped = launch(_systemd_scope(argv))

    def fall_back() -> None:
        try:
            code = scoped.wait(_SYSTEMD_RUN_S)
        except subprocess.TimeoutExpired:
            return  # the scope took the worker and it is running
        if code != 0:
            log.warning(
                "systemd-run could not start the local worker (%s); starting it plainly", code
            )
            launch(argv)

    threading.Thread(target=fall_back, daemon=True).start()


class _Row:
    """Whether a worker is connected, what the Settings row says about it, and how many local
    sessions it may run at once (`workers.yaml`'s `local: capacity:`; None: no limit)."""

    def __init__(self, *, connected: bool = False, peer_version: str | None = None) -> None:
        self.connected, self.peer_version = connected, peer_version
        self.capacity: int | None = None
        self.groups: list[str] = []  # `workers.yaml`'s `local: groups:`
        self.enabled = True  # `workers.yaml`'s `local: enabled:`; False: no new session starts
        self._held: set[str] = set()  # the session keys that hold one of the slots
        #: A test scope's `concurrency_group` -> the session key running it: one at a time.
        self._groups: dict[str, str] = {}
        self.since: str | None = None
        self._subscriptions: dict[str, list[Subscription]] = {}
        #: Whether the worker holds a ref with its control pipes, as the last `hold` or `spawn`
        #: said; unknown (forgotten) while disconnected, and once the ref's slot is released.
        self._control: dict[str, bool] = {}
        self._up = asyncio.Event()
        if connected:
            self._up.set()

    async def wait_connected(self) -> None:
        await self._up.wait()

    def subscribe(self, ref: str) -> Subscription:
        """The `out` frames of session `ref` from now on. Subscribe before `spawn`, or `hello`
        can be missed. A subscription belongs to the ref, not to a connection: it survives a
        reconnect, and a frame lost meanwhile shows as a gap in `seq`."""
        sub = Subscription(self, ref)
        self._subscriptions.setdefault(ref, []).append(sub)
        return sub

    def _deliver(self, ref: str, frame: dict) -> None:
        for sub in list(self._subscriptions.get(ref, ())):
            sub._put(frame)

    def _set_connected(self, up: bool) -> None:
        if up != self.connected:
            self.since = _now_iso()
        self.connected = up
        if up:
            self._up.set()
        else:
            self._control.clear()
            self._up.clear()

    def has_control(self, ref: str) -> bool:
        """Whether the worker holds `ref` with its control pipes, as the last `hold` or `spawn`
        said. A disconnect forgets it: `hold` again."""
        return self._control.get(ref, False)

    def free(self) -> bool:
        if not self.enabled:
            return False
        return self.capacity is None or len(self._held) < self.capacity

    def group_holder(self, group: str | None, key: str) -> str | None:
        """The session key running `group` when it is not `key`: the one `key` waits for."""
        holder = self._groups.get(group) if group else None
        return holder if holder != key else None

    def take(self, key: str, group: str | None = None) -> bool:
        """A slot for `key`, if one is free and no other session runs `group` (a test scope's
        `concurrency_group`). Already holding one is a success. Nothing awaits between the check
        and the add, so two sessions cannot both take the last slot."""
        if key in self._held:
            return True
        if not self.free() or self.group_holder(group, key):
            return False
        self._held.add(key)
        if group:
            self._groups[group] = key
        return True

    async def take_waiting(
        self,
        key: str,
        on_wait: Callable[[str], Awaitable[None]] | None = None,
        poll_s: float = 0.5,
        group: str | None = None,
        abandon: Callable[[], bool] | None = None,
    ) -> float:
        """`take`, waiting for a slot (said once through `on_wait`); the seconds it waited.
        Cancelling the wait takes nothing. It raises `StepAbandoned` once `abandon()` is true,
        taking nothing: the check comes before each take with no await between."""
        began, said = time.monotonic(), None
        while True:
            if abandon is not None and abandon():
                raise protocol.StepAbandoned()
            if self.take(key, group):
                return time.monotonic() - began
            if not self.enabled:
                text = "waiting for local (disabled)"
            elif holder := self.group_holder(group, key):
                item = ids.parse_session_ref(holder)[0] or holder
                text = f"waiting for test group {group}: {item} is running it"
            else:
                text = f"waiting for local ({len(self._held)} of {self.capacity} running)"
            if on_wait is not None and text != said:
                await on_wait(text)
                said = text
            await asyncio.sleep(poll_s)

    def release_slot(self, key: str) -> None:
        """Give back the slot (and test group) `key` holds, and nothing else: an open agent's
        session goes on after the step that took the slot ends, so its control stays known."""
        self._held.discard(key)
        for group in [g for g, k in self._groups.items() if k == key]:
            del self._groups[group]

    def forget(self, key: str) -> None:
        """Forget whether the worker holds `key` with its control pipes: its session is over."""
        self._control.pop(key, None)

    def release(self, key: str) -> None:
        """The slot back and the session forgotten: what a step does when its session ends
        with it. An open agent's step ends with `release_slot`; its supervisor `forget`s."""
        self.release_slot(key)
        self.forget(key)

    def adopt(self, key: str, group: str | None = None) -> None:
        """A slot for a session running before a restart: counted whatever the limit says, and
        holding `group` again so the next scope of that group still waits for it."""
        self._held.add(key)
        if group:
            self._groups[group] = key

    def snapshot_row(self, running: int) -> dict:
        return {
            "name": "local",
            "mode": "local",
            "online": self.connected,
            "reason": None if self.connected else "starting",
            "slots_used": running,
            "capacity": self.capacity,
            "configured_capacity": self.capacity,
            "enabled": self.enabled,
            "ssh": None,
            "groups": list(self.groups),
            "repos": None,
            "last_seen": self.since,
            "kraft_version": self.peer_version,
            "give_up_after": "never",
        }


class LocalLink(_Row):
    def __init__(
        self,
        run_base: Path,
        *,
        kraft_version: str,
        start_worker: Callable[[], None] | None = None,
        retry_s: float = 0.5,
        install: str | None = None,
    ) -> None:
        super().__init__()
        self.run_base, self.kraft_version, self.retry_s = Path(run_base), kraft_version, retry_s
        #: The worker of this install, and no other: an older one finishes its own sessions
        #: and exits, a newer one is another server's.
        self.install = install or local_serve.install_id(kraft_version)
        self._start = start_worker or (lambda: _start_worker(self.run_base, self.install))
        self._t: protocol.Transport | None = None
        self._was_up = False
        #: Futures awaiting an answer, by (kind, ref, seq). Only a `send` has a `seq`: its answer
        #: is matched on it, so one that comes after the send gave up is dropped.
        self._pending: dict[tuple[str, str, int | None], list[asyncio.Future]] = {}
        self._seqs = itertools.count(1)  # one count for every ref: a seq is never reused

    async def run(self) -> None:
        """Hold a connection to the worker for as long as this task lives; never raises."""
        last_start = -_START_EVERY_S
        while True:
            pause = self.retry_s
            self._was_up = False
            try:
                if not await self._round() and time.monotonic() - last_start >= _START_EVERY_S:
                    last_start = time.monotonic()
                    self._start()
            except asyncio.CancelledError:
                raise
            except (protocol.Closed, OSError):
                pass  # the worker went away; the next round finds or starts one
            except Exception:
                log.exception("local worker link failed")
                pause = max(pause, _START_EVERY_S)
            if self._was_up:
                last_start = -_START_EVERY_S  # it was up and went: the next round may start another
            await asyncio.sleep(pause)

    async def _round(self) -> bool:
        """One connection, from connect to its end. False when nothing was listening."""
        try:
            reader, writer = await asyncio.open_unix_connection(
                str(local_serve.socket_path(self.run_base, self.install)), limit=FRAME_LIMIT
            )
        except OSError:
            return False
        t = StreamTransport(reader, writer)
        try:
            peer = await protocol.server_handshake(
                t, kraft_version=self.kraft_version, identify=lambda _: None, expected_name="local"
            )
            self.peer_version, self._t, self._was_up = peer.kraft, t, True
            self._set_connected(True)
            await protocol.pump(t, on_frame=self._on_frame)
        finally:
            self._t = None
            self._set_connected(False)
            self._fail_pending()
            await asyncio.shield(t.close())
        return True

    async def _on_frame(self, frame: dict) -> None:
        if frame.get("t") == "out":
            if isinstance(frame.get("seq"), int):
                self._deliver(str(frame.get("id")), frame)
            return
        kind = _ANSWERS.get(str(frame.get("t")))
        seq = frame.get("seq") if kind == "send" else None
        if kind == "send" and not isinstance(seq, int):
            return  # an answer no send of ours could have asked for
        waiting = self._pending.get((kind, str(frame.get("id")), seq)) if kind else None
        if waiting:
            future = waiting.pop(0)
            if not future.done():
                future.set_result(frame)

    def _fail_pending(self) -> None:
        for futures in self._pending.values():
            for future in futures:
                if not future.done():
                    future.set_exception(protocol.Closed("the local worker went away"))
        self._pending.clear()

    async def _ask(self, kind: str, key: str, frame: dict, timeout: float | None = None) -> dict:
        t = self._t
        if t is None:
            raise protocol.Closed("not connected to the local worker")
        slot = (kind, key, frame.get("seq") if kind == "send" else None)
        future = asyncio.get_running_loop().create_future()
        self._pending.setdefault(slot, []).append(future)
        try:
            await t.send(frame)
            return await asyncio.wait_for(future, timeout)
        finally:
            futures = self._pending.get(slot, [])
            if future in futures:
                futures.remove(future)
            if not futures:
                self._pending.pop(slot, None)

    async def spawn(
        self,
        key: str,
        argv: list[str],
        *,
        cwd: str,
        env: dict[str, str],
        log_path: Path,
        exit_path: Path,
        on_wait: Callable[[str], Awaitable[None]] | None = None,
        control: bool = False,
    ) -> LocalProc:
        frame = {
            "t": "spawn",
            "id": key,
            "argv": argv,
            "cwd": cwd,
            "env": env,
            "log_path": str(log_path),
            **({"control": True} if control else {}),
        }
        for attempt in range(_SPAWN_TRIES):
            if not self.connected:
                if on_wait is not None:
                    await on_wait(WAITING)
                await self.wait_connected()
            try:
                answer = await self._ask("spawn", key, frame)
                break
            except BaseException as exc:
                # The worker may have started the session by now, and nobody would hold it.
                stopped = await asyncio.shield(self._stop_quietly(key))
                if not isinstance(exc, protocol.Closed):
                    raise
                # A worker that answered the stop no longer runs `key`: sending it again
                # cannot start the session twice (Kraft-5c1tm.18).
                if not stopped or attempt == _SPAWN_TRIES - 1:
                    raise OSError("the local worker went away while starting the session") from exc
        if answer["t"] == "refused":
            raise _refusal(answer.get("missing"), str(answer.get("reason") or ""), cwd)
        has = bool(answer.get("control", False))
        self._control[key] = has
        return LocalProc(answer["pid"], answer.get("pid_start_time"), exit_path, control=has)

    async def _stop_quietly(self, key: str) -> bool:
        """Whether a worker answered the stop for `key`, so it provably no longer runs it."""
        try:
            if not self.connected:
                await asyncio.wait_for(self.wait_connected(), _STOP_WAIT_S)
            await self._ask("stop", key, {"t": "stop", "id": key}, _STOP_ANSWER_S)
        except Exception:
            return False
        return True

    async def hold(
        self, keys: list[tuple[str, int, float | None]], *, timeout: float = 15.0
    ) -> dict[str, bool]:
        """Whether the worker holds each `(key, pid, pid_start_time)`. With no worker to ask
        (it does not come up within `timeout`, or drops mid-question) the answer is the pid
        identity check the server made before the worker existed."""
        try:
            await asyncio.wait_for(self.wait_connected(), timeout)
            frames = [
                {"t": "hold", "id": key, "pid": pid, "pid_start_time": start}
                for key, pid, start in keys
            ]
            answers = await asyncio.wait_for(
                asyncio.gather(*(self._ask("hold", f["id"], f) for f in frames)), timeout
            )
            for f, a in zip(frames, answers, strict=True):
                self._control[f["id"]] = bool(a.get("running")) and bool(a.get("control"))
            return {f["id"]: bool(a.get("running")) for f, a in zip(frames, answers, strict=True)}
        except (TimeoutError, protocol.Closed, OSError):
            log.warning("no answer from the local worker; judging live sessions by pid identity")
            return {key: identity_ok(pid, start) for key, pid, start in keys}

    async def send(self, ref: str, body: dict, *, timeout: float = 5.0) -> SendResult:
        """Queue `body` for the driver of `ref`. Raises `protocol.Closed` when the worker is not
        connected, or goes away before it answers; the frame is not sent again then, and the
        driver may or may not have it. No answer within `timeout` is `SendResult(False,
        "timeout")`, with the same doubt; a late answer to it is dropped."""
        seq = next(self._seqs)
        try:
            answer = await self._ask(
                "send", ref, {"t": "send", "id": ref, "seq": seq, "body": body}, timeout
            )
        except TimeoutError:
            return SendResult(False, "timeout")
        return SendResult(bool(answer.get("ok")), answer.get("why"))


class DirectLink(_Row):
    """The link's surface over an in-process job table: what tests install, never the server."""

    def __init__(self, jobs: LocalJobs, *, connected: bool = True) -> None:
        super().__init__(connected=connected, peer_version="direct")
        self.jobs = jobs

    def set_connected(self, up: bool) -> None:
        self._set_connected(up)

    async def spawn(
        self,
        key: str,
        argv: list[str],
        *,
        cwd: str,
        env: dict[str, str],
        log_path: Path,
        exit_path: Path,
        on_wait: Callable[[str], Awaitable[None]] | None = None,
        control: bool = False,
    ) -> LocalProc:
        if not self.connected:
            if on_wait is not None:
                await on_wait(WAITING)
            await self.wait_connected()
        try:
            spawned = self.jobs.spawn(
                key, argv, cwd=cwd, env=env, log_path=str(log_path), control=control
            )
        except SpawnRefused as exc:
            raise _refusal(exc.missing, str(exc), cwd) from exc
        channel = self.jobs.control(key)
        if channel is not None:
            channel.attach(
                asyncio.get_running_loop(),
                lambda seq, body: self._deliver(
                    key, {"t": "out", "id": key, "seq": seq, "body": body}
                ),
            )
        self._control[key] = spawned.control
        # `reap` is what lets `_kill_group(reap=proc.poll)` see the leader gone: unreaped, it
        # would stay a zombie in the group and the kill would wait out its whole grace.
        return LocalProc(
            spawned.pid,
            spawned.pid_start_time,
            exit_path,
            reap=self.jobs.reap,
            control=spawned.control,
        )

    async def hold(
        self, keys: list[tuple[str, int, float | None]], *, timeout: float = 15.0
    ) -> dict[str, bool]:
        held = {key: self.jobs.hold(key, pid=pid, pid_start_time=start) for key, pid, start in keys}
        for key, running in held.items():
            self._control[key] = running and self.jobs.controlled(key)
        return held

    async def send(self, ref: str, body: dict, *, timeout: float = 5.0) -> SendResult:
        if not self.connected:
            raise protocol.Closed("not connected to the local worker")
        channel = self.jobs.control(ref)
        if channel is None:
            return SendResult(False, "no control")
        return SendResult(*channel.send(body))


_current: LocalLink | DirectLink | None = None


def install(link: LocalLink | DirectLink | None) -> None:
    global _current
    _current = link


def current() -> LocalLink | DirectLink | None:
    return _current

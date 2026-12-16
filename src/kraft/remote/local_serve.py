"""The local worker: the process that starts, reaps and holds this machine's local sessions.

`kraft admin worker local` runs it, started by the server and found again after a server
restart. It listens on a unix socket under the run directory (file permissions are the
auth) and speaks the remote-worker framing to the server: `spawn` starts a session exactly
as the server built it, `hold` says whether a session is still held, `stop` ends one.
The server keeps supervising a running session by pid and by the files it writes; this
process starts it, reaps it and remembers it, so a restarted worker (or server) still finds it.

Only leaf modules are imported, all at the top: `kraft admin update` replaces the package
under a running worker, and a lazy import would load the new code into this old process."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import os
import re
import socket
from pathlib import Path

import kraft
from kraft.remote import protocol, sockets
from kraft.remote.local_jobs import LocalJobs, SpawnRefused
from kraft.remote.transport import FRAME_LIMIT, StreamTransport

log = logging.getLogger(__name__)

#: Frames from drivers that may wait on one connection's socket at once; past it they are
#: dropped (the `seq` gap shows it), so a server that stops reading cannot grow the worker.
OUT_IN_FLIGHT = 256


def install_id(kraft_version: str) -> str:
    """Names one installed kraft: its version, and a hash of where its package is and when it
    was last put there. Two installs of the same version string (a dev build reinstalled)
    get different ids, so an update always starts a worker of its own.

    Each install has its own worker (socket, lock and pid file): a worker is never asked to
    run the code of a newer kraft than it loaded, and an old one gets no new sessions."""
    init = Path(kraft.__file__).resolve()
    try:
        stamp = str(init.stat().st_mtime_ns)
    except OSError:
        stamp = ""
    digest = hashlib.sha1(f"{init.parent}\0{stamp}".encode()).hexdigest()[:8]
    return f"{re.sub(r'[^0-9A-Za-z._-]', '_', kraft_version)}-{digest}"


def state_dir(run_base: Path) -> Path:
    """Shared by every install's worker: the sessions they hold are recorded under `jobs/`."""
    return Path(run_base) / "local-worker"


def socket_path(run_base: Path, install: str) -> Path:
    return sockets.short_socket_path(state_dir(run_base) / f"worker-{install}.sock")


def lock_path(run_base: Path, install: str) -> Path:
    return state_dir(run_base) / f"worker-{install}.lock"


def pid_path(run_base: Path, install: str) -> Path:
    return state_dir(run_base) / f"worker-{install}.pid"


def answering(run_base: Path) -> list[str]:
    """The installs whose worker under `run_base` answers on its socket right now."""
    found = []
    for pid_file in sorted(state_dir(run_base).glob("worker-*.pid")):
        install = pid_file.name.removeprefix("worker-").removesuffix(".pid")
        with socket.socket(socket.AF_UNIX) as probe:
            probe.settimeout(0.5)
            try:
                probe.connect(str(socket_path(run_base, install)))
            except OSError:
                continue
        found.append(install)
    return found


class _Worker:
    def __init__(self, jobs: LocalJobs, kraft_version: str) -> None:
        self.jobs, self.kraft_version = jobs, kraft_version
        self.connections = 0
        self.writers: set[asyncio.StreamWriter] = set()
        self.wake = asyncio.Event()
        self._stopping: set[asyncio.Task] = set()
        self._pushing: set[asyncio.Task] = set()
        self._in_flight: dict[protocol.Transport, int] = {}

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        self.writers.add(writer)
        t = StreamTransport(reader, writer)
        self._in_flight[t] = 0
        try:
            await protocol.machine_handshake(t, kraft_version=self.kraft_version)
            await protocol.pump(t, on_frame=lambda frame: self._frame(t, frame))
        except (protocol.Closed, protocol.Refused, OSError, ValueError):
            pass  # the server went away; sessions run on
        except Exception:
            log.exception("local worker connection failed")
        finally:
            self.connections -= 1
            self.writers.discard(writer)
            self._in_flight.pop(t, None)
            writer.close()
            self.wake.set()

    async def _frame(self, t: protocol.Transport, frame: dict) -> None:
        kind, key = frame.get("t"), frame.get("id")
        if kind == "spawn":
            await t.send(self._spawn(key, frame))
        elif kind == "hold":
            held = self.jobs.hold(
                key, pid=int(frame["pid"]), pid_start_time=frame.get("pid_start_time")
            )
            await t.send(
                {
                    "t": "held",
                    "id": key,
                    "running": held,
                    "control": held and self.jobs.controlled(key),
                }
            )
        elif kind == "send":
            await t.send(self._send(key, frame))
        elif kind == "stop":
            task = asyncio.create_task(self._stop(t, key))
            self._stopping.add(task)
            task.add_done_callback(self._stopping.discard)
        else:
            log.warning("local worker: ignoring a %r frame", kind)

    def _spawn(self, key: str, frame: dict) -> dict:
        try:
            spawned = self.jobs.spawn(
                key,
                list(frame["argv"]),
                cwd=frame["cwd"],
                env=dict(frame["env"]),
                log_path=frame["log_path"],
                control=bool(frame.get("control", False)),
            )
        except SpawnRefused as exc:
            return {"t": "refused", "id": key, "missing": exc.missing, "reason": str(exc)}
        control = self.jobs.control(key)
        if control is not None:  # nothing awaits between `Popen` and here: `hello` is not missed
            control.attach(asyncio.get_running_loop(), lambda seq, body: self._out(key, seq, body))
        return {
            "t": "spawned",
            "id": key,
            "pid": spawned.pid,
            "pid_start_time": spawned.pid_start_time,
            "control": spawned.control,
        }

    def _send(self, key: str, frame: dict) -> dict:
        """Queue a frame for a driver. Answered at once, so answers stay in the order asked."""
        control, body = self.jobs.control(key), frame.get("body")
        if control is None:
            ok, why = False, "no control"
        elif not isinstance(body, dict):
            ok, why = False, "not a frame"
        else:
            ok, why = control.send(body)
        return {"t": "sent", "id": key, "seq": frame.get("seq"), "ok": ok, "why": why}

    def _out(self, key: str, seq: int, body: dict) -> None:
        """A driver's frame, to every connected server. One task per frame and connection:
        `StreamTransport.send` writes before it first waits, so creation order is write order."""
        frame = {"t": "out", "id": key, "seq": seq, "body": body}
        for t, count in list(self._in_flight.items()):
            if count >= OUT_IN_FLIGHT:
                continue
            self._in_flight[t] = count + 1
            task = asyncio.create_task(self._push(t, frame))
            self._pushing.add(task)
            task.add_done_callback(self._pushing.discard)

    async def _push(self, t: protocol.Transport, frame: dict) -> None:
        try:
            with contextlib.suppress(protocol.Closed):
                await t.send(frame)
        finally:
            if t in self._in_flight:
                self._in_flight[t] -= 1

    async def _stop(self, t: protocol.Transport, key: str) -> None:
        had = await self.jobs.stop(key)
        with contextlib.suppress(protocol.Closed):
            await t.send({"t": "stopped", "id": key, "had": had})

    async def run(self, stop: asyncio.Event, idle_exit_s: float, reap_s: float) -> None:
        loop = asyncio.get_running_loop()
        idle_since = loop.time()
        while not stop.is_set():
            self.jobs.reap()
            now = loop.time()
            if self.connections or self.jobs.running():
                idle_since = now
            elif now - idle_since >= idle_exit_s:
                return
            self.wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.wake.wait(), reap_s)
        for task in [*self._stopping, *self._pushing]:
            task.cancel()
        for writer in list(self.writers):
            writer.close()  # the server learns at once that this worker is gone


async def serve(
    run_base: Path,
    *,
    kraft_version: str,
    stop: asyncio.Event,
    install: str | None = None,
    idle_exit_s: float = 5.0,
    reap_s: float = 0.2,
) -> None:
    """Run the worker of install `install` (this kraft's own, by default) until `stop` is set,
    or until no server is connected and no session runs for `idle_exit_s`. Returns at once when
    another worker of that install holds the lock."""
    install = install or install_id(kraft_version)
    directory, path = state_dir(run_base), socket_path(run_base, install)
    sockets.private_dir(directory)
    if path.parent != directory:
        sockets.private_dir(path.parent)
    lock = sockets.take_lock(lock_path(run_base, install))
    if lock is None:
        return
    try:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()  # left by a worker that died
        jobs = LocalJobs(directory)
        worker = _Worker(jobs, kraft_version)
        jobs.recover()
        server = await asyncio.start_unix_server(worker.handle, path=str(path), limit=FRAME_LIMIT)
        path.chmod(0o600)
        pid_file = pid_path(run_base, install)
        pid_file.write_text(str(os.getpid()))
        try:
            await worker.run(stop, idle_exit_s, reap_s)
        finally:
            server.close()
            jobs.close_controls()  # sessions run on; their drivers just see the pipe close
            with contextlib.suppress(FileNotFoundError):
                path.unlink()
            with contextlib.suppress(FileNotFoundError):
                pid_file.unlink()
    finally:
        os.close(lock)  # last: until now no other worker could bind or remove the socket

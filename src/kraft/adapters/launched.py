"""A session `_run_task` has launched: what is left to do with it.

`_run_task` starts the process, then watches it and finally tears it down and reads what it
left. This is the part after the start, an object of its own so the code that ends a session
is not a closure over `_run_task`'s locals.

It reaches the helpers it shares with `adapters.subprocess` as attributes of that module at
call time (`_sp._kill_group`), never by importing the names: tests patch them there
(`sp._flush_sleep`, `sp._kill_group`), and a name bound here would stop seeing the patch.
`adapters.subprocess` imports this module lazily, inside `_run_task`, for the same cycle.

`worker.reattach` has a parallel copy of the teardown; a later change that has a second
caller for this should consider sharing it.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

from kraft import caps, store
from kraft import usage as _usage
from kraft.adapters import subprocess as _sp
from kraft.vocab import SessionStatus
from kraft.worker import backends as _backends


@dataclass(eq=False)
class Launched:
    db: object
    session_id: str
    work_item_id: str
    proc: object
    pgid: int
    #: The remote run (`kraft.remote.runs`) when the step runs on another machine, else None.
    run: object
    backend: _backends.SandboxBackend | None
    network: object
    refs: object
    log_path: Path
    result_path: Path
    reader: str | None
    group_kill_grace: float
    flush_grace: float
    stop: threading.Event
    watcher: threading.Thread
    #: Set along the way, read by `teardown` and the status resolution.
    oom: _backends.OomKill | None = None
    started: bool = False
    capped: bool = False
    hit: caps.Hit | None = None

    def stop_watcher(self) -> None:
        self.stop.set()
        self.watcher.join(timeout=2)

    async def teardown(self, *, cancelled: bool = False) -> None:
        """Every way out of the poll loop ends with this, past stopping the watcher.
        `cancelled`: the poll loop was cancelled (a pause, a skip, a stop)."""
        db, session_id, work_item_id = self.db, self.session_id, self.work_item_id
        proc, backend, run = self.proc, self.backend, self.run
        # A paused row means a human interrupted this session and `_terminate`
        # SIGINT'd it rather than SIGTERM'ing it, so the agent CLI would flush
        # the result envelope that carries its cost (Kraft-s7c04.18). The wait
        # has to be here and not in the pause route: `_kill_group` below
        # SIGTERMs the whole group the moment this loop leaves, which on a
        # cancel is milliseconds after the SIGINT, and a sleep in the route
        # would run concurrently and protect nothing. The group leader is the
        # `/bin/sh` wrapper, not the agent, so `proc.poll()` reaping the
        # wrapper says nothing about whether the agent has finished writing.
        # `db.write` for a SELECT is deliberate, not a slip: the pause is
        # written by the API route concurrently with this coroutine, and
        # `db.write` queues onto the serialized writer so it observes that
        # write. `db.read` goes to the separate `_reader` connection, whose
        # snapshot may predate the pause -- which would skip the flush wait
        # and lose exactly the cost this fix exists to keep.
        paused = (
            await db.write(lambda c: store.session_status(c, session_id, work_item_id=work_item_id))
            == SessionStatus.PAUSED
        )
        # A clean stop leaves a running local session of a worktree item running, as a crash
        # does, for the next start to adopt through the local worker. Nothing of it is torn
        # down: not its group, its sandbox, its egress route, nor its refs.
        if (
            cancelled
            and run is None
            and await _sp.kept_through_stop(db, work_item_id, session_id, alive=proc.poll() is None)
        ):
            return
        # Only a session that started was ever sent the SIGINT this waits on.
        if paused and self.started and self.flush_grace:
            await _sp._flush_sleep(self.flush_grace)
        # Same cancellation as above: without this inside `finally`, a pause
        # or skip propagates CancelledError past the kill calls entirely, and
        # a sandboxed session's container -- parented by the docker daemon,
        # not `pgid`'s process group -- keeps running against the bind-mounted
        # worktree with nothing left to stop it (Kraft-rki). The container
        # kill gets its own nested `finally` so a `_kill_group` failure (a
        # dead pgid can still raise -- PermissionError, not just
        # ProcessLookupError, once its last member is gone) can't shadow it.
        try:
            await _sp._kill_group(self.pgid, self.group_kill_grace, reap=proc.poll)
        finally:
            if run is not None:
                from kraft.remote import runs as _remote_runs

                # The machine's commits, result and documents are home before this reads them.
                await _remote_runs.current().wait_delivered(run, 60)
                if run.oom is not None:  # the machine's sandbox was killed under its memory limit
                    self.oom = _backends.OomKill(run.oom["memory"], bool(run.oom["confirmed"]))
            # Nested so neither a collect nor a close that raises skips what
            # follows it: the session's commits are published whatever became
            # of its result file.
            try:
                if backend is not None:
                    # Everything below reads the result file: bring it home
                    # before the sandbox holding it goes -- and whether its
                    # memory limit killed the session, which goes with it.
                    try:
                        await backend.collect(
                            session_id, self.result_path, work_item_id=work_item_id
                        )
                        self.oom = await backend.oom_killed(session_id, work_item_id=work_item_id)
                    finally:
                        # The worker, then its route out (spec §4).
                        try:
                            await backend.close(session_id, work_item_id=work_item_id)
                        finally:
                            if self.network:
                                await _sp.close_egress(
                                    backend, session_id, work_item_id=work_item_id
                                )
            finally:
                if self.refs:
                    await _sp._sync_refs(db, backend, self.refs, work_item_id, session_id)
        if paused:
            # The cancelled path never reaches `session_exited`, so Task 6's
            # hook inside it never fires. Idempotent with that hook for the
            # pause that was not cancelled: both write the same numbers and
            # both are guarded on the row still being paused.
            await db.write(
                lambda c: store.record_pause_usage(
                    c,
                    session_id,
                    _usage.read(self.log_path, self.result_path, self.reader),
                    self.reader,
                    work_item_id=work_item_id,
                )
            )
